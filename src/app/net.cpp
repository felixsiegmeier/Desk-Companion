#include "net.h"

#include "devlog.h"

#include <WiFi.h>
#include <WiFiClient.h>
#include <strings.h>

#include "secrets.h"

namespace net {
namespace {

constexpr uint32_t kWifiTimeoutMs = 20000;
constexpr uint32_t kReconnectIntervalMs = 5000;
constexpr uint16_t kConnectTimeoutMs = 8000;
// Between two audio blocks five seconds is plenty and catches a dead stream.
constexpr uint32_t kIoTimeoutMs = 5000;
// Before the first byte the server is still doing STT and the LLM. A slow
// speech service answered in 25 s; five seconds dropped the whole turn.
constexpr uint32_t kHeaderTimeoutMs = 30000;
// A button press right after power on used to fail: the link was not up yet and
// nothing waited for it. Five seconds of patience beats "turn failed".
constexpr uint32_t kWaitWifiMs = 5000;
constexpr size_t kSendChunkBytes = 4096;

WiFiClient gClient;
bool gWifi = false;
uint32_t gLastAttempt = 0;
uint32_t gAttemptStart = 0;
bool gConnecting = false;
uint32_t gReplyRate = 22050;
bool gStreaming = false;
bool gAborted = false;
char gEmotion[16] = {};
// The service sets X-Listen: stop when the last answers made no sense - a
// family talking in the next room reaches the latch as word salad. The device
// then finishes this answer and goes idle instead of arming another latch.
bool gListenStop = false;

/** Writes a small WAV header with the real payload length. */
void writeWavHeader(uint8_t* out, size_t pcmBytes, uint32_t rate) {
  const uint32_t riffSize = 36 + pcmBytes;
  memcpy(out, "RIFF", 4);
  memcpy(out + 4, &riffSize, 4);
  memcpy(out + 8, "WAVEfmt ", 8);
  const uint32_t fmtSize = 16;
  memcpy(out + 16, &fmtSize, 4);
  const uint16_t pcm = 1;
  memcpy(out + 20, &pcm, 2);
  const uint16_t channels = 1;
  memcpy(out + 22, &channels, 2);
  memcpy(out + 24, &rate, 4);
  const uint32_t byteRate = rate * 2;
  memcpy(out + 28, &byteRate, 4);
  const uint16_t blockAlign = 2;
  memcpy(out + 32, &blockAlign, 2);
  const uint16_t bits = 16;
  memcpy(out + 34, &bits, 2);
  memcpy(out + 36, "data", 4);
  const uint32_t dataSize = pcmBytes;
  memcpy(out + 40, &dataSize, 4);
}

// Non-blocking: WiFi.begin() is started once, the link is polled from the main
// loop. Blocking here froze the whole device for up to 20 s.
bool connectWifi(uint32_t now) {
  if (WiFi.status() == WL_CONNECTED) {
    if (gConnecting) {
      gConnecting = false;
      gWifi = true;
      Log.printf("wifi: %s\n", WiFi.localIP().toString().c_str());
    }
    return true;
  }
  if (gConnecting) {
    if (now - gAttemptStart > kWifiTimeoutMs) {
      gConnecting = false;
      gWifi = false;
      Log.println("wifi: timeout, retrying later");
    }
    return false;
  }
  if (now - gLastAttempt < kReconnectIntervalMs) {
    return false;
  }
  gLastAttempt = now;
  gAttemptStart = now;
  gConnecting = true;
  gWifi = false;
  Log.printf("wifi: connecting to %s\n", kWifiSsid);
  WiFi.mode(WIFI_STA);
  // Modem sleep made the link answer in 12 to 122 ms with heavy jitter, which
  // stalls the streamed reply; without it the same ping is a few milliseconds.
  WiFi.setSleep(false);
  WiFi.begin(kWifiSsid, kWifiPassword);
  return false;
}

/** Copies a header value out of a response header block. */
bool readHeader(const char* block, const char* name, char* out, size_t max) {
  const size_t nameLen = strlen(name);
  out[0] = 0;
  for (const char* line = block; *line != 0;) {
    if (strncasecmp(line, name, nameLen) == 0 && line[nameLen] == ':') {
      const char* value = line + nameLen + 1;
      while (*value == ' ') {
        ++value;
      }
      size_t i = 0;
      while (*value != 0 && *value != '\r' && *value != '\n' && i + 1 < max) {
        out[i++] = *value++;
      }
      out[i] = 0;
      return i > 0;
    }
    const char* next = strchr(line, '\n');
    if (next == nullptr) {
      break;
    }
    line = next + 1;
  }
  return false;
}

/** Reads bytes until the header/body separator or a timeout. */
bool readResponseHeaders() {
  uint8_t buf[512];
  size_t len = 0;
  const uint32_t deadline = millis() + kHeaderTimeoutMs;
  while (millis() < deadline && len < sizeof(buf) - 1) {
    if (!gClient.available()) {
      delay(2);
      continue;
    }
    const int c = gClient.read();
    if (c < 0) {
      continue;
    }
    buf[len++] = static_cast<uint8_t>(c);
    if (len >= 4 && memcmp(buf + len - 4, "\r\n\r\n", 4) == 0) {
      // 204 means "nothing waiting", the normal answer when the server asks for
      // a pending message after boot. Not an error.
      if (memcmp(buf, "HTTP/1.1 204", 12) == 0 ||
          memcmp(buf, "HTTP/1.0 204", 12) == 0) {
        gAborted = true;
        return false;
      }
      if (memcmp(buf, "HTTP/1.1 200", 12) != 0 &&
          memcmp(buf, "HTTP/1.0 200", 12) != 0) {
        Log.printf("http: %.40s\n", reinterpret_cast<char*>(buf));
        return false;
      }
      buf[len] = 0;
      readHeader(reinterpret_cast<const char*>(buf), "x-emotion",
                 gEmotion, sizeof(gEmotion));
      char listen[12] = {};
      gListenStop = readHeader(reinterpret_cast<const char*>(buf), "x-listen",
                               listen, sizeof(listen)) &&
                    strcasecmp(listen, "stop") == 0;
      return true;
    }
  }
  Log.println("http: header timeout");
  return false;
}

/** Decodes HTTP chunked transfer encoding.

 * uvicorn streams the reply, so the body arrives as hex-sized chunks. Reading
 * the socket directly would mix the size lines into the audio.
 */
class ChunkedReader {
 public:
  explicit ChunkedReader(WiFiClient& client) : client_(client) {}

  /** Reads up to max payload bytes; returns 0 at the end of the stream. */
  int read(uint8_t* dst, size_t max) {
    if (finished_) {
      return 0;
    }
    if (left_ == 0 && !nextChunk()) {
      return 0;
    }
    size_t want = max < left_ ? max : left_;
    size_t got = 0;
    const uint32_t deadline = millis() + kIoTimeoutMs;
    while (got < want && millis() < deadline) {
      const int available = client_.available();
      if (available <= 0) {
        if (!client_.connected()) {
          break;
        }
        delay(1);
        continue;
      }
      const size_t chunk = static_cast<size_t>(available) < (want - got)
                               ? static_cast<size_t>(available)
                               : (want - got);
      const int n = client_.read(dst + got, chunk);
      if (n <= 0) {
        break;
      }
      got += n;
    }
    left_ -= got;
    if (left_ == 0) {
      readLine(nullptr, 0, true);  // trailing CRLF
    }
    return static_cast<int>(got);
  }

 private:
  bool nextChunk() {
    char line[16];
    if (!readLine(line, sizeof(line), false)) {
      finished_ = true;
      return false;
    }
    const long size = strtol(line, nullptr, 16);
    if (size <= 0) {
      finished_ = true;
      return false;
    }
    left_ = static_cast<size_t>(size);
    return true;
  }

  bool readLine(char* out, size_t max, bool drain) {
    size_t n = 0;
    const uint32_t deadline = millis() + kIoTimeoutMs;
    while (millis() < deadline) {
      if (!client_.available()) {
        if (!client_.connected()) {
          return false;
        }
        delay(1);
        continue;
      }
      const int c = client_.read();
      if (c < 0) {
        delay(1);
        continue;
      }
      if (c == '\n') {
        if (out && max > 0) {
          out[n < max ? n : max - 1] = 0;
        }
        return true;
      }
      if (c == '\r') {
        continue;
      }
      if (!drain && out && n + 1 < max) {
        out[n++] = static_cast<char>(c);
      }
    }
    return false;
  }

  WiFiClient& client_;
  size_t left_ = 0;
  bool finished_ = false;
};

ChunkedReader* gReader = nullptr;

bool readReplyWavHeader() {
  if (gReader == nullptr) {
    return false;
  }
  uint8_t wav[44];
  size_t got = 0;
  while (got < sizeof(wav)) {
    const int n = gReader->read(wav + got, sizeof(wav) - got);
    if (n <= 0) {
      break;
    }
    got += static_cast<size_t>(n);
  }
  if (got < sizeof(wav) || memcmp(wav, "RIFF", 4) != 0) {
    Log.println("wav: bad header");
    return false;
  }
  memcpy(&gReplyRate, wav + 24, 4);
  Log.printf("wav: reply at %u Hz\n", static_cast<unsigned>(gReplyRate));
  return true;
}

}  // namespace

bool begin() {
  // Without this the first attempt was swallowed by the reconnect interval and
  // the link only came up five seconds later.
  gLastAttempt = millis() - kReconnectIntervalMs;
  return connectWifi(millis());
}

bool wifiConnected() { return WiFi.status() == WL_CONNECTED; }

void maintain(uint32_t now) { connectWifi(now); }

bool startTurn(const int16_t* pcm, size_t count, uint32_t rate,
               bool followUp) {
  gAborted = false;
  gListenStop = false;
  if (!wifiConnected()) {
    const uint32_t deadline = millis() + kWaitWifiMs;
    Log.println("http: waiting for wifi");
    while (!wifiConnected() && static_cast<int32_t>(deadline - millis()) > 0) {
      connectWifi(millis());
      delay(50);
    }
  }
  if (!wifiConnected()) {
    Log.println("http: no wifi");
    return false;
  }
  endTurn();

  if (followUp) {
    Log.println("http: follow-up turn");
  }
  if (!gClient.connect(kServerHost, kServerPort, kConnectTimeoutMs)) {
    Log.println("http: connect failed");
    return false;
  }
  gClient.setTimeout(kIoTimeoutMs);

  const size_t pcmBytes = count * sizeof(int16_t);
  const size_t total = 44 + pcmBytes;
  char header[256];
  const int headerLen = snprintf(
      header, sizeof(header),
      "POST /turn_raw?device=%s%s HTTP/1.1\r\nHost: %s:%u\r\n"
      "Content-Type: audio/wav\r\nContent-Length: %u\r\n"
      "Connection: close\r\n\r\n",
      kDeviceId, followUp ? "&followup=1" : "", kServerHost, kServerPort,
      static_cast<unsigned>(total));
  gClient.write(reinterpret_cast<const uint8_t*>(header), headerLen);

  uint8_t wav[44];
  writeWavHeader(wav, pcmBytes, rate);
  gClient.write(wav, sizeof(wav));

  const uint8_t* raw = reinterpret_cast<const uint8_t*>(pcm);
  size_t sent = 0;
  while (sent < pcmBytes) {
    const size_t chunk = (pcmBytes - sent) < kSendChunkBytes
                             ? (pcmBytes - sent)
                             : kSendChunkBytes;
    const size_t written = gClient.write(raw + sent, chunk);
    if (written == 0) {
      Log.println("http: send stalled");
      endTurn();
      return false;
    }
    sent += written;
  }

  delete gReader;
  gReader = new ChunkedReader(gClient);
  if (!readResponseHeaders() || !readReplyWavHeader()) {
    endTurn();
    return false;
  }
  gStreaming = true;
  return true;
}

bool fetchPhrase(const char* path, int16_t* buffer, size_t maxFrames,
                 size_t* frames, uint32_t* rate) {
  *frames = 0;
  if (!wifiConnected() && !connectWifi(millis())) {
    return false;
  }
  endTurn();
  if (!gClient.connect(kServerHost, kServerPort, kConnectTimeoutMs)) {
    return false;
  }
  gClient.setTimeout(kIoTimeoutMs);

  char request[160];
  const int length = snprintf(request, sizeof(request),
                              "GET %s HTTP/1.1\r\nHost: %s:%u\r\n"
                              "Connection: close\r\n\r\n",
                              path, kServerHost, kServerPort);
  gClient.write(reinterpret_cast<const uint8_t*>(request), length);

  delete gReader;
  gReader = new ChunkedReader(gClient);
  if (!readResponseHeaders()) {
    endTurn();
    return false;
  }

  uint8_t wav[44];
  size_t headerBytes = 0;
  while (headerBytes < sizeof(wav)) {
    const int n = gReader->read(wav + headerBytes, sizeof(wav) - headerBytes);
    if (n <= 0) {
      break;
    }
    headerBytes += static_cast<size_t>(n);
  }
  if (headerBytes < sizeof(wav) || memcmp(wav, "RIFF", 4) != 0) {
    endTurn();
    return false;
  }
  memcpy(rate, wav + 24, 4);

  size_t total = 0;
  while (total < maxFrames) {
    const int n = gReader->read(reinterpret_cast<uint8_t*>(buffer + total),
                                (maxFrames - total) * sizeof(int16_t));
    if (n <= 0) {
      break;
    }
    total += static_cast<size_t>(n) / sizeof(int16_t);
  }
  endTurn();
  *frames = total;
  return total > 0;
}

bool startSay(const char* ident) {
  if (!wifiConnected() && !connectWifi(millis())) {
    return false;
  }
  endTurn();

  if (!gClient.connect(kServerHost, kServerPort, kConnectTimeoutMs)) {
    Log.println("say: connect failed");
    return false;
  }
  gClient.setTimeout(kIoTimeoutMs);

  char request[192];
  const int length = snprintf(request, sizeof(request),
                              "GET /say/%s?device=%s HTTP/1.1\r\nHost: %s:%u\r\n"
                              "Connection: close\r\n\r\n",
                              ident, kDeviceId, kServerHost, kServerPort);
  gClient.write(reinterpret_cast<const uint8_t*>(request), length);

  delete gReader;
  gReader = new ChunkedReader(gClient);
  if (!readResponseHeaders() || !readReplyWavHeader()) {
    endTurn();
    return false;
  }
  gStreaming = true;
  return true;
}

bool readAudio(int16_t* buffer, size_t maxFrames, size_t* frames) {
  *frames = 0;
  if (!gStreaming || gReader == nullptr) {
    return false;
  }
  uint8_t* raw = reinterpret_cast<uint8_t*>(buffer);
  const size_t want = maxFrames * sizeof(int16_t);
  size_t got = 0;
  while (got < want) {
    const int n = gReader->read(raw + got, want - got);
    if (n <= 0) {
      break;
    }
    got += static_cast<size_t>(n);
  }
  *frames = got / sizeof(int16_t);
  if (got % sizeof(int16_t) != 0) {
    *frames = got / sizeof(int16_t);  // drop a trailing odd byte
  }
  if (*frames == 0) {
    gStreaming = false;
    return false;
  }
  return true;
}

uint32_t replyRate() { return gReplyRate; }

const char* emotion() { return gEmotion; }

bool aborted() { return gAborted; }

bool listenStop() { return gListenStop; }

bool sendEvent(const char* query) {
  if (!wifiConnected() && !connectWifi(millis())) {
    return false;
  }
  if (!gClient.connect(kServerHost, kServerPort, kConnectTimeoutMs)) {
    return false;
  }
  gClient.setTimeout(kIoTimeoutMs);
  // Room for the latch report: it carries a level trace of the follow-up
  // window, which is the only way to see the microphone without the cable.
  static char request[768];
  const int length = snprintf(request, sizeof(request),
                              "GET /device_event?%s HTTP/1.1\r\nHost: %s:%u\r\n"
                              "Connection: close\r\n\r\n",
                              query, kServerHost, kServerPort);
  const bool written = length > 0 && static_cast<size_t>(length) < sizeof(request) &&
                       gClient.write(reinterpret_cast<const uint8_t*>(request),
                                     length) == static_cast<size_t>(length);
  gClient.stop();
  return written;
}

void endTurn() {
  gStreaming = false;
  delete gReader;
  gReader = nullptr;
  gClient.stop();
}

}  // namespace net

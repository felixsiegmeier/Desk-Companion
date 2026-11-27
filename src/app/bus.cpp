#include "bus.h"

#include "devlog.h"

#include <PubSubClient.h>
#include <WiFi.h>

#include "secrets.h"
#include "ui.h"

namespace bus {
namespace {

constexpr uint16_t kBrokerPort = 1883;
constexpr uint32_t kRetryMs = 5000;
constexpr size_t kBufferBytes = 128;
// level, seconds, count, then three numbers per colour, at most three colours.
constexpr uint8_t kMaxValues = 12;
constexpr uint8_t kMaxColours = 3;

WiFiClient gWifi;
PubSubClient gClient(gWifi);
uint32_t gLastAttempt = 0;
bool gTrying = false;
char gAnnounce[48] = {};
bool gHasAnnounce = false;
bool gPaused = false;
bool gNight = false;
int gVolume = 8;

/** Splits "0.80,60,2,255,0,0,0,0,255" into its numbers. */
uint8_t parse(const char* payload, float out[kMaxValues]) {
  uint8_t count = 0;
  const char* cursor = payload;
  while (count < kMaxValues && cursor != nullptr && *cursor != 0) {
    char* end = nullptr;
    out[count] = strtof(cursor, &end);
    if (end == cursor) {
      break;
    }
    ++count;
    cursor = (*end == ',') ? end + 1 : nullptr;
  }
  return count;
}

/** Clamps a float to 0..255 for a colour channel. */
uint8_t channel(float value) {
  return static_cast<uint8_t>(value < 0.0f ? 0.0f : (value > 255.0f ? 255.0f : value));
}

/** Handles one message on desk/<id>/light: level,seconds,count,rgb... */
void onLight(const uint8_t* payload, unsigned int length) {
  char text[kBufferBytes] = {};
  const unsigned int take = length < sizeof(text) - 1 ? length : sizeof(text) - 1;
  memcpy(text, payload, take);

  float parts[kMaxValues] = {};
  const uint8_t values = parse(text, parts);
  if (values < 6) {
    Log.printf("mqtt: bad light '%s'\n", text);
    return;
  }

  const float level = parts[0] < 0.0f ? 0.0f : (parts[0] > 1.0f ? 1.0f : parts[0]);
  const uint32_t seconds = parts[1] < 0 ? 0 : static_cast<uint32_t>(parts[1]);
  uint8_t count = static_cast<uint8_t>(parts[2]);
  if (count < 1) {
    count = 1;
  }
  if (count > kMaxColours) {
    count = kMaxColours;
  }
  if (values < 3 + count * 3) {
    Log.printf("mqtt: short light '%s'\n", text);
    return;
  }

  uint8_t rgb[9] = {};
  for (uint8_t i = 0; i < count * 3; ++i) {
    rgb[i] = channel(parts[3 + i]);
  }

  Log.printf("mqtt: light %u colour(s) at %.2f for %us\n", count, level,
                static_cast<unsigned>(seconds));
  ui::setLightOverride(rgb, count, level, seconds * 1000);
}

/** Dispatches an incoming message. */
void onMessage(char* topic, uint8_t* payload, unsigned int length) {
  const char* prefix = "desk/";
  const char* slash = strrchr(topic, '/');
  if (slash == nullptr) {
    return;
  }
  if (strncmp(topic, prefix, 5) != 0) {
    return;
  }
  if (strcmp(slash + 1, "light") == 0) {
    onLight(payload, length);
  } else if (strcmp(slash + 1, "pause") == 0) {
    char text[kBufferBytes] = {};
    const unsigned int take = length < sizeof(text) - 1 ? length : sizeof(text) - 1;
    memcpy(text, payload, take);
    gPaused = atoi(text) != 0;
    Log.printf("mqtt: pause %d\n", gPaused ? 1 : 0);
  } else if (strcmp(slash + 1, "night") == 0) {
    char text[kBufferBytes] = {};
    const unsigned int take = length < sizeof(text) - 1 ? length : sizeof(text) - 1;
    memcpy(text, payload, take);
    gNight = atoi(text) != 0;
    Log.printf("mqtt: night %d\n", gNight ? 1 : 0);
  } else if (strcmp(slash + 1, "volume") == 0) {
    char text[kBufferBytes] = {};
    const unsigned int take = length < sizeof(text) - 1 ? length : sizeof(text) - 1;
    memcpy(text, payload, take);
    const int step = atoi(text);
    gVolume = step < 0 ? 0 : (step > 10 ? 10 : step);
    Log.printf("mqtt: volume %d\n", gVolume);
  } else if (strcmp(slash + 1, "reminder") == 0) {
    char text[kBufferBytes] = {};
    const unsigned int take = length < sizeof(text) - 1 ? length : sizeof(text) - 1;
    memcpy(text, payload, take);
    const int count = atoi(text);
    Log.printf("mqtt: reminder badge %d\n", count);
    ui::setReminderBadge(count < 0 ? 0 : static_cast<uint8_t>(count > 9 ? 9 : count));
  } else if (strcmp(slash + 1, "notice") == 0) {
    char text[kBufferBytes] = {};
    const unsigned int take = length < sizeof(text) - 1 ? length : sizeof(text) - 1;
    memcpy(text, payload, take);
    const int count = atoi(text);
    Log.printf("mqtt: notice %d\n", count);
    ui::setBadge(count < 0 ? 0 : static_cast<uint8_t>(count > 9 ? 9 : count));
  } else if (strcmp(slash + 1, "timer") == 0) {
    char text[kBufferBytes] = {};
    const unsigned int take = length < sizeof(text) - 1 ? length : sizeof(text) - 1;
    memcpy(text, payload, take);
    float parts[2] = {};
    if (parse(text, parts) >= 2) {
      const uint16_t left = parts[0] < 0 ? 0 : static_cast<uint16_t>(parts[0]);
      const uint16_t total = parts[1] < 1 ? 1 : static_cast<uint16_t>(parts[1]);
      Log.printf("mqtt: timer %us of %us\n", left, total);
      ui::setTimer(left, total);
    }
  } else if (strcmp(slash + 1, "say") == 0) {
    // The payload is the recording's name, but fetching it by name left the
    // server's pending entry behind, and the next broker connect played it a
    // second time. "pending" makes the device pull the oldest queued message
    // instead, which is what empties the queue.
    snprintf(gAnnounce, sizeof(gAnnounce), "pending");
    gHasAnnounce = true;
    Log.printf("mqtt: say (%.*s)\n", static_cast<int>(length),
               reinterpret_cast<const char*>(payload));
  }
}

/** Closes and reopens the broker connection. */
bool connectBroker() {
  char clientId[32];
  snprintf(clientId, sizeof(clientId), "desk-%s", kDeviceId);
  if (!gClient.connect(clientId)) {
    return false;
  }
  char topic[48];
  snprintf(topic, sizeof(topic), "desk/%s/light", kDeviceId);
  gClient.subscribe(topic);
  Log.printf("mqtt: %s\n", topic);
  snprintf(topic, sizeof(topic), "desk/%s/say", kDeviceId);
  gClient.subscribe(topic);
  snprintf(topic, sizeof(topic), "desk/%s/timer", kDeviceId);
  gClient.subscribe(topic);
  snprintf(topic, sizeof(topic), "desk/%s/notice", kDeviceId);
  gClient.subscribe(topic);
  snprintf(topic, sizeof(topic), "desk/%s/reminder", kDeviceId);
  gClient.subscribe(topic);
  snprintf(topic, sizeof(topic), "desk/%s/pause", kDeviceId);
  gClient.subscribe(topic);
  snprintf(topic, sizeof(topic), "desk/%s/volume", kDeviceId);
  gClient.subscribe(topic);
  snprintf(topic, sizeof(topic), "desk/%s/night", kDeviceId);
  gClient.subscribe(topic);
  // A message published while the device was off would be lost: MQTT keeps
  // nothing for absent subscribers. Ask the server for one after every connect.
  snprintf(gAnnounce, sizeof(gAnnounce), "pending");
  gHasAnnounce = true;
  return true;
}

}  // namespace

bool begin() {
  gClient.setServer(kServerHost, kBrokerPort);
  gClient.setBufferSize(kBufferBytes);
  gClient.setCallback(onMessage);
  gLastAttempt = millis() - kRetryMs;
  gTrying = connectBroker();
  return gTrying;
}

void maintain(uint32_t now) {
  if (WiFi.status() != WL_CONNECTED) {
    return;
  }
  if (!gClient.connected()) {
    if (now - gLastAttempt < kRetryMs) {
      return;
    }
    gLastAttempt = now;
    gClient.disconnect();
    gTrying = connectBroker();
    return;
  }
  gClient.loop();
}

bool connected() { return gClient.connected(); }

bool paused() { return gPaused; }

int volumeStep() { return gVolume; }

bool night() { return gNight; }

bool takeAnnounce(char* out, size_t max) {
  if (!gHasAnnounce) {
    return false;
  }
  gHasAnnounce = false;
  snprintf(out, max, "%s", gAnnounce);
  return true;
}

}  // namespace bus

// Loopback test: record from the INMP441, play back through the MAX98357A.
// Run with: pio run -e loopback_test -t upload
//
// Wiring:
//   INMP441    VDD 3V3, GND, SCK 5, WS 6, SD 7, L/R GND
//   MAX98357A  BCLK 15, LRC 16, DIN 17, SD 18, VIN 5V
//   Button     GPIO4 -> GND
//   WS2812     DIN GPIO21, VCC from the 5V supply
//
// Press the button: 2 s of audio go into PSRAM and come straight back out.
// LED green while recording, blue while playing, one dim pixel when idle.
//
// ponytail: record and playback block for 2 s each. Fine for a bench test;
// the real firmware runs both on tasks with queues.

#include <Adafruit_NeoPixel.h>
#include <Arduino.h>
#include <driver/i2s_std.h>
#include <esp_heap_caps.h>
#include <math.h>

namespace {

constexpr uint8_t kButtonPin = 4;
constexpr uint32_t kDebounceMs = 40;

constexpr uint8_t kLedPin = 21;
constexpr uint16_t kLedCount = 8;
constexpr uint8_t kLedBrightness = 48;

constexpr gpio_num_t kRxSck = GPIO_NUM_5;
constexpr gpio_num_t kRxWs = GPIO_NUM_6;
constexpr gpio_num_t kRxSd = GPIO_NUM_7;

constexpr gpio_num_t kTxBclk = GPIO_NUM_15;
constexpr gpio_num_t kTxLrc = GPIO_NUM_16;
constexpr gpio_num_t kTxDin = GPIO_NUM_17;
constexpr gpio_num_t kTxSd = GPIO_NUM_18;

constexpr uint32_t kSampleRate = 16000;
constexpr uint32_t kRecordMs = 2000;
constexpr size_t kMaxSamples = kSampleRate * kRecordMs / 1000;
constexpr size_t kFramesPerBlock = 160;  // 10 ms
constexpr uint32_t kSettleMs = 300;      // discard the mic power-up transient

// One-pole high-pass, cutoff around 13 Hz at 16 kHz.
constexpr float kHpAlpha = 0.995f;

Adafruit_NeoPixel strip(kLedCount, kLedPin, NEO_GRB + NEO_KHZ800);

i2s_chan_handle_t gRx = nullptr;
i2s_chan_handle_t gTx = nullptr;
int16_t* gBuffer = nullptr;

bool gRawPressed = false;
bool gStablePressed = false;
uint32_t gRawChangeMs = 0;
bool gBusy = false;

float gHpPrevIn = 0.0f;
float gHpPrevOut = 0.0f;

// Right-channel probe: if the mic drives the right slot instead of the left,
// the mean stays high here and the recording would be silence.
double gRightAbsSum = 0.0;
size_t gRightCount = 0;

float highPass(float x) {
  const float y = x - gHpPrevIn + kHpAlpha * gHpPrevOut;
  gHpPrevIn = x;
  gHpPrevOut = y;
  return y;
}

void setLeds(uint8_t r, uint8_t g, uint8_t b, bool allPixels) {
  strip.clear();
  if (allPixels) {
    for (uint16_t i = 0; i < kLedCount; ++i) {
      strip.setPixelColor(i, strip.Color(r, g, b));
    }
  } else {
    strip.setPixelColor(0, strip.Color(r, g, b));
  }
  strip.show();
}

bool initRx() {
  i2s_chan_config_t chanCfg =
      I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
  esp_err_t err = i2s_new_channel(&chanCfg, nullptr, &gRx);
  if (err != ESP_OK) {
    Serial.printf("rx i2s_new_channel: %s\n", esp_err_to_name(err));
    return false;
  }

  i2s_std_config_t cfg = {};
  cfg.clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(kSampleRate);
  // Stereo slots, but only the left word is audio: the INMP441 drives one
  // channel, the other slot is silent. Mono mode still returns both words.
  cfg.slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_32BIT,
                                                    I2S_SLOT_MODE_STEREO);
  cfg.gpio_cfg.mclk = I2S_GPIO_UNUSED;
  cfg.gpio_cfg.bclk = kRxSck;
  cfg.gpio_cfg.ws = kRxWs;
  cfg.gpio_cfg.dout = I2S_GPIO_UNUSED;
  cfg.gpio_cfg.din = kRxSd;

  err = i2s_channel_init_std_mode(gRx, &cfg);
  if (err != ESP_OK) {
    Serial.printf("rx init_std_mode: %s\n", esp_err_to_name(err));
    return false;
  }
  // Enabled only while recording. An idle-enabled RX channel fills its DMA
  // descriptors and the next read can block.
  return true;
}

bool initTx() {
  i2s_chan_config_t chanCfg =
      I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_1, I2S_ROLE_MASTER);
  esp_err_t err = i2s_new_channel(&chanCfg, &gTx, nullptr);
  if (err != ESP_OK) {
    Serial.printf("tx i2s_new_channel: %s\n", esp_err_to_name(err));
    return false;
  }

  i2s_std_config_t cfg = {};
  cfg.clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(kSampleRate);
  cfg.slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT,
                                                    I2S_SLOT_MODE_STEREO);
  cfg.gpio_cfg.mclk = I2S_GPIO_UNUSED;
  cfg.gpio_cfg.bclk = kTxBclk;
  cfg.gpio_cfg.ws = kTxLrc;
  cfg.gpio_cfg.din = I2S_GPIO_UNUSED;
  cfg.gpio_cfg.dout = kTxDin;

  err = i2s_channel_init_std_mode(gTx, &cfg);
  if (err != ESP_OK) {
    Serial.printf("tx init_std_mode: %s\n", esp_err_to_name(err));
    return false;
  }
  // The channel stays disabled while idle: an unterminated TX DMA runs into
  // underrun and the next write blocks or times out.
  return true;
}

/** Reads one block of frames, keeps the left channel, returns stored samples. */
size_t readBlock(size_t offset) {
  int32_t raw[kFramesPerBlock * 2];  // left/right word pairs
  size_t got = 0;
  const esp_err_t err = i2s_channel_read(gRx, raw, sizeof(raw), &got, 200);
  if (err != ESP_OK) {
    return 0;
  }
  const size_t frames = got / (2 * sizeof(raw[0]));
  for (size_t i = 0; i < frames; ++i) {
    const int32_t left = raw[i * 2] >> 16;
    const int32_t right = raw[i * 2 + 1] >> 16;
    gBuffer[offset + i] = static_cast<int16_t>(highPass(left));
    gRightAbsSum += right < 0 ? -right : right;
    ++gRightCount;
  }
  return frames;
}

void discardSettle() {
  if (i2s_channel_enable(gRx) != ESP_OK) {
    return;
  }
  int32_t raw[kFramesPerBlock];
  size_t remaining = kSampleRate * kSettleMs / 1000;
  while (remaining > 0) {
    size_t got = 0;
    if (i2s_channel_read(gRx, raw, sizeof(raw), &got, 500) != ESP_OK) {
      break;
    }
    const size_t frames = got / sizeof(raw[0]);
    if (frames == 0) {
      break;
    }
    remaining = frames >= remaining ? 0 : remaining - frames;
  }
  i2s_channel_disable(gRx);
  gHpPrevIn = 0.0f;
  gHpPrevOut = 0.0f;
}

void record() {
  setLeds(0, 96, 0, true);
  Serial.println("recording 2000 ms");
  uint32_t start = millis();

  if (i2s_channel_enable(gRx) != ESP_OK) {
    Serial.println("record: rx enable failed");
    return;
  }

  // Drop the first 120 ms: the mic and the high-pass settle on the power-up
  // step, and those frames hit full scale. Without this the peak is always
  // 32700 regardless of how loud you speak.
  {
    int32_t raw[kFramesPerBlock * 2];
    int32_t lastLeft = 0;
    size_t drop = kSampleRate * 120 / 1000;
    while (drop > 0) {
      size_t got = 0;
      if (i2s_channel_read(gRx, raw, sizeof(raw), &got, 200) != ESP_OK) {
        break;
      }
      const size_t frames = got / (2 * sizeof(raw[0]));
      if (frames == 0) {
        break;
      }
      lastLeft = raw[(frames - 1) * 2] >> 16;
      drop = frames >= drop ? 0 : drop - frames;
    }
    // Prime the high-pass with the current DC level instead of zero, so the
    // first stored sample is 0 and playback does not start with a step.
    gHpPrevIn = static_cast<float>(lastLeft);
    gHpPrevOut = 0.0f;
  }

  start = millis();  // the rate below must not include the discarded frames
  size_t stored = 0;
  uint32_t timeouts = 0;
  while (stored < kMaxSamples) {
    const size_t n = readBlock(stored);
    if (n == 0) {
      if (++timeouts >= 3) {
        Serial.printf("record: no data at sample %u, giving up\n",
                      static_cast<unsigned>(stored));
        break;
      }
      continue;
    }
    timeouts = 0;
    stored += n;
    if (stored % (kSampleRate / 4) < n) {
      Serial.printf("  %lu ms, %u%%\n", millis() - start,
                    static_cast<unsigned>(stored * 100 / kMaxSamples));
    }
  }
  i2s_channel_disable(gRx);

  const int32_t firstSample = stored > 0 ? gBuffer[0] : 0;
  const int32_t lastSample = stored > 0 ? gBuffer[stored - 1] : 0;

  // 10 ms fade at both ends: removes any residual step at the buffer edges.
  const size_t fade = kSampleRate / 100;
  if (stored > 2 * fade) {
    for (size_t i = 0; i < fade; ++i) {
      const int32_t gain = static_cast<int32_t>(i * 32768 / fade);
      gBuffer[i] = static_cast<int16_t>(gBuffer[i] * gain / 32768);
      const size_t last = stored - 1 - i;
      gBuffer[last] = static_cast<int16_t>(gBuffer[last] * gain / 32768);
    }
  }

  int32_t peak = 0;
  for (size_t i = 0; i < stored; ++i) {
    const int32_t mag = abs(gBuffer[i]);
    if (mag > peak) {
      peak = mag;
    }
  }
  const uint32_t elapsed = millis() - start;
  const uint32_t measuredRate =
      elapsed > 0 ? static_cast<uint32_t>(stored * 1000.0 / elapsed) : 0;
  Serial.printf("recorded %u samples in %lu ms -> %u Hz (target %u), peak %d\n",
                static_cast<unsigned>(stored), elapsed, measuredRate,
                kSampleRate, peak);
  Serial.printf("  edge samples before fade: first %d last %d\n", firstSample,
                lastSample);  if (gRightCount > 0) {
    Serial.printf("  right channel mean %d (near 0 = correct L/R wiring)\n",
                  static_cast<int>(gRightAbsSum / gRightCount));
    gRightAbsSum = 0.0;
    gRightCount = 0;
  }
  if (peak > 30000) {
    Serial.println("  peak near full scale - recording clips, move back");
  } else if (peak < 200) {
    Serial.println("  peak is very low - speak up or check the mic");
  }
}

void play() {
  setLeds(0, 0, 96, true);
  Serial.println("playing");
  const uint32_t start = millis();

  // Enable only for the duration of the playback and reset the DMA state.
  esp_err_t err = i2s_channel_enable(gTx);
  if (err != ESP_OK) {
    Serial.printf("tx enable: %s\n", esp_err_to_name(err));
    return;
  }

  int16_t out[kFramesPerBlock * 2];
  size_t offset = 0;
  bool aborted = false;

  while (offset < kMaxSamples) {
    size_t frames = kMaxSamples - offset;
    if (frames > kFramesPerBlock) {
      frames = kFramesPerBlock;
    }
    for (size_t i = 0; i < frames; ++i) {
      out[i * 2] = gBuffer[offset + i];
      out[i * 2 + 1] = gBuffer[offset + i];
    }

    size_t written = 0;
    err = i2s_channel_write(gTx, out, frames * 2 * sizeof(int16_t), &written,
                            1000);
    if (err != ESP_OK) {
      Serial.printf("play: write failed at sample %u/%u: %s\n",
                    static_cast<unsigned>(offset),
                    static_cast<unsigned>(kMaxSamples), esp_err_to_name(err));
      aborted = true;
      break;
    }
    if (written == 0) {
      Serial.println("play: write returned 0 bytes");
      aborted = true;
      break;
    }
    offset += written / (2 * sizeof(int16_t));
  }

  const uint32_t elapsed = millis() - start;
  i2s_channel_disable(gTx);

  // Expected 2000 ms. A different effective rate points at a clock problem.
  const uint32_t effectiveRate =
      elapsed > 0 ? static_cast<uint32_t>(offset * 1000.0 / elapsed) : 0;
  Serial.printf("played %u samples in %lu ms -> %u Hz (target %u), %s\n",
                static_cast<unsigned>(offset), elapsed, effectiveRate,
                kSampleRate, aborted ? "ABORTED" : "ok");
}

/** Plays a short 1 kHz tone so you can hear the amp's upper range. */
void playReference() {
  constexpr uint32_t kToneMs = 300;
  constexpr float kToneHz = 1000.0f;
  constexpr float kToneAmp = 0.20f;
  constexpr float kTwoPi = 6.28318530718f;

  if (i2s_channel_enable(gTx) != ESP_OK) {
    return;
  }

  int16_t out[kFramesPerBlock * 2];
  float phase = 0.0f;
  size_t remaining = kSampleRate * kToneMs / 1000;
  while (remaining > 0) {
    size_t frames = remaining < kFramesPerBlock ? remaining : kFramesPerBlock;
    for (size_t i = 0; i < frames; ++i) {
      phase += kTwoPi * kToneHz / kSampleRate;
      if (phase >= kTwoPi) {
        phase -= kTwoPi;
      }
      const int16_t s = static_cast<int16_t>(sinf(phase) * kToneAmp * 32767.0f);
      out[i * 2] = s;
      out[i * 2 + 1] = s;
    }
    size_t written = 0;
    if (i2s_channel_write(gTx, out, frames * 2 * sizeof(int16_t), &written,
                          1000) != ESP_OK) {
      break;
    }
    remaining -= frames;
  }
  i2s_channel_disable(gTx);
  Serial.println("reference tone 1 kHz (compare brightness with the voice)");
}

void pollButton(uint32_t now) {
  const bool raw = digitalRead(kButtonPin) == LOW;
  if (raw != gRawPressed) {
    gRawPressed = raw;
    gRawChangeMs = now;
  }
  if (gRawPressed == gStablePressed || now - gRawChangeMs < kDebounceMs) {
    return;
  }
  gStablePressed = gRawPressed;
  if (gStablePressed && !gBusy) {
    gBusy = true;
  }
}

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(300);

  Serial.println();
  Serial.println("Desk Companion - loopback test");
  Serial.printf("mic I2S0 (SCK %d, WS %d, SD %d), amp I2S1 (BCLK %d, LRC %d, "
                "DIN %d, SD %d)\n",
                kRxSck, kRxWs, kRxSd, kTxBclk, kTxLrc, kTxDin, kTxSd);

  pinMode(kButtonPin, INPUT_PULLUP);
  pinMode(kTxSd, OUTPUT);
  digitalWrite(kTxSd, HIGH);

  strip.begin();
  strip.setBrightness(kLedBrightness);
  strip.show();

  gBuffer = static_cast<int16_t*>(
      heap_caps_malloc(kMaxSamples * sizeof(int16_t), MALLOC_CAP_SPIRAM));
  if (gBuffer == nullptr) {
    Serial.println("PSRAM allocation failed");
    return;
  }
  Serial.printf("%u samples in PSRAM (%u kB)\n", static_cast<unsigned>(kMaxSamples),
                static_cast<unsigned>(kMaxSamples * sizeof(int16_t) / 1024));

  if (!initRx() || !initTx()) {
    Serial.println("I2S init failed");
    return;
  }

  discardSettle();
  setLeds(0, 0, 4, false);  // dim idle pixel
  Serial.println("ready: press the button to record 2 s and play it back");
}

void loop() {
  const uint32_t now = millis();
  pollButton(now);

  if (!gBusy) {
    return;
  }

  record();
  play();
  playReference();
  setLeds(0, 0, 4, false);

  while (digitalRead(kButtonPin) == LOW) {
    delay(10);  // do not retrigger while the button is still held
  }
  delay(50);
  gBusy = false;
}

// Temporary combined test: button -> WS2812 blink + chime.
// Run with: pio run -e button_test -t upload
//
// Wiring:
//   Button      GPIO4 -> GND (INPUT_PULLUP, active low)
//   WS2812 DIN  GPIO21 via 330R, VCC from the external 5V supply
//   MAX98357A   BCLK 15, LRC 16, DIN 17, SD 18, VIN 5V
// All grounds common with the ESP.
//
// Non-blocking: millis() only, no delay() in loop(). The I2S write is the
// only call that can block, and it only waits for DMA buffer space.
//
// ponytail: the I2S setup is copied from amp_test.cpp. It moves into
// src/audio_out.cpp once a second sketch needs it for real playback.

#include <Adafruit_NeoPixel.h>
#include <Arduino.h>
#include <driver/i2s_std.h>
#include <math.h>

namespace {

constexpr uint8_t kButtonPin = 4;
constexpr uint32_t kDebounceMs = 40;

constexpr uint8_t kLedPin = 21;
constexpr uint16_t kLedCount = 8;
constexpr uint8_t kLedBrightness = 48;  // 0-255, keeps the stick under 200 mA

constexpr gpio_num_t kPinBclk = GPIO_NUM_15;
constexpr gpio_num_t kPinLrc = GPIO_NUM_16;
constexpr gpio_num_t kPinDin = GPIO_NUM_17;
constexpr gpio_num_t kPinSd = GPIO_NUM_18;

constexpr uint32_t kSampleRate = 44100;
constexpr size_t kFramesPerWrite = 128;
constexpr float kAmplitude = 0.25f;
constexpr float kTwoPi = 6.28318530718f;

// Chime: 880 Hz for 150 ms, gap, 1320 Hz for 200 ms. The LEDs pulse with it.
constexpr uint32_t kFirstToneMs = 150;
constexpr uint32_t kSecondToneStartMs = 250;
constexpr uint32_t kSecondToneMs = 200;
constexpr uint32_t kEventMs = kSecondToneStartMs + kSecondToneMs + 50;

Adafruit_NeoPixel strip(kLedCount, kLedPin, NEO_GRB + NEO_KHZ800);
i2s_chan_handle_t gTx = nullptr;
float gPhase = 0.0f;

bool gRawPressed = false;
bool gStablePressed = false;
uint32_t gRawChangeMs = 0;
uint32_t gPressCount = 0;

bool gEventActive = false;
uint32_t gEventStart = 0;
bool gLedOn = false;
uint32_t gLastErrorMs = 0;

/** Returns true while the current instant belongs to one of the tone bursts. */
bool toneBurst(uint32_t t, float* freq) {
  if (t < kFirstToneMs) {
    *freq = 880.0f;
    return true;
  }
  if (t >= kSecondToneStartMs && t < kSecondToneStartMs + kSecondToneMs) {
    *freq = 1320.0f;
    return true;
  }
  return false;
}

bool initI2s() {
  i2s_chan_config_t chanCfg =
      I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_1, I2S_ROLE_MASTER);
  esp_err_t err = i2s_new_channel(&chanCfg, &gTx, nullptr);
  if (err != ESP_OK) {
    Serial.printf("i2s_new_channel: %s\n", esp_err_to_name(err));
    return false;
  }

  i2s_std_config_t stdCfg = {};
  stdCfg.clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(kSampleRate);
  stdCfg.slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(
      I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_STEREO);
  stdCfg.gpio_cfg.mclk = I2S_GPIO_UNUSED;
  stdCfg.gpio_cfg.bclk = kPinBclk;
  stdCfg.gpio_cfg.ws = kPinLrc;
  stdCfg.gpio_cfg.dout = kPinDin;
  stdCfg.gpio_cfg.din = I2S_GPIO_UNUSED;
  stdCfg.gpio_cfg.invert_flags.mclk_inv = 0;
  stdCfg.gpio_cfg.invert_flags.bclk_inv = 0;
  stdCfg.gpio_cfg.invert_flags.ws_inv = 0;

  err = i2s_channel_init_std_mode(gTx, &stdCfg);
  if (err != ESP_OK) {
    Serial.printf("i2s_channel_init_std_mode: %s\n", esp_err_to_name(err));
    return false;
  }

  err = i2s_channel_enable(gTx);
  if (err != ESP_OK) {
    Serial.printf("i2s_channel_enable: %s\n", esp_err_to_name(err));
    return false;
  }
  return true;
}

void setLeds(bool on) {
  if (on == gLedOn) {
    return;
  }
  gLedOn = on;
  strip.clear();
  if (on) {
    for (uint16_t i = 0; i < kLedCount; ++i) {
      strip.setPixelColor(i, strip.Color(0, 255, 0));
    }
  }
  strip.show();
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
  if (!gStablePressed) {
    Serial.printf("release\n");
    return;
  }

  ++gPressCount;
  gEventActive = true;
  gEventStart = now;
  Serial.printf("press #%u at %lu ms\n", static_cast<unsigned>(gPressCount),
                static_cast<unsigned long>(now));
}

void writeAudio(bool active, uint32_t t) {
  if (gTx == nullptr) {
    return;
  }

  float freq = 0.0f;
  const float amp =
      (active && toneBurst(t, &freq)) ? kAmplitude : 0.0f;

  int16_t samples[kFramesPerWrite * 2];  // stereo interleaved
  for (size_t i = 0; i < kFramesPerWrite; ++i) {
    gPhase += kTwoPi * freq / kSampleRate;
    if (gPhase >= kTwoPi) {
      gPhase -= kTwoPi;
    }
    const int16_t sample =
        static_cast<int16_t>(sinf(gPhase) * amp * 32767.0f);
    samples[i * 2] = sample;
    samples[i * 2 + 1] = sample;
  }

  size_t written = 0;
  const esp_err_t err = i2s_channel_write(gTx, samples, sizeof(samples),
                                          &written, 1000);
  const uint32_t now = millis();
  if (err != ESP_OK && now - gLastErrorMs > 1000) {
    gLastErrorMs = now;
    Serial.printf("i2s_channel_write: %s\n", esp_err_to_name(err));
  }
}

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(300);

  Serial.println();
  Serial.println("Desk Companion - button test");
  Serial.printf("Button GPIO%u, %u LEDs on GPIO%u\n", kButtonPin, kLedCount,
                kLedPin);
  Serial.println("I2S1: BCLK 15, LRC 16, DIN 17, SD 18");

  pinMode(kButtonPin, INPUT_PULLUP);
  pinMode(kPinSd, OUTPUT);
  digitalWrite(kPinSd, HIGH);  // enable the amp

  strip.begin();
  strip.setBrightness(kLedBrightness);
  strip.clear();
  strip.show();

  if (!initI2s()) {
    Serial.println("I2S init failed, LED test only");
  } else {
    Serial.println("Ready: press the button for blink + chime");
  }
}

void loop() {
  const uint32_t now = millis();
  pollButton(now);

  uint32_t t = 0;
  if (gEventActive) {
    t = now - gEventStart;
    if (t >= kEventMs) {
      gEventActive = false;
      t = 0;
    }
  }

  setLeds(gEventActive && (t < kFirstToneMs ||
                           (t >= kSecondToneStartMs &&
                            t < kSecondToneStartMs + kSecondToneMs)));
  writeAudio(gEventActive, t);
}

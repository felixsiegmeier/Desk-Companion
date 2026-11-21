// Speech output test: SAM text-to-speech through the MAX98357A.
// Run with: pio run -e tts_test -t upload
//
// Wiring: MAX98357A BCLK 15, LRC 16, DIN 17, SD 18, VIN 5V,
//         button GPIO4 -> GND, WS2812 DIN GPIO21.
//
// Each button press speaks one phrase and cycles through SAM voices. SAM
// synthesises at 22.05 kHz internally, so the amp runs at that rate.
//
// SAM is English. German text is read with English rules, which is why the
// last phrase exists: it shows how bad that sounds and whether the project
// needs a real German voice instead.

#include <Adafruit_NeoPixel.h>
#include <Arduino.h>
#include <ESP8266SAM.h>
#include <driver/i2s_std.h>

#include "AudioOutput.h"

namespace {

constexpr gpio_num_t kPinBclk = GPIO_NUM_15;
constexpr gpio_num_t kPinLrc = GPIO_NUM_16;
constexpr gpio_num_t kPinDin = GPIO_NUM_17;
constexpr gpio_num_t kPinSd = GPIO_NUM_18;

constexpr uint32_t kSampleRate = 22050;
constexpr size_t kBlockFrames = 480;  // ~22 ms per I2S write

// SAM emits full-scale 8-bit samples and the amp adds 9 dB, so the raw stream
// is far too loud. 0.25 is -12 dB; drop to 0.15 if it still hurts.
constexpr float kVolume = 0.25f;

constexpr uint8_t kButtonPin = 4;
constexpr uint32_t kDebounceMs = 40;

constexpr uint8_t kLedPin = 21;
constexpr uint16_t kLedCount = 8;
constexpr uint8_t kLedBrightness = 48;

/** I2S sink for SAM: buffers frames and writes them in ~22 ms blocks. */
class I2sSamOutput : public AudioOutput {
 public:
  // Deliberately not called begin(): SAM calls AudioOutput::begin() itself on
  // every utterance, and that must stay a no-op instead of reallocating the
  // I2S channel.
  bool init() {
    i2s_chan_config_t chanCfg =
        I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_1, I2S_ROLE_MASTER);
    esp_err_t err = i2s_new_channel(&chanCfg, &tx_, nullptr);
    if (err != ESP_OK) {
      Serial.printf("i2s_new_channel: %s\n", esp_err_to_name(err));
      return false;
    }

    i2s_std_config_t cfg = {};
    cfg.clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(kSampleRate);
    cfg.slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT,
                                                       I2S_SLOT_MODE_STEREO);
    cfg.gpio_cfg.mclk = I2S_GPIO_UNUSED;
    cfg.gpio_cfg.bclk = kPinBclk;
    cfg.gpio_cfg.ws = kPinLrc;
    cfg.gpio_cfg.din = I2S_GPIO_UNUSED;
    cfg.gpio_cfg.dout = kPinDin;

    err = i2s_channel_init_std_mode(tx_, &cfg);
    if (err != ESP_OK) {
      Serial.printf("i2s init_std_mode: %s\n", esp_err_to_name(err));
      return false;
    }
    return true;
  }

  bool start() { return i2s_channel_enable(tx_) == ESP_OK; }

  void stop() {
    flush();
    i2s_channel_disable(tx_);
  }

  bool SetRate(int hz) override { return hz == static_cast<int>(kSampleRate); }

  bool ConsumeSample(int16_t sample[2]) override {
    buffer_[frames_ * 2] = static_cast<int16_t>(sample[0] * kVolume);
    buffer_[frames_ * 2 + 1] = static_cast<int16_t>(sample[1] * kVolume);
    if (++frames_ == kBlockFrames) {
      flush();
    }
    return true;
  }

 private:
  void flush() {
    if (frames_ == 0) {
      return;
    }
    size_t written = 0;
    if (i2s_channel_write(tx_, buffer_, frames_ * 2 * sizeof(int16_t),
                          &written, 1000) != ESP_OK) {
      Serial.println("i2s write failed");
    }
    frames_ = 0;
  }

  i2s_chan_handle_t tx_ = nullptr;
  int16_t buffer_[kBlockFrames * 2] = {};
  size_t frames_ = 0;
};

struct Phrase {
  ESP8266SAM::SAMVoice voice;
  const char* text;
};

constexpr Phrase kPhrases[] = {
    {ESP8266SAM::VOICE_SAM, "Hello. I am your desk companion."},
    {ESP8266SAM::VOICE_ROBOT, "I can hear you very well."},
    {ESP8266SAM::VOICE_ELF, "Let us build something today."},
    // Same sentence in German, read with English rules on purpose.
    {ESP8266SAM::VOICE_SAM, "Hallo, ich bin dein Schreibtisch Begleiter."},
};
constexpr size_t kPhraseCount = sizeof(kPhrases) / sizeof(kPhrases[0]);

Adafruit_NeoPixel strip(kLedCount, kLedPin, NEO_GRB + NEO_KHZ800);
I2sSamOutput audio;
ESP8266SAM sam;

bool gRawPressed = false;
bool gStablePressed = false;
uint32_t gRawChangeMs = 0;
bool gSpeakRequested = false;
size_t gPhraseIndex = 0;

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
  if (gStablePressed) {
    gSpeakRequested = true;
  }
}

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(300);

  Serial.println();
  Serial.println("Desk Companion - SAM speech test");
  Serial.printf("I2S1 at %u Hz, %u phrases, press the button\n",
                static_cast<unsigned>(kSampleRate),
                static_cast<unsigned>(kPhraseCount));
  pinMode(kButtonPin, INPUT_PULLUP);
  pinMode(kPinSd, OUTPUT);
  digitalWrite(kPinSd, HIGH);

  strip.begin();
  strip.setBrightness(kLedBrightness);
  setLeds(0, 0, 4, false);

  if (!audio.init()) {
    Serial.println("audio init failed");
  }
}

void loop() {
  const uint32_t now = millis();
  pollButton(now);

  if (gSpeakRequested) {
    gSpeakRequested = false;

    const Phrase& phrase = kPhrases[gPhraseIndex];
    Serial.printf("speaking phrase %u, voice %d: %s\n",
                  static_cast<unsigned>(gPhraseIndex),
                  static_cast<int>(phrase.voice), phrase.text);
    setLeds(0, 0, 96, true);
    if (!audio.start()) {
      Serial.println("i2s enable failed");
    } else {
      sam.SetVoice(phrase.voice);
      const uint32_t start = millis();
      sam.Say(&audio, phrase.text);
      audio.stop();
      Serial.printf("  done in %lu ms\n", millis() - start);
    }
    setLeds(0, 0, 4, false);

    gPhraseIndex = (gPhraseIndex + 1) % kPhraseCount;

    while (digitalRead(kButtonPin) == LOW) {
      delay(10);
    }
    delay(50);
  }
}

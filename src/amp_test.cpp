// Temporary I2S test for the MAX98357A amplifier.
// Wiring: BCLK GPIO15, LRC GPIO16, DIN GPIO17, SD GPIO18, VIN 5V, GND common.
// Run with: pio run -e amp_test -t upload
//
// The MAX98357A expects standard I2S (Philips). The same sample is sent on
// both channels, so the amp plays regardless of its channel-select wiring.
// Amplitude is 10 % of full scale; the amp has 9 dB fixed gain.

#include <Arduino.h>
#include <driver/i2s_std.h>
#include <math.h>

namespace {

constexpr gpio_num_t kPinBclk = GPIO_NUM_15;
constexpr gpio_num_t kPinLrc = GPIO_NUM_16;
constexpr gpio_num_t kPinDin = GPIO_NUM_17;
constexpr gpio_num_t kPinSd = GPIO_NUM_18;

constexpr uint32_t kSampleRate = 44100;
constexpr size_t kFramesPerWrite = 256;
constexpr float kAmplitude = 0.10f;  // 10 % of full scale
constexpr float kTwoPi = 6.28318530718f;

i2s_chan_handle_t gTx = nullptr;
float gPhase = 0.0f;

// 4 s loop: 440 Hz, pause, 880 Hz, pause, 660 -> 880 Hz chirp, pause.
void toneState(uint32_t t, float* freq, float* amp) {
  if (t < 800) {
    *freq = 440.0f;
    *amp = kAmplitude;
  } else if (t < 1100) {
    *amp = 0.0f;
  } else if (t < 1900) {
    *freq = 880.0f;
    *amp = kAmplitude;
  } else if (t < 2200) {
    *amp = 0.0f;
  } else if (t < 2700) {
    *freq = 660.0f + 220.0f * (t - 2200) / 500.0f;
    *amp = kAmplitude;
  } else {
    *amp = 0.0f;
  }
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

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(300);

  Serial.println();
  Serial.println("Desk Companion - MAX98357A test");
  Serial.printf("I2S1: BCLK %d, LRC %d, DIN %d, SD %d\n", kPinBclk, kPinLrc,
                kPinDin, kPinSd);

  pinMode(kPinSd, OUTPUT);
  digitalWrite(kPinSd, HIGH);  // enable the amp

  if (!initI2s()) {
    Serial.println("I2S init failed");
    return;
  }
  Serial.println("Playing 440/880 Hz and a chirp at 10% amplitude");
}

void loop() {
  float freq = 0.0f;
  float amp = 0.0f;
  toneState(millis() % 4000, &freq, &amp);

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
  esp_err_t err = i2s_channel_write(gTx, samples, sizeof(samples), &written,
                                    1000);
  if (err != ESP_OK) {
    Serial.printf("i2s_channel_write: %s\n", esp_err_to_name(err));
    delay(100);
  }
}

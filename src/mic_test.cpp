// Temporary INMP441 test sketch.
// Run with: pio run -e mic_test -t upload
//
// Wiring: VDD 3V3, GND GND, SCK GPIO5, WS GPIO6, SD GPIO7, L/R GND (left).
// Note: SD here is the mic's data output, not the amplifier's shutdown pin.
//
// The mic sends 24-bit samples left-aligned in 32-bit slots, so the top 16
// bits are the audio. A one-pole high-pass removes the DC offset, then every
// 20 ms frame prints three numbers (Serial Plotter friendly):
//
//   dc    mean of the raw 16-bit samples
//   rms   level after the high-pass, 16-bit scale
//   peak  absolute peak in the same frame
//
// Quiet room: rms tens to a few hundred. Speech: peaks in the thousands.

#include <Arduino.h>
#include <driver/i2s_std.h>
#include <math.h>

namespace {

constexpr gpio_num_t kPinSck = GPIO_NUM_5;
constexpr gpio_num_t kPinWs = GPIO_NUM_6;
constexpr gpio_num_t kPinSd = GPIO_NUM_7;

constexpr uint32_t kSampleRate = 16000;
constexpr size_t kFrameSamples = 320;  // 20 ms at 16 kHz

// One-pole high-pass, cutoff around 13 Hz at 16 kHz.
constexpr float kHpAlpha = 0.995f;

i2s_chan_handle_t gRx = nullptr;
float gHpPrevIn = 0.0f;
float gHpPrevOut = 0.0f;

uint32_t gFrameCount = 0;
int32_t gMaxRms = 0;
int32_t gMaxPeak = 0;

float highPass(float x) {
  const float y = x - gHpPrevIn + kHpAlpha * gHpPrevOut;
  gHpPrevIn = x;
  gHpPrevOut = y;
  return y;
}

bool initI2s() {
  i2s_chan_config_t chanCfg =
      I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
  esp_err_t err = i2s_new_channel(&chanCfg, nullptr, &gRx);
  if (err != ESP_OK) {
    Serial.printf("i2s_new_channel: %s\n", esp_err_to_name(err));
    return false;
  }

  i2s_std_config_t stdCfg = {};
  stdCfg.clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(kSampleRate);
  // INMP441 puts its 24 bits in the top of the 32-bit slot.
  stdCfg.slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(
      I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_MONO);
  stdCfg.gpio_cfg.mclk = I2S_GPIO_UNUSED;
  stdCfg.gpio_cfg.bclk = kPinSck;
  stdCfg.gpio_cfg.ws = kPinWs;
  stdCfg.gpio_cfg.dout = I2S_GPIO_UNUSED;
  stdCfg.gpio_cfg.din = kPinSd;
  stdCfg.gpio_cfg.invert_flags.mclk_inv = 0;
  stdCfg.gpio_cfg.invert_flags.bclk_inv = 0;
  stdCfg.gpio_cfg.invert_flags.ws_inv = 0;

  err = i2s_channel_init_std_mode(gRx, &stdCfg);
  if (err != ESP_OK) {
    Serial.printf("i2s_channel_init_std_mode: %s\n", esp_err_to_name(err));
    return false;
  }

  err = i2s_channel_enable(gRx);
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
  Serial.println("Desk Companion - INMP441 test");
  Serial.printf("I2S0: SCK %d, WS %d, SD %d, %u Hz mono\n", kPinSck, kPinWs,
                kPinSd, kSampleRate);

  if (!initI2s()) {
    Serial.println("I2S init failed");
    return;
  }
  Serial.println("columns: dc rms peak (one line per 20 ms)");
}

void loop() {
  if (gRx == nullptr) {
    return;
  }

  int32_t raw[kFrameSamples];
  size_t bytesRead = 0;
  const esp_err_t err = i2s_channel_read(gRx, raw, sizeof(raw), &bytesRead,
                                         1000);
  if (err != ESP_OK) {
    Serial.printf("i2s_channel_read: %s\n", esp_err_to_name(err));
    delay(100);
    return;
  }
  if (bytesRead == 0) {
    return;
  }

  const size_t samples = bytesRead / sizeof(raw[0]);
  int64_t dcSum = 0;
  double squareSum = 0.0;
  int32_t peak = 0;

  for (size_t i = 0; i < samples; ++i) {
    const int32_t s16 = raw[i] >> 16;  // top 16 of the 24-bit sample
    dcSum += s16;

    const float y = highPass(static_cast<float>(s16));
    squareSum += static_cast<double>(y) * y;

    const int32_t mag = s16 < 0 ? -s16 : s16;
    if (mag > peak) {
      peak = mag;
    }
  }

  const int32_t dc = static_cast<int32_t>(dcSum / static_cast<int64_t>(samples));
  const int32_t rms =
      static_cast<int32_t>(sqrt(squareSum / static_cast<double>(samples)));

  if (rms > gMaxRms) {
    gMaxRms = rms;
  }
  if (peak > gMaxPeak) {
    gMaxPeak = peak;
  }

  // Serial Plotter: three numeric columns, nothing else.
  Serial.printf("%d\t%d\t%d\n", dc, rms, peak);

  ++gFrameCount;
  if (gFrameCount == 50) {
    Serial.println();
    if (gMaxPeak == 0 && gMaxRms == 0) {
      Serial.println(
          "verdict: all samples zero - check SD (data out), SCK, WS, 3V3 and "
          "L/R to GND");
    } else if (gMaxRms < 3) {
      Serial.println(
          "verdict: flat signal - check L/R pin (must be GND) and mic power");
    } else {
      Serial.printf("verdict: mic alive, max rms %d, max peak %d\n", gMaxRms,
                    gMaxPeak);
    }
    Serial.println("columns: dc rms peak");
  }
}

#include "audio_out.h"

#include "devlog.h"

#include <driver/i2s_std.h>
#include <math.h>

#include "pins.h"

namespace audio_out {
namespace {

constexpr size_t kChunkFrames = 240;

// One poll() call per loop pass must outlast a face redraw (~31 ms at 40 MHz
// SPI), or the I2S ring drains between passes and the phrase stretches. 1600
// frames are 73 ms at 22.05 kHz. The buffer is static: 6 KB would not fit the
// loop stack.
constexpr size_t kPollFrames = 1600;

i2s_chan_handle_t gTx = nullptr;
const int16_t* gData = nullptr;
size_t gCount = 0;
size_t gPos = 0;
bool gRunning = false;
bool gEnabled = false;
float gLevel = 0.0f;
float gVolume = 0.8f;

/** Scales one sample by the volume, saturating instead of wrapping. */
int16_t quiet(int16_t sample) {
  const float scaled = static_cast<float>(sample) * gVolume;
  if (scaled > 32767.0f) {
    return 32767;
  }
  if (scaled < -32768.0f) {
    return -32768;
  }
  return static_cast<int16_t>(scaled);
}
uint32_t gCurrentRate = 0;

/** Builds the GPIO part of the I2S configuration. */
void fillGpio(i2s_std_config_t* cfg) {
  cfg->gpio_cfg.mclk = I2S_GPIO_UNUSED;
  cfg->gpio_cfg.bclk = static_cast<gpio_num_t>(pins::kAmpBclk);
  cfg->gpio_cfg.ws = static_cast<gpio_num_t>(pins::kAmpLrc);
  cfg->gpio_cfg.din = I2S_GPIO_UNUSED;
  cfg->gpio_cfg.dout = static_cast<gpio_num_t>(pins::kAmpDin);
}

/**
 * Switches the clock to a new rate.
 *
 * The channel cannot be re-initialised once configured, so the clock is
 * reconfigured in place. This is the call that was missing and left the
 * channel disabled after the first rate change.
 */
bool applyRate(uint32_t rate) {
  if (rate == gCurrentRate) {
    return true;
  }
  if (gEnabled) {
    i2s_channel_disable(gTx);
    gEnabled = false;
  }
  i2s_std_clk_config_t clk = I2S_STD_CLK_DEFAULT_CONFIG(rate);
  if (i2s_channel_reconfig_std_clock(gTx, &clk) != ESP_OK) {
    Log.printf("i2s: cannot set %u Hz\n", static_cast<unsigned>(rate));
    return false;
  }
  gCurrentRate = rate;
  return true;
}

/** Enables the channel if it is not already running. */
bool enableChannel() {
  if (gEnabled) {
    return true;
  }
  if (i2s_channel_enable(gTx) != ESP_OK) {
    return false;
  }
  gEnabled = true;
  return true;
}

/** Disables the channel and remembers the state. */
void disableChannel() {
  if (gEnabled) {
    i2s_channel_disable(gTx);
    gEnabled = false;
  }
}

/** Writes one block of silence, then switches the amplifier off. */
void finishOutput() {
  // Only write while the channel is enabled. Idle reached this twice in a row
  // (streamEnd and stop) and each extra write logged "channel is not enabled".
  if (gEnabled) {
    int16_t silence[kChunkFrames] = {};
    size_t written = 0;
    i2s_channel_write(gTx, silence, sizeof(silence), &written, 200);
    disableChannel();
  }
  digitalWrite(pins::kAmpSd, LOW);
  gLevel = 0.0f;
}

}  // namespace

bool begin() {
  i2s_chan_config_t chanCfg =
      I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_1, I2S_ROLE_MASTER);
  if (i2s_new_channel(&chanCfg, &gTx, nullptr) != ESP_OK) {
    return false;
  }

  i2s_std_config_t cfg = {};
  cfg.clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(16000);
  cfg.slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT,
                                                    I2S_SLOT_MODE_STEREO);
  fillGpio(&cfg);

  if (i2s_channel_init_std_mode(gTx, &cfg) != ESP_OK) {
    return false;
  }
  gCurrentRate = 16000;

  pinMode(pins::kAmpSd, OUTPUT);
  digitalWrite(pins::kAmpSd, LOW);  // amplifier off until something plays
  return true;
}

void start(const int16_t* samples, size_t count, uint32_t rate) {
  if (!applyRate(rate)) {
    return;
  }
  gData = samples;
  gCount = count;
  gPos = 0;
  digitalWrite(pins::kAmpSd, HIGH);
  gRunning = enableChannel();
}

bool poll() {
  if (!gRunning) {
    return false;
  }
  if (gPos >= gCount) {
    finishOutput();
    gRunning = false;
    return false;
  }

  static int16_t out[kPollFrames * 2];
  size_t frames = gCount - gPos;
  if (frames > kPollFrames) {
    frames = kPollFrames;
  }
  double sum = 0.0;
  for (size_t i = 0; i < frames; ++i) {
    const int16_t sample = quiet(gData[gPos + i]);
    out[i * 2] = sample;
    out[i * 2 + 1] = sample;
    // The level follows the source, not the knob: the mouth should not shrink
    // just because someone turned the device down.
    sum += static_cast<double>(gData[gPos + i]) * gData[gPos + i];
  }
  gLevel = static_cast<float>(sqrt(sum / frames)) / 9000.0f;
  if (gLevel > 1.0f) {
    gLevel = 1.0f;
  }

  size_t written = 0;
  i2s_channel_write(gTx, out, frames * 2 * sizeof(int16_t), &written, 1000);
  gPos += written / (2 * sizeof(int16_t));
  return gRunning;
}

void stop() {
  gRunning = false;
  gCount = 0;
  gPos = 0;
  finishOutput();
}

bool busy() { return gRunning; }

float level() { return gLevel; }

void setVolume(float gain) {
  gVolume = gain < 0.0f ? 0.0f : (gain > 1.0f ? 1.0f : gain);
}

bool streamBegin(uint32_t rate) {
  if (!applyRate(rate)) {
    return false;
  }
  digitalWrite(pins::kAmpSd, HIGH);
  return enableChannel();
}

void streamWrite(const int16_t* mono, size_t frames) {
  int16_t stereo[512];
  size_t done = 0;
  while (done < frames) {
    size_t block = frames - done;
    if (block > 256) {
      block = 256;
    }
    double sum = 0.0;
    for (size_t i = 0; i < block; ++i) {
      const int16_t sample = quiet(mono[done + i]);
      stereo[i * 2] = sample;
      stereo[i * 2 + 1] = sample;
      sum += static_cast<double>(mono[done + i]) * mono[done + i];
    }
    gLevel = static_cast<float>(sqrt(sum / block)) / 9000.0f;
    if (gLevel > 1.0f) {
      gLevel = 1.0f;
    }
    size_t written = 0;
    i2s_channel_write(gTx, stereo, block * 2 * sizeof(int16_t), &written, 1000);
    done += block;
  }
}

void streamEnd() { finishOutput(); }

void tone(float hz, uint16_t ms, float amplitude) {
  constexpr float kTwoPi = 6.28318530718f;
  const uint32_t rate = 16000;
  const size_t total = rate * ms / 1000;

  if (!applyRate(rate) || !enableChannel()) {
    return;
  }
  digitalWrite(pins::kAmpSd, HIGH);

  const float gain = amplitude * 32767.0f;
  float phase = 0.0f;
  int16_t stereo[320];
  size_t done = 0;
  while (done < total) {
    const size_t frames = (total - done) < 160 ? (total - done) : 160;
    for (size_t i = 0; i < frames; ++i) {
      phase += kTwoPi * hz / rate;
      if (phase >= kTwoPi) {
        phase -= kTwoPi;
      }
      const int16_t sample = quiet(static_cast<int16_t>(sinf(phase) * gain));
      stereo[i * 2] = sample;
      stereo[i * 2 + 1] = sample;
    }
    size_t written = 0;
    i2s_channel_write(gTx, stereo, frames * 2 * sizeof(int16_t), &written, 1000);
    done += frames;
  }
  finishOutput();
}

}  // namespace audio_out

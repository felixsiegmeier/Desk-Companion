#include "audio_in.h"

#include <driver/i2s_std.h>
#include <esp_heap_caps.h>

#include "pins.h"

namespace audio_in {
namespace {

// Two thresholds: a high one to start, a low one to keep going. A single
// threshold cut people off whenever a word ended quietly.
// All thresholds are multiples of the measured noise floor. A quiet desk and
// a room with a fan must both work without touching constants.
constexpr float kWakeFactor = 3.0f;
constexpr float kWakeMargin = 120.0f;
// After an answer the microphone listens into the room; a distant conversation
// must not start a turn. The margin used to be 250, which put the latch at
// ~276 rms - a child at the desk often peaks at 200 and was never heard (three
// missed follow-ups in a row, 2026-11-23). The amplifier is muted before the
// latch starts, so the room really is quiet; 160 is one step above the button's
// 120 and still above a conversation across the room.
constexpr float kStrictWakeFactor = 4.0f;
constexpr float kStrictWakeMargin = 160.0f;
constexpr float kStopFactor = 1.8f;
constexpr float kStopMargin = 45.0f;
constexpr float kFloorMinimum = 18.0f;
// If nobody speaks at all, give up instead of running into the 25 s cap.
constexpr uint32_t kNoSpeechMs = 6000;

i2s_chan_handle_t gRx = nullptr;
int16_t* gBuffer = nullptr;
size_t gPos = 0;
size_t gSpeechStart = 0;
uint16_t gAbove = 0;
uint16_t gVoiced = 0;
// Persists across captures: the room does not change between turns, so the
// second turn already knows the noise floor.
float gFloor = 22.0f;
uint32_t gFrames = 0;
float gLevel = 0.0f;
bool gStrict = false;
float gLastRms = 0.0f;
bool gTriggered = false;
bool gCalibratedOnce = false;
bool gEnabled = false;

float gHpPrevIn = 0.0f;
float gHpPrevOut = 0.0f;
constexpr float kHpAlpha = 0.995f;  // one-pole high-pass, about 13 Hz

// Rolling window for the stop condition. Isolated spikes (a breath, a lip
// smack) must not keep the recording alive forever.
float gWindow[kSilenceFrames] = {};
uint16_t gWindowPos = 0;
uint16_t gWindowFilled = 0;
float gWindowSum = 0.0f;
float gSpeechRef = 0.0f;
uint32_t gGuardMs = kDefaultGuardMs;

constexpr size_t kMaxSamples = kSampleRate * kMaxSeconds;

/** Computes the frame level and updates the noise floor estimate. */
float analyseFrame(const int16_t* frame, size_t count) {
  double sum = 0.0;
  for (size_t i = 0; i < count; ++i) {
    sum += static_cast<double>(frame[i]) * frame[i];
  }
  const float rms = static_cast<float>(sqrt(sum / count));
  gLastRms = rms;
  gLevel = rms > 8000.0f ? 1.0f : rms / 8000.0f;

  // Tracks the quietest recent level, not the average: speech is transient
  // and would drag an average up. Rising is slow so a fan or a conversation
  // does not lift it within one turn.
  if (rms < gFloor) {
    gFloor = gFloor * 0.90f + rms * 0.10f;
  } else {
    gFloor = gFloor * 0.99995f + rms * 0.00005f;
  }
  return rms;
}

void pushWindow(float rms) {
  gWindowSum -= gWindow[gWindowPos];
  gWindow[gWindowPos] = rms;
  gWindowSum += rms;
  gWindowPos = static_cast<uint16_t>((gWindowPos + 1) % kSilenceFrames);
  if (gWindowFilled < kSilenceFrames) {
    ++gWindowFilled;
  }
}

// Divides by the filled entries only. With the full window length the leading
// zeros would drag the mean down and stop the recording right after the start.
float windowMean() {
  return gWindowSum / (gWindowFilled > 0 ? gWindowFilled : 1);
}

float wakeThreshold() {
  const float factor = gStrict ? kStrictWakeFactor : kWakeFactor;
  const float margin = gStrict ? kStrictWakeMargin : kWakeMargin;
  const float relative = gFloor * factor;
  const float additive = gFloor + margin;
  return relative > additive ? relative : additive;
}

// Follows both the room and the speaker: the majority of the speech level
// wins, so a quiet voice is not cut off earlier than a loud one.
float stopThreshold() {
  // 30 % of the recent speech level: a drop of about 10 dB ends the turn.
  const float relative = gSpeechRef * 0.30f;
  float value = gFloor * kStopFactor;
  const float additive = gFloor + kStopMargin;
  if (additive > value) {
    value = additive;
  }
  if (relative > value) {
    value = relative;
  }
  return value;
}

/** Warms the high-pass on the samples that are thrown away. */
void warmUp(const int32_t* raw, size_t frames) {
  for (size_t i = 0; i < frames; ++i) {
    const float x = static_cast<float>(raw[i * 2] >> 16);
    const float y = x - gHpPrevIn + kHpAlpha * gHpPrevOut;
    gHpPrevIn = x;
    gHpPrevOut = y;
  }
}

}  // namespace

bool begin() {
  if (gBuffer == nullptr) {
    gBuffer = static_cast<int16_t*>(
        heap_caps_malloc(kMaxSamples * sizeof(int16_t), MALLOC_CAP_SPIRAM));
    if (gBuffer == nullptr) {
      return false;
    }
  }

  i2s_chan_config_t chanCfg =
      I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
  if (i2s_new_channel(&chanCfg, nullptr, &gRx) != ESP_OK) {
    return false;
  }

  i2s_std_config_t cfg = {};
  cfg.clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(kSampleRate);
  cfg.slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_32BIT,
                                                    I2S_SLOT_MODE_STEREO);
  cfg.gpio_cfg.mclk = I2S_GPIO_UNUSED;
  cfg.gpio_cfg.bclk = static_cast<gpio_num_t>(pins::kMicSck);
  cfg.gpio_cfg.ws = static_cast<gpio_num_t>(pins::kMicWs);
  cfg.gpio_cfg.dout = I2S_GPIO_UNUSED;
  cfg.gpio_cfg.din = static_cast<gpio_num_t>(pins::kMicSd);

  return i2s_channel_init_std_mode(gRx, &cfg) == ESP_OK;
}

void startCapture(uint32_t guardMs, bool strict) {
  gGuardMs = guardMs;
  gStrict = strict;
  gPos = 0;
  gSpeechStart = 0;
  gAbove = 0;
  gVoiced = 0;
  gTriggered = false;
  gFrames = 0;
  gFloor = 40.0f;
  gWindowPos = 0;
  gWindowFilled = 0;
  gWindowSum = 0.0f;
  gSpeechRef = 0.0f;
  for (uint16_t i = 0; i < kSilenceFrames; ++i) {
    gWindow[i] = 0.0f;
  }

  if (!gEnabled) {
    i2s_channel_enable(gRx);
    gEnabled = true;
  }

  gHpPrevIn = 0.0f;
  gHpPrevOut = 0.0f;

  // Settle the microphone and warm up the high-pass on discarded frames.
  int32_t raw[kFrameSamples * 2];
  size_t remaining = kSampleRate * 150 / 1000;
  while (remaining > 0) {
    size_t got = 0;
    if (i2s_channel_read(gRx, raw, sizeof(raw), &got, 200) != ESP_OK) {
      break;
    }
    const size_t frames = got / (2 * sizeof(raw[0]));
    if (frames == 0) {
      break;
    }
    warmUp(raw, frames);
    remaining = frames >= remaining ? 0 : remaining - frames;
  }
}

Result poll(bool evaluate) {
  int32_t raw[kFrameSamples * 2];
  size_t got = 0;
  if (i2s_channel_read(gRx, raw, sizeof(raw), &got, 200) != ESP_OK) {
    return Result::kRecording;
  }
  const size_t frames = got / (2 * sizeof(raw[0]));
  if (frames == 0) {
    return Result::kRecording;
  }

  const size_t room = kMaxSamples - gPos;
  const size_t take = frames < room ? frames : room;
  for (size_t i = 0; i < take; ++i) {
    const float x = static_cast<float>(raw[i * 2] >> 16);
    const float y = x - gHpPrevIn + kHpAlpha * gHpPrevOut;
    gHpPrevIn = x;
    gHpPrevOut = y;
    const float limited =
        y > 32000.0f ? 32000.0f : (y < -32000.0f ? -32000.0f : y);
    gBuffer[gPos + i] = static_cast<int16_t>(limited);
  }

  const float rms = analyseFrame(&gBuffer[gPos], take);
  gPos += take;
  ++gFrames;
  const uint32_t elapsedMs = gFrames * kFrameSamples * 1000 / kSampleRate;

  if (!gCalibratedOnce) {
    gCalibratedOnce = true;
    Serial.printf("vad: noise floor %.0f, wake %.0f\n", gFloor, wakeThreshold());
  }

  if (!evaluate || elapsedMs < gGuardMs) {
    return gPos >= kMaxSamples ? Result::kOverflow : Result::kRecording;
  }
  pushWindow(rms);

  if (!gTriggered) {
    if (rms > wakeThreshold()) {
      if (++gAbove >= kTriggerFrames) {
        gTriggered = true;
        gSpeechStart = gPos > kPreRollSamples ? gPos - kPreRollSamples : 0;
        gVoiced = kTriggerFrames;
      }
    } else {
      gAbove = 0;
    }
    if (gFrames * kFrameSamples * 1000 / kSampleRate > kNoSpeechMs) {
      return Result::kTooShort;
    }
    return gPos >= kMaxSamples ? Result::kOverflow : Result::kRecording;
  }

  // The speech reference forgets loud moments gradually (half-life ~7 s), so
  // a single loud word cannot keep the threshold high for the whole turn,
  // while speaking more quietly does not end the recording immediately.
  gSpeechRef *= 0.998f;
  const float mean = windowMean();
  if (mean > gSpeechRef) {
    gSpeechRef = mean;
  }
  if (rms > stopThreshold()) {
    ++gVoiced;
  }

  // Stop on the average of the last 1.5 s, not on consecutive quiet frames.
  if (mean < stopThreshold()) {
    return gVoiced < kMinSpeechFrames ? Result::kTooShort : Result::kDone;
  }
  return gPos >= kMaxSamples ? Result::kOverflow : Result::kRecording;
}

const int16_t* samples() { return gBuffer + gSpeechStart; }

size_t sampleCount() { return gPos > gSpeechStart ? gPos - gSpeechStart : 0; }

size_t totalSamples() { return gPos; }

float level() { return gLevel; }

bool triggered() { return gTriggered; }

float noiseFloor() { return gFloor; }

float lastRms() { return gLastRms; }

void endCapture() {
  if (gEnabled) {
    i2s_channel_disable(gRx);
    gEnabled = false;
  }
}

}  // namespace audio_in

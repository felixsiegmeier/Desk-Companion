#include "audio_in.h"

#include "devlog.h"

#include <driver/i2s_std.h>
#include <esp_heap_caps.h>

#include "pins.h"

namespace audio_in {
#ifndef MIC_GAIN
#define MIC_GAIN 1.0f
#endif

namespace {

// Digital gain on the microphone, from the build. 1.0 leaves the signal alone;
// the second board runs open on a breadboard and sets more. The wake margin is an
// absolute count, so gain makes it easier to cross without touching the factor.
constexpr float kMicGain = MIC_GAIN;

// Two thresholds: a high one to start, a low one to keep going. A single
// threshold cut people off whenever a word ended quietly.
//
// The room is the baseline. Nothing is learned before the child speaks: a child
// often talks while pressing the button, so there is no quiet before a turn.
// The quiet that is certain is the one after a turn's speech has ended; the
// turn that just finished leaves it behind as the baseline for the next one.
// Start is the baseline plus a margin, stop is a drop below the baseline (or
// below a fraction of the turn's loudest level, whichever is higher).
constexpr float kWakeFactor = 1.8f;
constexpr float kWakeMargin = 80.0f;
// After an answer the microphone listens into the room; a distant conversation
// must not start a turn. The latch used to be much stricter than the button's
// margin, which made it miss the child it was opened for: measured overnight,
// a follow-up arrived at 40-124 rms while the room sat at 7-9 and the latch
// wanted 129. The strong protection is the service-side speech gate anyway, so
// the latch may sit just below the button threshold instead of above it.
constexpr float kStrictWakeFactor = 1.5f;
constexpr float kStrictWakeMargin = 60.0f;
constexpr float kFloorMinimum = 18.0f;
// Until a turn has ended once there is no baseline: the quietest frames stand in.
constexpr float kFloorFallback = 2.2f;
constexpr float kStopFactor = 1.8f;
constexpr float kStopMargin = 45.0f;
// The stop threshold above the baseline: 1.2x plus a few counts of noise.
constexpr float kBaselineStop = 1.2f;
constexpr float kBaselinePad = 8.0f;
// The 1.5 s mean is an average, the baseline is a median: a steady background
// has a mean about 15 % above its median.
constexpr float kMeanOverMedian = 1.15f;
// A baseline needs this many quiet frames (0.5 s) to replace the old one.
constexpr uint16_t kBaselineMinFrames = 25;
// Quiet at the end of a turn: the last second before it stops.
constexpr uint16_t kBaselineFrames = 50;
// One turn moves the baseline by at most this factor. The stop happens on a dip
// of the background, so a single turn can estimate low; a speech tail can
// estimate high. Neither should carry over to the next turn in full.
constexpr float kBaselineStep = 1.3f;
// Drop relative to the turn's loudest level: about -9 dB.
constexpr float kDropFraction = 0.35f;
// A drop of the mean below the stop threshold has to last this long. It was
// 0.5 s, and a tester who paused for a breath lost the rest of his sentence
// ("...erzählt. Hast du" was the whole turn): half a second of quiet is a
// breath, not the end. 0.8 s costs that much extra silence per turn.
constexpr uint16_t kDropFrames = 40;
// The 1.5 s window is mostly speech for a while after the trigger; a soft voice
// in a noisy room looks like silence for that time, so no stop is judged early.
constexpr uint32_t kHoldFrames = 60;
// Caps the turn; the 25 s buffer is only the hard limit.
constexpr uint32_t kMaxSpeechMs = 15000;
// After a reply the speaker rings (rms 650-1700 at the start of the latch, about
// 1.4 s until it is quiet). The ring is not speech, but a child talking into it
// is: a ring decays smoothly, a word starts with a jump. While the ring has not
// settled, a frame only starts a turn when it stands out from the quietest
// frame of the last 100 ms by this factor.
constexpr float kOnsetRatio = 1.3f;
constexpr uint16_t kTailFrames = 5;
constexpr uint16_t kSettleFrames = 5;
constexpr uint32_t kSettleMaxMs = 2200;
// Stops on a steady background that is above a loud speech peak (a bump, a
// fan): the cap above a real peak only applies when the peak stands out.
constexpr float kSpeechOverRoom = 2.2f;
constexpr float kAmbientCap = 0.55f;
// If nobody speaks at all, give up instead of running into the 25 s cap.
constexpr uint32_t kNoSpeechMs = 6000;
// One-pole high-pass before anything is measured, about 127 Hz. It used to sit
// at 13 Hz, which let a wandering DC offset of the microphone through: thirteen
// latch turns in a row were started by it, and 87 % of those captures' energy
// was below 60 Hz. Speech has nothing there - a child's voice starts around
// 200 Hz and carries its content above 1 kHz - so the cut costs no detection
// and buys a quiet input. It also cleans the WAV that goes to the speech
// recogniser, which was inventing "Vielen Dank." out of the same drift.
constexpr float kHpAlpha = 0.95f;

i2s_chan_handle_t gRx = nullptr;
int16_t* gBuffer = nullptr;
size_t gPos = 0;
size_t gSpeechStart = 0;
// Where the last false start ended. The next speech must not reach back past it:
// the reply's ring-down sent with a real answer made "Vielen Dank." out of it.
size_t gRearmPos = 0;
uint16_t gAbove = 0;
uint16_t gQuiet = 0;
uint16_t gBelow = 0;
uint16_t gVoiced = 0;
bool gSettled = true;
float gLoudest = 0.0f;
float gTail[kTailFrames] = {};
uint16_t gTailPos = 0;
uint16_t gTailN = 0;
uint32_t gSettledMs = 0;
bool gTriggered = false;
bool gStrict = false;
bool gEnabled = false;
bool gCalibratedOnce = false;
uint32_t gGuardMs = 600;
uint32_t gFrames = 0;
uint32_t gTriggerFrame = 0;
float gLevel = 0.0f;
float gLastRms = 0.0f;
// Persists across captures: a turn leaves its quiet behind for the next one.
float gBaseline = 0.0f;
// Persists as a fallback until the first turn has ended.
float gFloor = 22.0f;
// Loudest 1.5 s mean since the trigger; does not fade within a turn.
float gPeak = 0.0f;
float gSpeechRef = 0.0f;

// Rolling window of the last 1.5 s of frame levels, for the stop condition.
// Isolated spikes (a breath, a lip smack) must not keep the recording alive.
float gWindow[kSilenceFrames] = {};
uint16_t gWindowPos = 0;
uint16_t gWindowFilled = 0;
float gWindowSum = 0.0f;

// Frame levels of the last second, the candidates for the next baseline.
float gRecent[kBaselineFrames] = {};
uint16_t gRecentPos = 0;
uint16_t gRecentN = 0;

float gHpPrevIn = 0.0f;
float gHpPrevOut = 0.0f;

constexpr size_t kMaxSamples = kSampleRate * kMaxSeconds;

/** Computes the frame level and tracks the quietest recent level. */
float analyseFrame(const int16_t* frame, size_t count) {
  double sum = 0.0;
  for (size_t i = 0; i < count; ++i) {
    sum += static_cast<double>(frame[i]) * frame[i];
  }
  const float rms = static_cast<float>(sqrt(sum / count));
  gLastRms = rms;
  gLevel = rms > 8000.0f ? 1.0f : rms / 8000.0f;

  // Used only as the fallback until a turn has ended. Rises slowly, so a
  // talking child does not lift it within one turn.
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

/** The level the room sits at: the baseline, or the quietest frames before one. */
float roomLevel() {
  return gBaseline > 0.0f ? gBaseline : gFloor * kFloorFallback;
}

float wakeThreshold() {
  const float factor = gStrict ? kStrictWakeFactor : kWakeFactor;
  const float margin = gStrict ? kStrictWakeMargin : kWakeMargin;
  const float room = roomLevel();
  const float relative = room * factor;
  const float additive = room + margin;
  return relative > additive ? relative : additive;
}

/** The mean level below which the turn counts as over. */
float stopThreshold() {
  const float room = roomLevel();
  float value = gFloor * kStopFactor;
  const float additive = gFloor + kStopMargin;
  if (additive > value) {
    value = additive;
  }
  float ambient = room * kBaselineStop + kBaselinePad;
  if (gPeak > room * kSpeechOverRoom && ambient > gPeak * kAmbientCap) {
    ambient = gPeak * kAmbientCap;
  }
  if (ambient > value) {
    value = ambient;
  }
  // The drop is measured against this turn's loudest level. It does not fade
  // during the turn: a fading reference fell below the room after ~10 s and the
  // recording never ended (2026-11-24).
  const float relative = gPeak * kDropFraction;
  if (relative > value) {
    value = relative;
  }
  return value;
}

void pushRecent(float rms) {
  gRecent[gRecentPos] = rms;
  gRecentPos = static_cast<uint16_t>((gRecentPos + 1) % kBaselineFrames);
  if (gRecentN < kBaselineFrames) {
    ++gRecentN;
  }
}

/**
 * Takes the quiet at the end of a turn as the baseline for the next one.
 *
 * Called once the turn has ended: the last second before the stop is after the
 * speech, so it is the room without the child. A median ignores a single
 * bump; the mean factor is applied because the stop compares means.
 */
void learnBaselineFromEnd() {
  if (gRecentN < kBaselineMinFrames) {
    return;
  }
  float sorted[kBaselineFrames];
  for (uint16_t i = 0; i < gRecentN; ++i) {
    sorted[i] = gRecent[i];
  }
  // Insertion sort: at most 50 values, once per turn.
  for (uint16_t i = 1; i < gRecentN; ++i) {
    const float v = sorted[i];
    uint16_t k = i;
    while (k > 0 && sorted[k - 1] > v) {
      sorted[k] = sorted[k - 1];
      --k;
    }
    sorted[k] = v;
  }
  float fresh = sorted[gRecentN / 2] * kMeanOverMedian;
  if (gBaseline > 0.0f) {
    const float lo = gBaseline / kBaselineStep;
    const float hi = gBaseline * kBaselineStep;
    fresh = fresh < lo ? lo : (fresh > hi ? hi : fresh);
    gBaseline = (gBaseline + fresh) * 0.5f;
  } else {
    gBaseline = fresh;
  }
  Log.printf("vad: baseline %.0f from %u frames\n", gBaseline,
                static_cast<unsigned>(gRecentN));
}

/** Goes back to waiting for speech after a false start. */
void rearm() {
  gRearmPos = gPos;
  gTriggered = false;
  gAbove = 0;
  gVoiced = 0;
  gSpeechStart = 0;
  gSpeechRef = 0.0f;
  gPeak = 0.0f;
  gBelow = 0;
}

/** Warms the high-pass on the samples that are thrown away. */
void warmUp(const int32_t* raw, size_t frames) {
  for (size_t i = 0; i < frames; ++i) {
    const float x = static_cast<float>(raw[i * 2] >> 16) * kMicGain;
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
  gRearmPos = 0;
  gAbove = 0;
  gQuiet = 0;
  gBelow = 0;
  gSettled = !strict;
  gTailPos = 0;
  gTailN = 0;
  gSettledMs = 0;
  gLoudest = 0.0f;
  gVoiced = 0;
  gTriggered = false;
  gFrames = 0;
  gTriggerFrame = 0;
  gWindowPos = 0;
  gWindowFilled = 0;
  gWindowSum = 0.0f;
  gSpeechRef = 0.0f;
  gPeak = 0.0f;
  gRecentPos = 0;
  gRecentN = 0;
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
    const float x = static_cast<float>(raw[i * 2] >> 16) * kMicGain;
    const float y = x - gHpPrevIn + kHpAlpha * gHpPrevOut;
    gHpPrevIn = x;
    gHpPrevOut = y;
    const float limited =
        y > 32000.0f ? 32000.0f : (y < -32000.0f ? -32000.0f : y);
    gBuffer[gPos + i] = static_cast<int16_t>(limited);
  }

  const float rms = analyseFrame(&gBuffer[gPos], take);
  if (rms > gLoudest) {
    gLoudest = rms;
  }
  gPos += take;
  ++gFrames;
  const uint32_t elapsedMs = gFrames * kFrameSamples * 1000 / kSampleRate;

  if (!gCalibratedOnce) {
    gCalibratedOnce = true;
    Log.printf("vad: floor %.0f, baseline %.0f, wake %.0f\n", gFloor,
                  gBaseline, wakeThreshold());
  }

  if (!evaluate || elapsedMs < gGuardMs) {
    return gPos >= kMaxSamples ? Result::kOverflow : Result::kRecording;
  }
  pushWindow(rms);

  // The quietest frame of the last 100 ms: the ring's own level, for the onset
  // test below.
  gTail[gTailPos] = rms;
  gTailPos = static_cast<uint16_t>((gTailPos + 1) % kTailFrames);
  if (gTailN < kTailFrames) {
    ++gTailN;
  }
  float tailMin = rms;
  for (uint16_t i = 0; i < gTailN; ++i) {
    if (gTail[i] < tailMin) {
      tailMin = gTail[i];
    }
  }

  if (!gTriggered && !gSettled) {
    if (rms < wakeThreshold()) {
      if (++gQuiet >= kSettleFrames) {
        gSettled = true;
      }
    } else {
      gQuiet = 0;
    }
    if (elapsedMs >= kSettleMaxMs) {
      gSettled = true;
    }
    if (gSettled) {
      gSettledMs = elapsedMs;
    }
  }

  if (!gTriggered) {
    const bool onset = gSettled || rms > tailMin * kOnsetRatio;
    if (rms > wakeThreshold() && onset) {
      if (++gAbove >= kTriggerFrames) {
        gTriggered = true;
        gTriggerFrame = gFrames;
        const size_t preroll =
            gPos > kPreRollSamples ? gPos - kPreRollSamples : 0;
        gSpeechStart = preroll > gRearmPos ? preroll : gRearmPos;
        gVoiced = kTriggerFrames;
        Log.printf("vad: trigger at %.1f s, baseline %.0f, wake %.0f\n",
                      gFrames * 0.02f, gBaseline, wakeThreshold());
      }
    } else {
      gAbove = 0;
      if (gFrames * kFrameSamples * 1000 / kSampleRate > kNoSpeechMs) {
        return Result::kTooShort;
      }
    }
    return gPos >= kMaxSamples ? Result::kOverflow : Result::kRecording;
  }

  // The speech reference is the 1.5 s mean; the drop is measured against its
  // loudest value during the turn.
  pushRecent(rms);
  const float mean = windowMean();
  if (mean > gPeak) {
    gPeak = mean;
  }
  const float stop = stopThreshold();
  if (rms > stop) {
    ++gVoiced;
  }

  const uint32_t since = gFrames - gTriggerFrame;
  const bool capped = since * kFrameSamples * 1000 / kSampleRate >= kMaxSpeechMs;
  // The drop has to last: one quiet window is a breath, half a second below the
  // threshold is the end of the sentence.
  gBelow = mean < stop ? gBelow + 1 : 0;
  const bool quiet = since >= kHoldFrames && gBelow >= kDropFrames;
  if (quiet || capped) {
    Log.printf("vad: end %s after %.1f s, mean %.0f, stop %.0f, baseline "
                  "%.0f, peak %.0f, voiced %u\n",
                  capped ? "cap" : "quiet", since * 0.02f, mean, stop, gBaseline,
                  gPeak, static_cast<unsigned>(gVoiced));
    if (gVoiced < kMinSpeechFrames) {
      // It never sounded like speech: a burst of noise fired the trigger.
      // Keep listening instead of ending the turn on a false start.
      rearm();
      return gPos >= kMaxSamples ? Result::kOverflow : Result::kRecording;
    }
    if (quiet) {
      learnBaselineFromEnd();
    }
    return Result::kDone;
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

float baseline() { return gBaseline; }

bool settled() { return gSettled; }

float wakeLevel() { return wakeThreshold(); }

float peakLevel() { return gPeak; }

float loudestLevel() { return gLoudest; }

uint32_t settledMs() { return gSettledMs; }

void endCapture() {
  if (gEnabled) {
    i2s_channel_disable(gRx);
    gEnabled = false;
  }
}

}  // namespace audio_in

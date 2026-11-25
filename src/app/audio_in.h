// Microphone capture with energy VAD.
//
// The capture runs frame by frame so the UI keeps animating. Speech start is
// detected with a few frames of hysteresis on an adaptive noise floor, and the
// samples before the trigger are kept, so the first syllable is not lost.
#pragma once

#include <Arduino.h>

namespace audio_in {

constexpr uint32_t kSampleRate = 16000;
constexpr size_t kMaxSeconds = 25;                       // soft cap, sent anyway
// Generous: the trigger only fires once the level crosses the threshold, so
// a quietly started word would otherwise lose its beginning.
constexpr size_t kPreRollSamples = kSampleRate * 1500 / 1000;
constexpr uint16_t kFrameSamples = 320;                  // 20 ms
constexpr uint16_t kTriggerFrames = 5;                   // 100 ms above threshold
// The microphone's I2S clock and the amplifier's tail need about a second to
// settle. During that time the VAD stays blind and the ambient noise floor is
// measured, so every threshold afterwards is relative to the actual room.
constexpr uint32_t kCalibrateMs = 300;
constexpr uint32_t kDefaultGuardMs = 600;
// A child pausing for a breath is normal. 1.4 s of averaged silence ends the
// turn; anything shorter cut people off mid-thought.
constexpr uint16_t kSilenceFrames = 75;                  // 1500 ms
constexpr uint16_t kMinSpeechFrames = 15;                // 300 ms of speech

/** States returned by the capture poll. */
enum class Result : uint8_t { kRecording, kDone, kTooShort, kOverflow };

/** Prepares the I2S input. Returns false if the driver refuses. */
bool begin();

/** Starts a new capture and clears the buffer.
 *
 * Args:
 *   guardMs: milliseconds at the start during which the VAD stays blind. The
 *     amplifier needs longer to stop ringing than the microphone when idle.
 *   strict: raise the start threshold, for captures that run after an answer.
 *     A child at the desk speaks far louder than a conversation two metres
 *     away, and the latch should not pick up the room.
 */
void startCapture(uint32_t guardMs = 600, bool strict = false);

/** Reads one 20 ms frame and advances the VAD.
 *
 * Args:
 *   evaluate: when false the frame is stored but the VAD ignores it. Used for
 *     the first moments after the amplifier stops, where it still pops.
 */
Result poll(bool evaluate = true);

/** Returns the captured samples, trimmed to the actual speech. */
const int16_t* samples();

/** Returns how many samples `samples()` holds. */
size_t sampleCount();

/** Returns how many samples were recorded since startCapture(). */
size_t totalSamples();

/** Returns the mean level of the last frame, 0..1, for the UI. */
float level();

/** Tells whether speech has been detected since startCapture(). */
bool triggered();

/** Returns the tracked noise floor, for diagnostics. */
float noiseFloor();

/** Returns the RMS of the last analysed frame, for diagnostics. */
float lastRms();

/** Returns the baseline (quiet after the last turn), 0 until one exists. */
float baseline();

/** Returns the start threshold of the current capture, rms. */
float wakeLevel();

/** Returns the loudest 1.5 s mean of the current turn, rms. */
float peakLevel();

/** Returns the loudest frame of the current capture, rms. */
float loudestLevel();

/** Tells whether the reply's ring has settled (always true for a button turn). */
bool settled();

/** Returns the time (ms since capture start) at which the tail had settled. */
uint32_t settledMs();

/** Releases the I2S channel; call when idle to save power and stay silent. */
void endCapture();

}  // namespace audio_in

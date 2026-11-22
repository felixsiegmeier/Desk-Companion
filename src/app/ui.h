// Face and LED strip. Both show the same state, so the device reads the same
// from across the desk and from up close.
//
// The face is drawn from primitives, no assets: every expression is a set of
// parameters that are blended towards the target, so moods glide instead of
// snapping. Blinking, gaze drift and the head bob run on top.
//
// The stick sits under the display on the base, so it is a horizontal row:
// every animation travels left and right, never up and down.
#pragma once

#include <Arduino.h>

namespace ui {

/** States the device can display. */
enum class State : uint8_t {
  kIdle,
  kListening,
  kLatch,
  kThinking,
  kSpeaking,
  kError,
};

/** Prepares display and LED strip. */
bool begin();

/** Switches the displayed state. */
void setState(State state);

/** Sets the latch countdown, 1.0 at the start and 0.0 when it expires. */
void setProgress(float progress);

/**
 * Sets the current audio activity, 0..1.
 *
 * The microphone level while listening, the playback level while speaking. Both
 * the mouth and the stick follow it.
 */
void setLevel(float level);

/** Redraws; call from the main loop. */
void tick(uint32_t now);

}  // namespace ui

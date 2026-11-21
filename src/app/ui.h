// Face and LED stick. Both show the same state, so the device reads the same
// from across the desk and from up close.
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

/** Sets the speaking level, 0..1, used for the mouth. */
void setLevel(float level);

/** Redraws; call from the main loop. */
void tick(uint32_t now);

}  // namespace ui

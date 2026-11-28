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
  kPaused,
  kError,
};

/** Moods the service can send with a reply, ordered as in ``speech.EMOTIONS``. */
enum class Emotion : uint8_t {
  kNeutral,
  kFreude,
  kNeugierig,
  kUeberrascht,
  kNachdenklich,
  kTraurig,
  kFrech,
};

/** Maps the ``X-Emotion`` header to a mood; unknown names become neutral. */
Emotion emotionFromName(const char* name);

/**
 * Sets the mood shown while speaking and for a few seconds afterwards.
 *
 * The state still wins for listening, thinking, latch and error: those carry
 * information the child needs, the mood is decoration.
 */
void setEmotion(Emotion emotion);

/** Prepares display and LED strip. */
bool begin();

/** Switches the displayed state. */
void setState(State state);

/**
 * Dims the face and blanks the strip without changing what the device does.
 *
 * An active colour override stays visible: that is how a night light survives
 * night mode. Without one, the strip is dark.
 */
void setNight(bool on);

/** Sets the latch countdown, 1.0 at the start and 0.0 when it expires. */
void setProgress(float progress);

/**
 * Sets a colour for one or a few LEDs, evenly spread.
 *
 * The colour replaces the idle glow. Listening, thinking, latch and error keep
 * their own animation. Set while speaking, it is shown for the rest of that
 * answer so the child sees the change; after that the state wins again. In
 * night mode it stays visible as the night light. One colour fills all LEDs,
 * two split the row in half, three in thirds.
 *
 * @param rgb     Two bytes per colour, up to three colours, r,g,b,r,g,b,...
 * @param count   Number of colours, 1..3.
 * @param level   Brightness, 0..1.
 * @param ms      Duration; 0 means ten minutes.
 */
void setLightOverride(const uint8_t* rgb, uint8_t count, float level, uint32_t ms);

/**
 * Shows a dot while messages are waiting.
 *
 * @param count  Number of waiting notices; 0 hides the dot.
 */
void setBadge(uint8_t count);

/**
 * Shows a green dot while a reminder is due within the next hours.
 *
 * @param count  Number of upcoming reminders; 0 hides the dot.
 */
void setReminderBadge(uint8_t count);

/**
 * Draws a timer ring that runs down.
 *
 * @param secondsLeft  Remaining time; 0 clears the ring.
 * @param totalSeconds Original duration, for the fraction.
 */
void setTimer(uint16_t secondsLeft, uint16_t totalSeconds);

/**
 * Sets the current audio activity, 0..1.
 *
 * The microphone level while listening, the playback level while speaking. The
 * stick follows it in every state; the mouth only while the robot speaks.
 */
void setLevel(float level);

/** Redraws; call from the main loop. */
void tick(uint32_t now);

}  // namespace ui

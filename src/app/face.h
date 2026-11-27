// The face: one big eye, a brow and a mouth, drawn from primitives.
//
// An expression is a set of numbers (Params) that the caller blends towards a
// target, so moods glide instead of snapping. Blinking, gaze drift and
// glances (Life) and the speaking mouth run on top. The colours of the white
// and of the iris are not part of an expression: the caller picks the white
// per state (View), the iris stays green.
//
// Everything is in pixels of a 240x240 round display. The look was chosen from
// the options in docs/face/; the first face is kept in archive/face-v1-two-eyes/.
#pragma once

#include <stdint.h>

#include "lcd.h"

namespace face {

using Canvas = lgfx::LGFX_Sprite;

/** What the face is showing; picks the little extras around the eye. */
enum class Mood : uint8_t {
  kNeutral,
  kHappy,
  kCurious,
  kSurprised,
  kThoughtful,
  kSad,
  kCheeky,
  kListen,
  kThink,
  kSleep,
  kSorry,
};

/** One expression. Zero is the relaxed default. */
struct Params {
  float lidTop;      // px of the eye covered from above; 200 closes it
  float lidAngle;    // px the lid's outer ends sit lower (sad) or higher (stern)
  float lidSkew;     // px added to the left end, taken from the right: one heavy lid
  float lidBottom;   // px covered from below, a cheek pushing up: a happy squint
  float eyeGrow;     // px added to the eye's radii
  float irisX;       // px, where the eye looks
  float irisY;
  float irisScale;   // 1.0 normal
  float pupilScale;  // pupil radius as a fraction of the iris, 0.3 .. 0.65
  float browRaise;   // px the brow sits higher
  float browTilt;    // px the brow's ends sit higher (stern, V) or lower (worried, ^)
  float browSkew;    // px the right end sits higher than the left
  float mouthCurve;  // -1 frown, 0 flat, +1 smile
  float mouthSkew;   // px the right corner is pulled up: a smirk
  float mouthOpen;   // 0 closed, 1 wide open
};

// States. kCalm is what the face returns to.
inline constexpr Params kCalm = {0, 0, 0, 0, 0, 0, 0, 1.00f, 0.46f, 0, 0, 0, 0.22f, 0, 0};
inline constexpr Params kAttentive = {0, 0, 0, 0, 4, 0, -3, 1.04f, 0.52f, 9, 0, 0, 0.10f, 0, 0};
inline constexpr Params kWaiting = {5, 0, 0, 0, 0, 0, 5, 1.00f, 0.50f, 1, 0, 0, 0.12f, 0, 0};
inline constexpr Params kPondering = {8, -4, 0, 0, 0, 20, -13, 1.00f, 0.44f, 6, 2, 7, -0.10f, 0, 0.04f};
inline constexpr Params kTalking = {0, 0, 0, 0, 0, 0, 0, 1.00f, 0.50f, 3, 0, 0, 0.45f, 0, 0.18f};
inline constexpr Params kSorry = {14, 14, 0, 0, 0, 0, 7, 1.00f, 0.62f, -1, -10, 0, -0.75f, 0, 0};
// Asleep: the lid is shut, the face is only a line.
inline constexpr Params kAsleep = {200, 0, 0, 0, 0, 0, 2, 1.00f, 0.46f, -2, 0, 0, 0.05f, 0, 0};

// One expression per mood, in the order of ui::Emotion.
inline constexpr uint8_t kMoodCount = 7;
inline constexpr Params kMoods[kMoodCount] = {
    /* neutral      */ {0, 0, 0, 0, 0, 0, 0, 1.00f, 0.46f, 0, 0, 0, 0.20f, 0, 0},
    /* freude       */ {0, 0, 0, 18, 0, 0, -3, 1.06f, 0.58f, 9, -4, 0, 0.90f, 0, 0},
    /* neugierig    */ {0, 0, 0, 0, 3, 12, -9, 1.00f, 0.50f, 7, 0, 9, 0.30f, 3, 0.10f},
    /* ueberrascht  */ {0, 0, 0, 0, 7, 0, 0, 0.95f, 0.30f, 12, -4, 0, 0.05f, 0, 0.70f},
    /* nachdenklich */ {7, -3, 0, 0, 0, 18, -12, 1.00f, 0.44f, 5, 2, 8, -0.10f, 0, 0.05f},
    /* traurig      */ {12, 16, 0, 0, 0, 0, 8, 1.04f, 0.64f, -2, -12, 0, -0.85f, 0, 0},
    /* frech        */ {16, -6, 8, 0, 0, -11, 1, 1.00f, 0.48f, 5, 0, 10, 0.65f, 5, 0.05f},
};
inline constexpr const char* kMoodNames[kMoodCount] = {
    "neutral", "freude", "neugierig", "ueberrascht",
    "nachdenklich", "traurig", "frech"};

/** What the caller decides per frame, outside the expression. */
struct View {
  uint8_t r = 190, g = 225, b = 255;  // the white of the eye, brow and mouth
  float lum = 1.0f;                   // iris brightness, 1.0 normal, low at night
  float blink = 1.0f;                 // 1.0 open, 0.0 shut
  float gazeX = 0.0f;                 // px added to the iris offset
  float gazeY = 0.0f;
  int32_t bob = 0;                    // px the whole face moves down
  float mouth = 0.0f;                 // 0..1 mouth opening, already smoothed
  bool tongue = false;                // a wide open mouth shows a pink tongue
};

/** The extras around the eye for one mood. */
struct Extras {
  Mood mood = Mood::kNeutral;
  float fade = 1.0f;   // 0..1, how far the extras have faded in (or out)
  float level = 0.0f;  // microphone level 0..1, shown while listening
  float lum = 1.0f;    // overall brightness, low at night
};

/** Moves cur towards target; frame-rate independent. */
void blend(Params& cur, const Params& target, float dt);

/** Draws eye, brow and mouth. The caller clears the canvas first. */
void draw(Canvas& canvas, const Params& params, const View& view);

/**
 * Draws what sits behind the face: a stuck-out tongue.
 * Call before draw().
 */
void drawUnder(Canvas& canvas, const Extras& extras, uint32_t now);

/**
 * Draws what floats around the face: cheeks, sparkles, "?" and "!", tears, sweat, Zs,
 * thinking dots and the listening bars. Call after draw().
 */
void drawOver(Canvas& canvas, const Extras& extras, uint32_t now);

/** The little things that keep the face alive: blinks, drift and glances. */
class Life {
 public:
  /** Starts the timers; call once. */
  void begin(uint32_t now);

  /** Returns the blink envelope for now, 1.0 open and 0.0 shut. */
  float blink(uint32_t now);

  /**
   * Computes the gaze offset.
   *
   * @param now       Time in ms.
   * @param dt        Seconds since the last call.
   * @param glances   Whether the eye may wander off now.
   * @param x         Out: px added to the iris x.
   * @param y         Out: px added to the iris y.
   */
  void gaze(uint32_t now, float dt, bool glances, float& x, float& y);

 private:
  uint32_t blinkStart_ = 0;
  uint32_t nextBlink_ = 0;
  uint32_t nextGlance_ = 0;
  float glanceX_ = 0, glanceY_ = 0;
  float targetX_ = 0, targetY_ = 0;
};

}  // namespace face

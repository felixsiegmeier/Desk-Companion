// The matrix face (design base_p): a round field of dots, blue on dark.
//
// Eyes, brows and mouths are shapes on a 25x25 grid of dots inside the round
// display. Each dot fades towards its target, so a change of mood flows across
// the field instead of snapping. Eyes carry a shine that follows the gaze,
// cheeks, tongue and tears have their own colour, and every mood has a small
// motion of its own (sparkles, a tear, Zs). Blinks, a gentle shimmer and the
// speaking mouth run on top. Only the Mika build uses it (-DFACE_MATRIX).
#pragma once

#include <stdint.h>

#include "lcd.h"

namespace matrix {

using Canvas = lgfx::LGFX_Sprite;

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

/** What the caller decides per frame. */
struct Frame {
  Mood mood = Mood::kNeutral;
  bool talking = false;  // the mouth follows `mouth`
  float mouth = 0.0f;    // 0..1 opening, already smoothed by the caller
  bool blink = false;    // eyes shut for this frame
  float gazeX = 0.0f;    // where the eyes look, px as in the cyclops face
  float gazeY = 0.0f;
  float level = 0.0f;    // microphone level 0..1, shown while listening
  uint8_t r = 70, g = 170, b = 255;  // colour of a lit dot
  float lum = 1.0f;      // overall brightness, low at night
};

/** Draws the field for this frame. The caller clears the canvas first. */
void draw(Canvas& canvas, const Frame& frame, uint32_t now, float dt);

}  // namespace matrix

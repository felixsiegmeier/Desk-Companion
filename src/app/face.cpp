#include "face.h"

#include <Arduino.h>
#include <math.h>

namespace face {
namespace {

constexpr int32_t kCx = 120;
constexpr int32_t kCy = 100;
constexpr int32_t kRx = 62;
constexpr int32_t kRy = 56;
constexpr int32_t kIrisR = 32;
constexpr int32_t kBrowGap = 11;
constexpr int32_t kBrowHalf = 44;
constexpr int32_t kBrowWidth = 7;
constexpr int32_t kMouthY = 184;
constexpr int32_t kMouthHalf = 30;
constexpr float kBlendSeconds = 0.09f;
constexpr float kBlinkMs = 150.0f;

// The iris is the green of the cat eyes in docs/face/.
constexpr uint8_t kIrisRim[3] = {110, 152, 46};
constexpr uint8_t kIris[3] = {190, 230, 90};
constexpr uint8_t kIrisGlow[3] = {224, 250, 142};
constexpr uint8_t kPupil[3] = {6, 14, 8};

constexpr float Params::* kFields[] = {
    &Params::lidTop,     &Params::lidAngle,   &Params::lidSkew,
    &Params::lidBottom,  &Params::eyeGrow,    &Params::irisX,
    &Params::irisY,      &Params::irisScale,  &Params::pupilScale,
    &Params::browRaise,  &Params::browTilt,   &Params::browSkew,
    &Params::mouthCurve, &Params::mouthSkew,  &Params::mouthOpen,
};

float clampf(float v, float lo, float hi) {
  return v < lo ? lo : (v > hi ? hi : v);
}

uint16_t tint(Canvas& c, const uint8_t rgb[3], float lum) {
  return c.color565(static_cast<uint8_t>(rgb[0] * lum),
                    static_cast<uint8_t>(rgb[1] * lum),
                    static_cast<uint8_t>(rgb[2] * lum));
}

/** Draws a thick line as a row of filled circles. */
void thickLine(Canvas& c, int32_t x0, int32_t y0, int32_t x1, int32_t y1,
               int32_t width, uint16_t color) {
  const int32_t steps = 18;
  for (int32_t i = 0; i <= steps; ++i) {
    c.fillCircle(x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps,
                 width / 2, color);
  }
}

/** Draws a quadratic bezier as a row of filled circles. */
void curve(Canvas& c, int32_t x0, int32_t y0, int32_t cx, int32_t cy,
           int32_t x1, int32_t y1, int32_t width, uint16_t color) {
  constexpr int32_t kSteps = 36;
  for (int32_t i = 0; i <= kSteps; ++i) {
    const float t = static_cast<float>(i) / kSteps;
    const float u = 1.0f - t;
    c.fillCircle(static_cast<int32_t>(u * u * x0 + 2 * u * t * cx + t * t * x1),
                 static_cast<int32_t>(u * u * y0 + 2 * u * t * cy + t * t * y1),
                 width / 2, color);
  }
}

/** Fills the quad a, b, c, d with two triangles. */
void quad(Canvas& cv, int32_t ax, int32_t ay, int32_t bx, int32_t by,
          int32_t cx, int32_t cy, int32_t dx, int32_t dy, uint16_t color) {
  cv.fillTriangle(ax, ay, bx, by, cx, cy, color);
  cv.fillTriangle(ax, ay, cx, cy, dx, dy, color);
}

void drawEye(Canvas& c, const Params& p, const View& v, uint16_t white) {
  const int32_t cy = kCy + v.bob;
  const int32_t rx = kRx + static_cast<int32_t>(p.eyeGrow);
  const int32_t ry = kRy + static_cast<int32_t>(p.eyeGrow);
  const float height = 2.0f * ry;

  // A blink brings the upper lid down onto the lower, whatever the mood is
  // doing.
  const float closing = 1.0f - clampf(v.blink, 0.0f, 1.0f);
  float top = clampf(p.lidTop, 0.0f, height);
  float bottom = clampf(p.lidBottom, 0.0f, height);
  top += closing * fmaxf(0.0f, height * 0.86f - top);
  bottom += closing * fmaxf(0.0f, height * 0.14f - bottom);

  if (top >= height * 0.9f || top + bottom >= height * 0.97f) {
    // Shut: a soft downward line instead of a sliver of eye.
    curve(c, kCx - 44, cy - 2, kCx, cy + 22, kCx + 44, cy - 2, 7, white);
    return;
  }

  c.fillEllipse(kCx, cy, rx, ry, white);

  const float radius = kIrisR * p.irisScale;
  const float maxX = rx - radius - 5.0f;
  const float maxY = ry - radius - 5.0f;
  const int32_t ix =
      kCx + static_cast<int32_t>(clampf(p.irisX + v.gazeX, -maxX, maxX));
  const int32_t iy =
      cy + static_cast<int32_t>(clampf(p.irisY + v.gazeY, -maxY, maxY));
  const int32_t r = static_cast<int32_t>(radius);

  c.fillCircle(ix, iy, r, tint(c, kIrisRim, v.lum));
  c.fillCircle(ix, iy, r - 4, tint(c, kIris, v.lum));
  c.fillCircle(ix, iy, static_cast<int32_t>(radius * 0.66f),
               tint(c, kIrisGlow, v.lum));
  c.fillCircle(ix, iy, static_cast<int32_t>(radius * p.pupilScale),
               c.color565(kPupil[0], kPupil[1], kPupil[2]));
  const uint16_t shine = c.color565(static_cast<uint8_t>(255 * v.lum),
                                    static_cast<uint8_t>(255 * v.lum),
                                    static_cast<uint8_t>(245 * v.lum));
  c.fillCircle(ix - static_cast<int32_t>(radius * 0.32f),
               iy - static_cast<int32_t>(radius * 0.34f),
               static_cast<int32_t>(radius * 0.24f), shine);
  c.fillCircle(ix + static_cast<int32_t>(radius * 0.34f),
               iy + static_cast<int32_t>(radius * 0.30f),
               static_cast<int32_t>(radius * 0.10f) + 1, shine);

  const uint16_t black = TFT_BLACK;
  if (top > 0.5f) {
    // The upper lid is a V or a roof of two straight edges: a sad lid is
    // lower at the outer ends, a stern one is higher.
    const int32_t centre = cy - ry + static_cast<int32_t>(top);
    const int32_t left = centre + static_cast<int32_t>(p.lidAngle + p.lidSkew);
    const int32_t right = centre + static_cast<int32_t>(p.lidAngle - p.lidSkew);
    const int32_t x0 = kCx - rx - 8;
    const int32_t x1 = kCx + rx + 8;
    const int32_t up = cy - ry - 24;
    quad(c, x0, up, kCx, up, kCx, centre, x0, left, black);
    quad(c, kCx, up, x1, up, x1, right, kCx, centre, black);
  }
  if (bottom > 0.5f) {
    c.fillEllipse(kCx, cy + ry + 40 - static_cast<int32_t>(bottom), rx + 10,
                  40, black);
  }
}

void drawBrow(Canvas& c, const Params& p, const View& v, uint16_t white) {
  const int32_t ry = kRy + static_cast<int32_t>(p.eyeGrow);
  const int32_t mid = kCy + v.bob - ry - kBrowGap - static_cast<int32_t>(p.browRaise);
  const int32_t left = mid - static_cast<int32_t>(p.browTilt - p.browSkew);
  const int32_t right = mid - static_cast<int32_t>(p.browTilt + p.browSkew);
  thickLine(c, kCx - kBrowHalf, left, kCx, mid, kBrowWidth, white);
  thickLine(c, kCx, mid, kCx + kBrowHalf, right, kBrowWidth, white);
}

void drawMouth(Canvas& c, const Params& p, const View& v, uint16_t white) {
  const int32_t cy = kMouthY + v.bob;
  if (v.mouth > 0.15f) {
    const int32_t ry = static_cast<int32_t>(4 + 15 * v.mouth);
    c.fillEllipse(kCx, cy + static_cast<int32_t>(p.mouthCurve * 6.0f), 17, ry,
                  white);
    return;
  }
  const int32_t skew = static_cast<int32_t>(p.mouthSkew);
  curve(c, kCx - kMouthHalf, cy + skew / 2, kCx,
        cy + static_cast<int32_t>(p.mouthCurve * 40.0f),
        kCx + kMouthHalf, cy - skew, 8, white);
}

}  // namespace

void blend(Params& cur, const Params& target, float dt) {
  const float k = 1.0f - expf(-dt / kBlendSeconds);
  for (auto field : kFields) {
    cur.*field += (target.*field - cur.*field) * k;
  }
}

void draw(Canvas& canvas, const Params& params, const View& view) {
  const uint16_t white = canvas.color565(view.r, view.g, view.b);
  drawEye(canvas, params, view, white);
  drawBrow(canvas, params, view, white);
  drawMouth(canvas, params, view, white);
}

void Life::begin(uint32_t now) {
  blinkStart_ = 0;
  nextBlink_ = now + 2000;
  nextGlance_ = now + 3000;
}

float Life::blink(uint32_t now) {
  if (blinkStart_ == 0) {
    if (static_cast<int32_t>(now - nextBlink_) >= 0) {
      blinkStart_ = now;
    }
    return 1.0f;
  }
  const float phase = (now - blinkStart_) / kBlinkMs;
  if (phase >= 1.0f) {
    blinkStart_ = 0;
    nextBlink_ = now + 2200 + static_cast<uint32_t>(random(0, 2600));
    return 1.0f;
  }
  return fabsf(1.0f - 2.0f * phase);
}

void Life::gaze(uint32_t now, float dt, bool glances, float& x, float& y) {
  if (glances && static_cast<int32_t>(now - nextGlance_) >= 0) {
    nextGlance_ = now + 1500 + static_cast<uint32_t>(random(0, 3500));
    // One glance in four is a return to the middle, so the eye keeps coming
    // back to the child instead of wandering off for good.
    const bool home = random(0, 4) == 0;
    targetX_ = home ? 0.0f : static_cast<float>(random(-12, 13));
    targetY_ = home ? 0.0f : static_cast<float>(random(-6, 7));
  }
  if (!glances) {
    targetX_ = 0.0f;
    targetY_ = 0.0f;
  }
  const float k = 1.0f - expf(-dt / 0.06f);
  glanceX_ += (targetX_ - glanceX_) * k;
  glanceY_ += (targetY_ - glanceY_) * k;
  // The slow drift is what keeps the eye from looking painted on.
  x = glanceX_ + sinf(now / 2400.0f) * 2.0f;
  y = glanceY_ + cosf(now / 3100.0f) * 1.5f;
}

}  // namespace face

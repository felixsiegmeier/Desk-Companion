#include "ui.h"

#include <Adafruit_NeoPixel.h>
#include <math.h>
#include <strings.h>

#include "lcd.h"
#include "pins.h"

namespace ui {
namespace {

constexpr int32_t kCenter = 120;
constexpr int32_t kEyeLeft = 86;
constexpr int32_t kEyeRight = 154;
constexpr int32_t kEyeY = 96;
constexpr int32_t kEyeRx = 30;
constexpr int32_t kEyeRy = 34;
constexpr int32_t kPupilR = 13;
constexpr int32_t kBrowY = 48;
constexpr int32_t kBrowHalf = 22;
constexpr int32_t kMouthY = 172;
constexpr int32_t kMouthHalf = 38;

constexpr float kTwoPi = 6.28318530718f;
constexpr float kBlendSeconds = 0.09f;

/** One expression as a set of drawable parameters. */
struct FaceParams {
  float eyeOpen;     // 1.0 normal, >1 wide, <1 squint
  float pupilX;      // pupil offset in px
  float pupilY;
  float browRaise;   // px, negative moves the brows down
  float browTilt;    // px, positive raises the outer brow ends
  float mouthCurve;  // -1 frown, 0 flat, +1 smile
  float mouthOpen;   // 0 closed, 1 wide open
};

// The target per state. calm is the default the face returns to.
constexpr FaceParams kCalm = {1.00f, 0.0f, 0.0f, 0.0f, 0.0f, 0.18f, 0.0f};
constexpr FaceParams kAttentive = {1.08f, 0.0f, -1.0f, 4.0f, 3.0f, 0.10f, 0.0f};
constexpr FaceParams kWaiting = {0.92f, 0.0f, 1.0f, -1.0f, 0.0f, 0.08f, 0.0f};
constexpr FaceParams kPondering = {0.68f, 8.0f, -6.0f, 3.0f, 11.0f, -0.10f, 0.04f};
constexpr FaceParams kTalking = {0.90f, 0.0f, 0.0f, 2.0f, 2.0f, 0.45f, 0.18f};
constexpr FaceParams kSorry = {0.78f, 0.0f, 3.0f, -5.0f, -8.0f, -0.75f, 0.0f};
// Switched off from the phone: asleep, not broken.
constexpr FaceParams kAsleep = {0.06f, 0.0f, 2.0f, -2.0f, 0.0f, 0.05f, 0.0f};

// One expression per emotion, in the order of ui::Emotion. Taken from the face
// experiments: they read well at 240 px without eyebrows drawn twice.
constexpr FaceParams kMoods[] = {
    /* neutral      */ {1.00f, 0.0f, 0.0f, 0.0f, 0.0f, 0.15f, 0.0f},
    /* freude       */ {0.72f, 0.0f, -1.0f, 6.0f, 5.0f, 0.95f, 0.0f},
    /* neugierig    */ {1.00f, 5.0f, -4.0f, 2.0f, 11.0f, 0.30f, 0.10f},
    /* ueberrascht  */ {1.14f, 0.0f, 0.0f, 9.0f, 0.0f, 0.05f, 0.70f},
    /* nachdenklich */ {0.68f, 8.0f, -7.0f, 3.0f, 12.0f, -0.10f, 0.05f},
    /* traurig      */ {0.80f, 0.0f, 3.0f, -3.0f, -10.0f, -0.85f, 0.0f},
    /* frech        */ {0.80f, -3.0f, 0.0f, 4.0f, -4.0f, 0.65f, 0.05f},
};

constexpr uint32_t kMoodHoldMs = 4000;

const char* const kEmotionNames[] = {"neutral", "freude", "neugierig",
                                     "ueberrascht", "nachdenklich", "traurig",
                                     "frech"};

Lcd lcd;
lgfx::LGFX_Sprite canvas(&lcd);
Adafruit_NeoPixel strip(pins::kLedCount, pins::kLedStick,
                        NEO_GRB + NEO_KHZ800);

State gState = State::kIdle;
Emotion gEmotion = Emotion::kNeutral;
uint32_t gEmotionSince = 0;
float gProgress = 1.0f;
float gLevel = 0.0f;
float gStripLevel = 0.0f;
float gMouth = 0.0f;
FaceParams gFaceParams = kCalm;
uint16_t gInk = 0;
uint16_t gPupil = 0;
bool gOverrideOn = false;
bool gOverrideReveal = false;
uint8_t gOverrideCount = 1;
uint8_t gOverrideRgb[9] = {};
float gOverrideLevel = 1.0f;
uint32_t gOverrideUntil = 0;

uint8_t gBadge = 0;
uint8_t gReminderBadge = 0;
uint32_t gTimerEnd = 0;
uint32_t gTimerTotal = 0;

uint32_t gBlinkStart = 0;
uint32_t gNextBlink = 0;
uint32_t gLastDraw = 0;
uint32_t gLastFrame = 0;
bool gNight = false;

float clampUnit(float value) {
  return value < 0.0f ? 0.0f : (value > 1.0f ? 1.0f : value);
}

/** Returns the face target for the current state and mood. */
const FaceParams& targetFor(State state, uint32_t now) {
  const bool moody =
      state == State::kSpeaking ||
      (state == State::kIdle && now - gEmotionSince < kMoodHoldMs);
  if (moody) {
    return kMoods[static_cast<uint8_t>(gEmotion)];
  }
  switch (state) {
    case State::kListening:
      return kAttentive;
    case State::kLatch:
      return kWaiting;
    case State::kThinking:
      return kPondering;
    case State::kSpeaking:
      return kTalking;
    case State::kPaused:
      return kAsleep;
    case State::kError:
      return kSorry;
    case State::kIdle:
    default:
      // Night: the same sleeping face as pause, only dimmer. The device still
      // works, it just stops being a lamp.
      return gNight ? kAsleep : kCalm;
  }
}

/** Blink envelope, 1.0 open and 0.0 closed. */
float blinkOpen(uint32_t now) {
  if (gBlinkStart == 0) {
    if (static_cast<int32_t>(now - gNextBlink) >= 0) {
      gBlinkStart = now;
    }
    return 1.0f;
  }
  const float phase = (now - gBlinkStart) / 150.0f;
  if (phase >= 1.0f) {
    gBlinkStart = 0;
    gNextBlink = now + 2200 + static_cast<uint32_t>(random(0, 2600));
    return 1.0f;
  }
  return fabsf(1.0f - 2.0f * phase);
}

void drawEye(int32_t cx, int32_t cy, float open, int32_t pupilX,
             int32_t pupilY) {
  const int32_t ry = static_cast<int32_t>(kEyeRy * open);
  if (ry < 3) {
    // Fully closed: a soft lid line instead of a degenerate ellipse.
    canvas.fillRect(cx - kEyeRx, cy - 1, kEyeRx * 2, 3, gInk);
    return;
  }
  canvas.fillEllipse(cx, cy, kEyeRx, ry, gInk);
  if (open >= 0.5f) {
    const int32_t limit = ry - kPupilR + 2;
    const int32_t y = pupilY > limit ? limit : (pupilY < -limit ? -limit : pupilY);
    canvas.fillCircle(cx + pupilX, cy + y, kPupilR, gPupil);
  }
}

/** Draws a thick line as a row of filled circles. */
void thickLine(int32_t x0, int32_t y0, int32_t x1, int32_t y1, int32_t width,
               uint16_t color) {
  constexpr int32_t kSteps = 18;
  for (int32_t i = 0; i <= kSteps; ++i) {
    const int32_t x = x0 + (x1 - x0) * i / kSteps;
    const int32_t y = y0 + (y1 - y0) * i / kSteps;
    canvas.fillCircle(x, y, width / 2, color);
  }
}

void drawMouth(int32_t cy, float curve, float open) {
  if (open > 0.15f) {
    const int32_t ry = static_cast<int32_t>(4 + 16 * open);
    canvas.fillEllipse(kCenter, cy + static_cast<int32_t>(curve * 10.0f), 20, ry,
                       gInk);
    return;
  }
  // Quadratic bezier: a flat control point gives a line, an offset gives a
  // curve. This is what makes a smile without any sprite work.
  const int32_t controlY = cy + static_cast<int32_t>(curve * 58.0f);
  constexpr int32_t kSteps = 36;
  for (int32_t i = 0; i <= kSteps; ++i) {
    const float t = static_cast<float>(i) / kSteps;
    const float u = 1.0f - t;
    const float x = u * u * (kCenter - kMouthHalf) + 2 * u * t * kCenter +
                    t * t * (kCenter + kMouthHalf);
    const float y = u * u * cy + 2 * u * t * controlY + t * t * cy;
    canvas.fillCircle(static_cast<int32_t>(x), static_cast<int32_t>(y), 4, gInk);
  }
}

/** Draws the timer as a thin ring that runs down; amber, no text. */
void drawTimerRing(uint32_t now) {
  if (gTimerEnd == 0) {
    return;
  }
  const int32_t left = static_cast<int32_t>(gTimerEnd - now);
  if (left <= 0) {
    gTimerEnd = 0;
    return;
  }
  const float fraction = gTimerTotal > 0
                             ? static_cast<float>(left) / gTimerTotal
                             : 0.0f;
  constexpr int32_t kOuter = 118;
  canvas.drawArc(kCenter, kCenter, kOuter - 2, kOuter, 0,
                 fraction * 360.0f, canvas.color565(255, 170, 60));
}

void drawLatchRing() {
  constexpr int32_t kOuter = 116;
  const uint16_t color = canvas.color565(0, 90, 70);
  canvas.drawArc(kCenter, kCenter, kOuter - 6, kOuter, 0, 360, color);
  if (gProgress > 0.0f) {
    canvas.drawArc(kCenter, kCenter, kOuter - 6, kOuter, 0, gProgress * 360.0f,
                   canvas.color565(0, 220, 140));
  }
}

/** Sets the ink colour for this state, with a slow breath while idle. */
void updateInk(uint32_t now) {
  switch (gState) {
    case State::kIdle: {
      const float breathe = 0.5f + 0.5f * sinf(now / 1400.0f);
      if (gNight) {
        gInk = canvas.color565(24 + 26 * breathe, 32 + 30 * breathe,
                               44 + 34 * breathe);
      } else {
        gInk = canvas.color565(70 + 100 * breathe, 100 + 100 * breathe,
                               130 + 90 * breathe);
      }
      break;
    }
    case State::kListening:
      // Clearly mint, not white: at a glance the face must say "I hear you".
      gInk = canvas.color565(70, 250, 195);
      break;
    case State::kThinking:
      gInk = canvas.color565(240, 228, 200);
      break;
    case State::kLatch:
      gInk = canvas.color565(195, 235, 220);
      break;
    case State::kPaused:
      gInk = canvas.color565(55, 65, 82);
      break;
    case State::kError:
      gInk = canvas.color565(240, 185, 185);
      break;
    case State::kSpeaking:
    default:
      gInk = canvas.color565(215, 235, 255);
      break;
  }
}

void drawFace(uint32_t now) {
  const float dt = (now - gLastFrame) / 1000.0f;
  gLastFrame = now;

  const FaceParams& target = targetFor(gState, now);
  const float k = 1.0f - expf(-dt / kBlendSeconds);
  gFaceParams.eyeOpen += (target.eyeOpen - gFaceParams.eyeOpen) * k;
  gFaceParams.pupilX += (target.pupilX - gFaceParams.pupilX) * k;
  gFaceParams.pupilY += (target.pupilY - gFaceParams.pupilY) * k;
  gFaceParams.browRaise += (target.browRaise - gFaceParams.browRaise) * k;
  gFaceParams.browTilt += (target.browTilt - gFaceParams.browTilt) * k;
  gFaceParams.mouthCurve += (target.mouthCurve - gFaceParams.mouthCurve) * k;
  gFaceParams.mouthOpen += (target.mouthOpen - gFaceParams.mouthOpen) * k;

  // The mouth follows playback only. In listening the microphone level still
  // moves the strip, but the robot must not look as if it were talking.
  const bool speaking = gState == State::kSpeaking;
  const float wanted = speaking && gLevel > 0.02f
                           ? 0.16f + gLevel * 0.80f
                           : target.mouthOpen;
  gMouth += (wanted - gMouth) * (1.0f - expf(-dt / 0.035f));

  const float blink = blinkOpen(now);
  const float gazeX = sinf(now / 2400.0f) * 2.5f;
  const float gazeY = cosf(now / 3100.0f) * 1.5f;
  const int32_t bob =
      gState == State::kSpeaking
          ? static_cast<int32_t>(sinf(now / 160.0f) * 1.5f)
          : 0;

  updateInk(now);
  canvas.fillScreen(TFT_BLACK);

  const int32_t eyeY = kEyeY + bob;
  const int32_t pupilX = static_cast<int32_t>(gFaceParams.pupilX + gazeX);
  const int32_t pupilY = static_cast<int32_t>(gFaceParams.pupilY + gazeY);
  const float open = gFaceParams.eyeOpen * blink;
  drawEye(kEyeLeft, eyeY, open, pupilX, pupilY);
  drawEye(kEyeRight, eyeY, open, pupilX, pupilY);

  const int32_t leftY = kBrowY + bob -
                        static_cast<int32_t>(gFaceParams.browRaise +
                                             gFaceParams.browTilt);
  const int32_t rightY = kBrowY + bob -
                         static_cast<int32_t>(gFaceParams.browRaise -
                                              gFaceParams.browTilt);
  thickLine(kEyeLeft - kBrowHalf, leftY, kEyeLeft + kBrowHalf, leftY, 5, gInk);
  thickLine(kEyeRight - kBrowHalf, rightY, kEyeRight + kBrowHalf, rightY, 5,
            gInk);

  drawMouth(kMouthY + bob, gFaceParams.mouthCurve, gMouth);

  if (gState == State::kLatch) {
    drawLatchRing();
  }
  drawTimerRing(now);
  // The dots keep a fixed radius and pulse in brightness. A pulsing radius
  // snapped between 7 and 9 pixels at 30 fps, which the eye reads as flicker.
  if (gBadge > 0) {
    const float pulse = 0.72f + 0.28f * sinf(now / 900.0f * kTwoPi);
    canvas.fillCircle(196, 46, 7,
                      canvas.color565(static_cast<uint8_t>(255 * pulse),
                                       static_cast<uint8_t>(196 * pulse),
                                       static_cast<uint8_t>(84 * pulse)));
  }
  if (gReminderBadge > 0) {
    const float pulse = 0.72f + 0.28f * sinf(now / 1300.0f * kTwoPi);
    canvas.fillCircle(44, 46, 7,
                      canvas.color565(static_cast<uint8_t>(92 * pulse),
                                       static_cast<uint8_t>(230 * pulse),
                                       static_cast<uint8_t>(142 * pulse)));
  }
  canvas.pushSprite(0, 0);
}

/** Scales a colour by a factor, for brightness without a second layer. */
uint32_t dim(uint8_t r, uint8_t g, uint8_t b, float level) {
  const float k = clampUnit(level);
  return strip.Color(static_cast<uint8_t>(r * k), static_cast<uint8_t>(g * k),
                     static_cast<uint8_t>(b * k));
}

void drawStick(uint32_t now) {
  constexpr uint16_t kN = pins::kLedCount;
  constexpr float kHalf = (kN - 1) * 0.5f;
  strip.clear();

  // The raw level jumps every 30 ms chunk; driving eight LEDs straight from it
  // reads as flicker. A short low-pass keeps the movement and loses the jitter.
  static uint32_t lastStick = 0;
  const float dt = lastStick == 0 ? 0.033f : (now - lastStick) / 1000.0f;
  lastStick = now;
  const float target = clampUnit(gLevel);
  const float alpha = target > gStripLevel ? 0.10f : 0.045f;  // fast up, slow down
  gStripLevel += (target - gStripLevel) * (1.0f - expf(-dt / alpha));

  if (gOverrideOn) {
    if (static_cast<int32_t>(now - gOverrideUntil) >= 0) {
      gOverrideOn = false;
      gOverrideReveal = false;
    } else if (gNight || gState == State::kIdle ||
               (gOverrideReveal && gState == State::kSpeaking)) {
      // A very slow breath keeps it from looking like a stuck pixel. The range
      // is narrow now: colour requests should read at full strength. The
      // override replaces the idle glow, not the state: listening, thinking
      // and latch still need to be readable, and a colour set while speaking
      // is shown just long enough to prove it arrived. In night mode the
      // override is the night light itself, so it stays on through every state.
      const float breathe = 0.96f + 0.04f * sinf(now / 1800.0f * kTwoPi);
      for (uint16_t i = 0; i < kN; ++i) {
        const uint8_t segment = static_cast<uint8_t>(i * gOverrideCount / kN);
        const uint8_t* rgb = gOverrideRgb + segment * 3;
        strip.setPixelColor(i, dim(rgb[0], rgb[1], rgb[2],
                                   gOverrideLevel * breathe));
      }
      strip.show();
      return;
    }
  }

  if (gNight) {
    // Nothing at all. A strip that keeps breathing in a dark room is the whole
    // problem the mode exists for. An active override above is the exception:
    // that is the night light the child asked for.
    strip.show();
    return;
  }

  switch (gState) {
    case State::kIdle: {
      // Soft warm white on every LED, with a slow wave travelling to the
      // right. Quiet enough to ignore, alive enough to read as breathing.
      for (uint16_t i = 0; i < kN; ++i) {
        const float wave =
            0.5f + 0.5f * sinf(now / 2400.0f * kTwoPi - i * 0.7f);
        strip.setPixelColor(i, dim(255, 232, 205, 0.06f + 0.26f * wave));
      }
      break;
    }
    case State::kListening: {
      // Two pulses running from the outer ends towards the middle: the row
      // reads as a pair of ears opening. Pure teal and a higher floor keep it
      // clearly apart from the warm idle glow, even through the diffuser.
      const float front = fmodf(now / 260.0f, kHalf + 0.5f);
      const float gain = 0.55f + 1.20f * gStripLevel;
      for (uint16_t i = 0; i < kN; ++i) {
        const float edgeRef = (i < kN / 2) ? 0.0f : static_cast<float>(kN - 1);
        const float fromEdge = fabsf(static_cast<float>(i) - edgeRef);
        const float glow = expf(-fabsf(fromEdge - front) * 1.1f);
        strip.setPixelColor(i, dim(0, 230, 180, (0.16f + 0.84f * glow) * gain));
      }
      break;
    }
    case State::kLatch: {
      // The ring on the face and the row shrink together, both ending in the
      // middle, so the countdown reads from both distances.
      const float lit = kHalf * clampUnit(gProgress);
      for (uint16_t i = 0; i < kN; ++i) {
        const bool on = fabsf(static_cast<float>(i) - kHalf) <= lit;
        strip.setPixelColor(i, dim(0, 200, 150, on ? 0.70f : 0.10f));
      }
      break;
    }
    case State::kThinking: {
      // A single warm dot wanders to the right and wraps: "working on it"
      // without a spinner.
      const float pos = fmodf(now / 140.0f, kN + 5.0f) - 2.5f;
      for (uint16_t i = 0; i < kN; ++i) {
        const float glow = expf(-fabsf(static_cast<float>(i) - pos) * 0.85f);
        strip.setPixelColor(i, dim(255, 150, 40, 0.05f + glow * 0.85f));
      }
      break;
    }
    case State::kSpeaking: {
      // Bars growing from the middle outwards, white at the centre fading to
      // amber at the ends. This is the output level, so the row moves with the
      // voice.
      const float reach = 0.55f + gStripLevel * (kHalf + 0.4f);
      for (uint16_t i = 0; i < kN; ++i) {
        const float d = fabsf(static_cast<float>(i) - kHalf);
        const float v = 1.0f - d / (reach + 0.7f);
        if (v <= 0.0f) {
          continue;
        }
        const float t = d / (kHalf + 0.001f);
        const uint8_t r = static_cast<uint8_t>(255);
        const uint8_t g = static_cast<uint8_t>(255 - 90 * t);
        const uint8_t b = static_cast<uint8_t>(235 - 200 * t);
        strip.setPixelColor(i, dim(r, g, b, 0.18f + 0.82f * v));
      }
      break;
    }
    case State::kPaused:
      // Off means dark: no strip at all, the face is dim enough on its own.
      break;
    case State::kError: {
      const uint32_t phase = now % 1200;
      const bool on = phase < 140 || (phase >= 280 && phase < 420);
      for (uint16_t i = 0; i < kN; ++i) {
        strip.setPixelColor(i, dim(220, 25, 25, on ? 1.0f : 0.10f));
      }
      break;
    }
  }
  strip.show();
}

}  // namespace

bool begin() {
  lcd.init();
  lcd.setRotation(0);
  lcd.setBrightness(90);

  canvas.setColorDepth(16);
  canvas.setPsram(true);
  canvas.createSprite(lcd_cfg::kWidth, lcd_cfg::kHeight);
  if (canvas.getBuffer() == nullptr) {
    return false;
  }

  gInk = canvas.color565(190, 225, 255);
  gPupil = canvas.color565(8, 12, 30);

  strip.begin();
  strip.setBrightness(48);

  // Visible proof that the stick has power; also proves the data line works
  // before the state machine starts driving it.
  for (uint16_t i = 0; i < pins::kLedCount; ++i) {
    strip.setPixelColor(i, strip.Color(40, 0, 0));
  }
  strip.show();
  delay(700);

  const uint32_t now = millis();
  gNextBlink = now + 2000;
  gLastFrame = now;
  gEmotionSince = now - kMoodHoldMs;  // start calm, no mood from the last boot
  return true;
}

void setNight(bool on) { gNight = on; }

void setState(State state) {
  gState = state;
  if (state != State::kSpeaking) {
    // The reveal belongs to the answer that confirmed the colour. The next
    // listening, latch or idle must show its own animation again.
    gOverrideReveal = false;
  }
  if (state == State::kLatch) {
    gProgress = 1.0f;
  }
  if (state == State::kIdle) {
    // The mood of the last answer lingers a moment, then the face calms down.
    gEmotionSince = millis();
  }
}

Emotion emotionFromName(const char* name) {
  if (name == nullptr || name[0] == 0) {
    return Emotion::kNeutral;
  }
  for (uint8_t i = 0; i < sizeof(kEmotionNames) / sizeof(kEmotionNames[0]); ++i) {
    if (strcasecmp(name, kEmotionNames[i]) == 0) {
      return static_cast<Emotion>(i);
    }
  }
  return Emotion::kNeutral;
}

void setEmotion(Emotion emotion) {
  gEmotion = emotion;
  gEmotionSince = millis();
}

void setProgress(float progress) { gProgress = progress; }

void setLevel(float level) { gLevel = level; }

void setBadge(uint8_t count) { gBadge = count; }

void setReminderBadge(uint8_t count) { gReminderBadge = count; }

void setTimer(uint16_t secondsLeft, uint16_t totalSeconds) {
  if (secondsLeft == 0) {
    gTimerEnd = 0;
    gTimerTotal = 0;
    return;
  }
  gTimerEnd = millis() + static_cast<uint32_t>(secondsLeft) * 1000UL;
  gTimerTotal = totalSeconds > 0 ? totalSeconds : secondsLeft;
}

void setLightOverride(const uint8_t* rgb, uint8_t count, float level,
                      uint32_t ms) {
  gOverrideOn = true;
  // Set while speaking: show it for the rest of that answer, so the child sees
  // the colour arrive. Set anywhere else: the state keeps its animation and
  // the colour takes over in idle.
  gOverrideReveal = gState == State::kSpeaking;
  gOverrideCount = count < 1 ? 1 : (count > 3 ? 3 : count);
  for (uint8_t i = 0; i < 9; ++i) {
    gOverrideRgb[i] = rgb[i];
  }
  gOverrideLevel = clampUnit(level);
  const uint32_t hold = ms == 0 ? 600000UL : ms;
  gOverrideUntil = millis() + hold;
}

void tick(uint32_t now) {
  if (now - gLastDraw < 33) {
    return;
  }
  gLastDraw = now;
  drawFace(now);
  drawStick(now);
}

}  // namespace ui

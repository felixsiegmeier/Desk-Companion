// Emotion face demo for the round GC9A01 display.
// Run with: pio run -e face_test -t upload
//
// The face is drawn entirely from primitives: no sprites, no assets. Every
// expression is a set of parameters that are interpolated, so moods blend
// instead of snapping. Blinking and gaze drift run on top of the mood.
//
// Per mood cycle (5 s):
//   0.0-2.6 s  the mood talks: a random-walk mouth driven at syllable rate,
//              with a small vertical bob so the head moves with it
//   2.6-4.0 s  the mood rests as a still face
//   4.0-5.0 s  blend back to neutral before the next mood starts
//
// The tour runs happy, curious, surprised, bored, thinking, sad and loops.
// Neutral is the default the face returns to between moods.

#include <Arduino.h>
#include <math.h>

#include "lcd.h"

namespace {

constexpr int32_t kWidth = lcd_cfg::kWidth;
constexpr int32_t kHeight = lcd_cfg::kHeight;
constexpr int32_t kCenterX = kWidth / 2;

constexpr int32_t kEyeLeftX = 86;
constexpr int32_t kEyeRightX = 154;
constexpr int32_t kEyeY = 96;
constexpr int32_t kEyeRx = 30;
constexpr int32_t kEyeRy = 34;
constexpr int32_t kPupilR = 13;

constexpr int32_t kBrowY = 48;
constexpr int32_t kBrowHalfLen = 22;

constexpr int32_t kMouthY = 172;
constexpr int32_t kMouthHalfWidth = 40;

constexpr uint32_t kTalkMs = 2600;
constexpr uint32_t kSettleMs = 1400;
constexpr uint32_t kReturnMs = 1000;
constexpr uint32_t kMoodTotalMs = kTalkMs + kSettleMs + kReturnMs;

constexpr uint32_t kBlinkMs = 150;
constexpr float kBlendSeconds = 0.09f;  // time constant for mood blending

// Talking mouth. Only the mouth is slowed down versus the first version;
// the head bob stays as it was.
constexpr uint32_t kSyllableMinMs = 75;
constexpr uint32_t kSyllableJitterMs = 70;
constexpr uint32_t kSyllableGapPercent = 14;  // short pause between words
constexpr float kMouthFollowSeconds = 0.040f;
constexpr float kBobPeriodMs = 160.0f;

/** One expression as a set of drawable parameters. */
struct FaceParams {
  float eyeOpen;     // 1.0 normal, >1 wide, <1 squint, 0 closed
  float pupilX;      // eye pupil offset in px
  float pupilY;
  float browRaise;   // px, negative moves the brows down
  float browTilt;    // px, positive raises the outer brow ends
  float mouthCurve;  // -1 frown, 0 flat, +1 smile
  float mouthOpen;   // 0 closed, 1 wide open
};

struct Mood {
  const char* name;
  FaceParams params;
};

// Index 0 is the default the face returns to.
constexpr Mood kMoods[] = {
    {"neutral", {1.00f, 0.0f, 0.0f, 0.0f, 0.0f, 0.15f, 0.0f}},
    {"happy", {0.72f, 0.0f, -1.0f, 6.0f, 5.0f, 0.95f, 0.0f}},
    {"curious", {1.00f, 5.0f, -4.0f, 2.0f, 11.0f, 0.30f, 0.10f}},
    {"surprised", {1.14f, 0.0f, 0.0f, 9.0f, 0.0f, 0.05f, 0.70f}},
    {"bored", {0.42f, -4.0f, 4.0f, -5.0f, -4.0f, -0.25f, 0.0f}},
    {"thinking", {0.68f, 8.0f, -7.0f, 3.0f, 12.0f, -0.10f, 0.05f}},
    {"sad", {0.80f, 0.0f, 3.0f, -3.0f, -10.0f, -0.85f, 0.0f}},
};
constexpr size_t kMoodCount = sizeof(kMoods) / sizeof(kMoods[0]);

// Tour order: every mood except neutral.
constexpr size_t kTour[] = {1, 2, 3, 4, 5, 6};
constexpr size_t kTourCount = sizeof(kTour) / sizeof(kTour[0]);

constexpr size_t kDefaultMood = 0;

Lcd lcd;
lgfx::LGFX_Sprite canvas(&lcd);

uint16_t gFaceColor = 0;
uint16_t gPupilColor = 0;
uint16_t gCaptionColor = 0;

FaceParams gCurrent = kMoods[kDefaultMood].params;
size_t gTourPos = 0;
size_t gMoodIndex = kTour[0];
uint32_t gMoodStartMs = 0;
uint32_t gLastFrameMs = 0;
bool gTalking = false;

uint32_t gBlinkStartMs = 0;
uint32_t gNextBlinkMs = 0;

uint32_t gFrameCount = 0;
uint32_t gFpsWindowStart = 0;
uint32_t gFps = 0;

float gTalkLevel = 0.0f;
float gTalkTarget = 0.0f;
uint32_t gNextSyllableMs = 0;

float clampf(float v, float lo, float hi) {
  return v < lo ? lo : (v > hi ? hi : v);
}

/** Advances the talking mouth as a random walk at roughly syllable rate. */
void updateSpeech(uint32_t now, float dt) {
  if (static_cast<int32_t>(now - gNextSyllableMs) >= 0) {
    gNextSyllableMs =
        now + kSyllableMinMs + static_cast<uint32_t>(random(0, kSyllableJitterMs));
    const bool gap = random(0, 100) < kSyllableGapPercent;
    gTalkTarget =
        gap ? 0.05f : 0.35f + static_cast<float>(random(0, 60)) / 100.0f;
  }
  const float k = 1.0f - expf(-dt / kMouthFollowSeconds);
  gTalkLevel += (gTalkTarget - gTalkLevel) * k;
}

/** Draws a thick straight line as a row of filled circles. */
void thickLine(int32_t x0, int32_t y0, int32_t x1, int32_t y1, int32_t width,
               uint16_t color) {
  constexpr int32_t kSteps = 20;
  for (int32_t i = 0; i <= kSteps; ++i) {
    const int32_t x = x0 + (x1 - x0) * i / kSteps;
    const int32_t y = y0 + (y1 - y0) * i / kSteps;
    canvas.fillCircle(x, y, width / 2, color);
  }
}

void drawEye(int32_t cx, int32_t cy, float open, int32_t pupilX,
             int32_t pupilY) {
  const int32_t ry = static_cast<int32_t>(kEyeRy * open);
  if (ry < 3) {
    // Fully closed: a soft lid line instead of a degenerate ellipse.
    canvas.fillRect(cx - kEyeRx, cy - 1, kEyeRx * 2, 3, gFaceColor);
    return;
  }

  canvas.fillEllipse(cx, cy, kEyeRx, ry, gFaceColor);

  if (open >= 0.5f) {
    const int32_t limit = ry - kPupilR + 2;
    canvas.fillCircle(cx + pupilX, cy + clampf(pupilY, -limit, limit), kPupilR,
                      gPupilColor);
  }
}

void drawMouth(int32_t cy, float curve, float open) {
  if (open > 0.15f) {
    const int32_t ry = static_cast<int32_t>(4 + 16 * open);
    canvas.fillEllipse(kCenterX, cy + static_cast<int32_t>(curve * 10.0f), 20,
                       ry, gFaceColor);
    return;
  }

  // Quadratic bezier: flat control point gives a line, offset gives curve.
  const int32_t controlY = cy + static_cast<int32_t>(curve * 58.0f);
  constexpr int32_t kSteps = 36;
  for (int32_t i = 0; i <= kSteps; ++i) {
    const float t = static_cast<float>(i) / kSteps;
    const float u = 1.0f - t;
    const float x = u * u * (kCenterX - kMouthHalfWidth) +
                    2 * u * t * kCenterX + t * t * (kCenterX + kMouthHalfWidth);
    const float y = u * u * cy + 2 * u * t * controlY + t * t * cy;
    canvas.fillCircle(static_cast<int32_t>(x), static_cast<int32_t>(y), 4,
                      gFaceColor);
  }
}

void drawFace(const FaceParams& p, float blinkOpen, float gazeX, float gazeY,
              int32_t offsetY, float mouthOpen) {
  const int32_t pupilX = static_cast<int32_t>(p.pupilX + gazeX);
  const int32_t pupilY = static_cast<int32_t>(p.pupilY + gazeY);
  const float open = p.eyeOpen * blinkOpen;

  drawEye(kEyeLeftX, kEyeY + offsetY, open, pupilX, pupilY);
  drawEye(kEyeRightX, kEyeY + offsetY, open, pupilX, pupilY);

  const int32_t leftY =
      kBrowY + offsetY - static_cast<int32_t>(p.browRaise + p.browTilt);
  const int32_t rightY =
      kBrowY + offsetY - static_cast<int32_t>(p.browRaise - p.browTilt);
  thickLine(kEyeLeftX - kBrowHalfLen, leftY, kEyeLeftX + kBrowHalfLen, leftY, 5,
            gFaceColor);
  thickLine(kEyeRightX - kBrowHalfLen, rightY, kEyeRightX + kBrowHalfLen,
            rightY, 5, gFaceColor);

  drawMouth(kMouthY + offsetY, p.mouthCurve, mouthOpen);
}

void drawCaption(const char* name) {
  canvas.setTextColor(gCaptionColor);
  canvas.setTextDatum(textdatum_t::middle_center);
  canvas.setFont(&fonts::Font0);
  canvas.drawString(name, kCenterX, 214);
  canvas.setTextDatum(textdatum_t::top_left);
}

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(300);

  Serial.println();
  Serial.println("Desk Companion - face test");
  Serial.printf("Talk %.1f s, rest %.1f s, back to neutral %.1f s\n",
                kTalkMs / 1000.0, kSettleMs / 1000.0, kReturnMs / 1000.0);

  lcd.init();
  lcd.setRotation(0);
  lcd.setBrightness(90);

  // Render off-screen in PSRAM and push the finished frame in one transfer.
  // Drawing straight to the panel tears: you see the frame being built up.
  canvas.setColorDepth(16);
  canvas.setPsram(true);
  canvas.createSprite(kWidth, kHeight);
  if (canvas.getBuffer() == nullptr) {
    Serial.println("framebuffer allocation failed");
  }

  gFaceColor = canvas.color565(190, 225, 255);
  gPupilColor = canvas.color565(8, 12, 30);
  gCaptionColor = canvas.color565(70, 85, 100);

  const uint32_t now = millis();
  gMoodStartMs = now;
  gLastFrameMs = now;
  gNextBlinkMs = now + 1800;
  gNextSyllableMs = now;

  Serial.printf("Mood: %s\n", kMoods[gMoodIndex].name);
}

void loop() {
  const uint32_t now = millis();

  if (now - gMoodStartMs >= kMoodTotalMs) {
    gTourPos = (gTourPos + 1) % kTourCount;
    gMoodIndex = kTour[gTourPos];
    gMoodStartMs = now;
    Serial.printf("Mood: %s (%u fps)\n", kMoods[gMoodIndex].name,
                  static_cast<unsigned>(gFps));
  }

  // Phase: talking -> resting still -> blending back to the default mood.
  const uint32_t elapsed = now - gMoodStartMs;
  gTalking = elapsed < kTalkMs;
  const size_t targetIndex =
      elapsed < kTalkMs + kSettleMs ? gMoodIndex : kDefaultMood;

  const float dt = (now - gLastFrameMs) / 1000.0f;
  gLastFrameMs = now;

  // Exponential blend towards the target mood, frame rate independent.
  const float k = 1.0f - expf(-dt / kBlendSeconds);
  const FaceParams& target = kMoods[targetIndex].params;
  gCurrent.eyeOpen += (target.eyeOpen - gCurrent.eyeOpen) * k;
  gCurrent.pupilX += (target.pupilX - gCurrent.pupilX) * k;
  gCurrent.pupilY += (target.pupilY - gCurrent.pupilY) * k;
  gCurrent.browRaise += (target.browRaise - gCurrent.browRaise) * k;
  gCurrent.browTilt += (target.browTilt - gCurrent.browTilt) * k;
  gCurrent.mouthCurve += (target.mouthCurve - gCurrent.mouthCurve) * k;
  gCurrent.mouthOpen += (target.mouthOpen - gCurrent.mouthOpen) * k;

  if (gTalking) {
    updateSpeech(now, dt);
  } else {
    gTalkLevel = 0.0f;
  }

  float blinkOpen = 1.0f;
  if (gBlinkStartMs == 0) {
    if (static_cast<int32_t>(now - gNextBlinkMs) >= 0) {
      gBlinkStartMs = now;
    }
  } else {
    const float phase = (now - gBlinkStartMs) / static_cast<float>(kBlinkMs);
    if (phase >= 1.0f) {
      gBlinkStartMs = 0;
      gNextBlinkMs = now + 2200 + static_cast<uint32_t>(random(0, 2600));
    } else {
      blinkOpen = fabsf(1.0f - 2.0f * phase);
    }
  }

  // Slow gaze drift keeps the face alive without any extra state.
  const float gazeX = sinf(now / 2400.0f) * 2.5f;
  const float gazeY = cosf(now / 3100.0f) * 1.5f;

  // While talking the mouth stays an ellipse, so it never flickers between the
  // open oval and the closed bezier line at syllable rate.
  const float mouthOpen =
      gTalking ? 0.18f + gTalkLevel * 0.80f : gCurrent.mouthOpen;
  const int32_t bob =
      gTalking ? static_cast<int32_t>(sinf(now / kBobPeriodMs) * 1.5f) : 0;

  canvas.fillScreen(TFT_BLACK);
  drawFace(gCurrent, blinkOpen, gazeX, gazeY, bob, mouthOpen);
  drawCaption(kMoods[targetIndex].name);
  canvas.pushSprite(0, 0);

  ++gFrameCount;
  if (gFpsWindowStart == 0) {
    gFpsWindowStart = now;
  } else if (now - gFpsWindowStart >= 1000) {
    gFps = gFrameCount * 1000 / (now - gFpsWindowStart);
    gFrameCount = 0;
    gFpsWindowStart = now;
  }
}

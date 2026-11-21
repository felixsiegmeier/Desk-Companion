#include "ui.h"

#include <Adafruit_NeoPixel.h>
#include <math.h>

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
constexpr int32_t kMouthY = 172;
constexpr int32_t kMouthHalf = 38;

Lcd lcd;
lgfx::LGFX_Sprite canvas(&lcd);
Adafruit_NeoPixel strip(pins::kLedCount, pins::kLedStick,
                        NEO_GRB + NEO_KHZ800);

State gState = State::kIdle;
float gProgress = 1.0f;
float gLevel = 0.0f;
uint16_t gFace = 0;
uint16_t gPupil = 0;
uint32_t gBlinkStart = 0;
uint32_t gNextBlink = 0;
uint32_t gLastDraw = 0;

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
    gNextBlink = now + 2400 + static_cast<uint32_t>(random(0, 2600));
    return 1.0f;
  }
  return fabsf(1.0f - 2.0f * phase);
}

void drawEye(int32_t cx, float open, int32_t pupilX, int32_t pupilY) {
  const int32_t ry = static_cast<int32_t>(kEyeRy * open);
  if (ry < 3) {
    canvas.fillRect(cx - kEyeRx, kEyeY - 1, kEyeRx * 2, 3, gFace);
    return;
  }
  canvas.fillEllipse(cx, kEyeY, kEyeRx, ry, gFace);
  if (open >= 0.5f) {
    canvas.fillCircle(cx + pupilX, kEyeY + pupilY, kPupilR, gPupil);
  }
}

void drawMouth(float curve, float open) {
  if (open > 0.15f) {
    canvas.fillEllipse(kCenter, kMouthY + static_cast<int32_t>(curve * 8.0f), 20,
                       static_cast<int32_t>(5 + 15 * open), gFace);
    return;
  }
  const int32_t control = kMouthY + static_cast<int32_t>(curve * 52.0f);
  constexpr int32_t kSteps = 32;
  for (int32_t i = 0; i <= kSteps; ++i) {
    const float t = static_cast<float>(i) / kSteps;
    const float u = 1.0f - t;
    const float x = u * u * (kCenter - kMouthHalf) + 2 * u * t * kCenter +
                    t * t * (kCenter + kMouthHalf);
    const float y = u * u * kMouthY + 2 * u * t * control + t * t * kMouthY;
    canvas.fillCircle(static_cast<int32_t>(x), static_cast<int32_t>(y), 4, gFace);
  }
}

void drawLatchRing() {
  constexpr int32_t kOuter = 116;
  const uint16_t color = canvas.color565(0, 90, 70);
  canvas.drawArc(kCenter, kCenter, kOuter - 6, kOuter, 0, 360, color);
  if (gProgress > 0.0f) {
    canvas.drawArc(kCenter, kCenter, kOuter - 6, kOuter, 0,
                   gProgress * 360.0f, canvas.color565(0, 220, 140));
  }
}

void drawFace(uint32_t now) {
  canvas.fillScreen(TFT_BLACK);

  const float blink = blinkOpen(now);
  int32_t pupilX = 0;
  int32_t pupilY = 0;
  float eyeOpen = 1.0f;
  float curve = 0.25f;
  float mouthOpen = 0.0f;

  switch (gState) {
    case State::kIdle: {
      const float breathe = 0.5f + 0.5f * sinf(now / 1400.0f);
      gFace = canvas.color565(60 + 120 * breathe, 90 + 120 * breathe,
                              120 + 120 * breathe);
      break;
    }
    case State::kListening:
      eyeOpen = 1.08f;
      curve = 0.10f;
      mouthOpen = 0.10f;
      break;
    case State::kLatch:
      eyeOpen = 0.92f;
      curve = 0.05f;
      drawLatchRing();
      break;
    case State::kThinking:
      eyeOpen = 0.70f;
      pupilX = 8;
      pupilY = -6;
      curve = -0.10f;
      break;
    case State::kSpeaking:
      eyeOpen = 0.85f;
      curve = 0.45f;
      mouthOpen = 0.18f + gLevel * 0.75f;
      break;
    case State::kError:
      eyeOpen = 0.75f;
      curve = -0.70f;
      break;
  }

  if (gState != State::kIdle) {
    gFace = canvas.color565(190, 225, 255);
  }
  drawEye(kEyeLeft, eyeOpen * blink, pupilX, pupilY);
  drawEye(kEyeRight, eyeOpen * blink, pupilX, pupilY);
  drawMouth(curve, mouthOpen);
  canvas.pushSprite(0, 0);
}

void drawStick(uint32_t now) {
  strip.clear();
  switch (gState) {
    case State::kIdle:
      strip.setPixelColor(0, strip.Color(0, 0, 6));
      break;
    case State::kListening:
      for (uint16_t i = 0; i < pins::kLedCount; ++i) {
        strip.setPixelColor(i, strip.Color(0, 120, 0));
      }
      break;
    case State::kLatch: {
      const uint16_t on = static_cast<uint16_t>(gProgress * 6);
      for (uint16_t i = 0; i < on && i < pins::kLedCount; ++i) {
        strip.setPixelColor(i, strip.Color(0, 70, 10));
      }
      break;
    }
    case State::kThinking: {
      const uint16_t head = (now / 120) % pins::kLedCount;
      strip.setPixelColor(head, strip.Color(200, 110, 0));
      break;
    }
    case State::kSpeaking: {
      const uint16_t bars = 1 + static_cast<uint16_t>(gLevel * (pins::kLedCount - 1));
      for (uint16_t i = 0; i < bars; ++i) {
        strip.setPixelColor(i, strip.Color(0, 40, 160));
      }
      break;
    }
    case State::kError: {
      const uint32_t phase = now % 1000;
      const bool on = phase < 120 || (phase >= 240 && phase < 360);
      if (on) {
        for (uint16_t i = 0; i < pins::kLedCount; ++i) {
          strip.setPixelColor(i, strip.Color(160, 0, 0));
        }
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

  gFace = canvas.color565(190, 225, 255);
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

  gNextBlink = millis() + 2000;
  return true;
}

void setState(State state) {
  gState = state;
  if (state == State::kLatch) {
    gProgress = 1.0f;
  }
}

void setProgress(float progress) { gProgress = progress; }

void setLevel(float level) { gLevel = level; }

void tick(uint32_t now) {
  if (now - gLastDraw < 33) {
    return;
  }
  gLastDraw = now;
  drawFace(now);
  drawStick(now);
}

}  // namespace ui

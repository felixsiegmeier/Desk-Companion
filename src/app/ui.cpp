#include "ui.h"

#include <Adafruit_NeoPixel.h>
#include <math.h>
#include <strings.h>

#include "face.h"
#ifdef FACE_MATRIX
#include "face_matrix.h"
#endif
#include "lcd.h"
#include "pins.h"

namespace ui {
namespace {

constexpr int32_t kCenter = 120;

constexpr float kTwoPi = 6.28318530718f;

constexpr uint32_t kMoodHoldMs = 4000;

const char* const kEmotionNames[] = {"neutral", "freude", "neugierig",
                                     "ueberrascht", "nachdenklich", "traurig",
                                     "frech"};

Lcd lcd;
lgfx::LGFX_Sprite canvas(&lcd);
face::Life gLife;
face::View gView;
Adafruit_NeoPixel strip(pins::kLedCount, pins::kLedStick,
                        NEO_GRB + NEO_KHZ800);

State gState = State::kIdle;
Emotion gEmotion = Emotion::kNeutral;
uint32_t gEmotionSince = 0;
float gProgress = 1.0f;
float gLevel = 0.0f;
float gStripLevel = 0.0f;
float gMouth = 0.0f;
face::Params gFaceParams = face::kCalm;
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

uint32_t gLastDraw = 0;
uint32_t gLastFrame = 0;
bool gNight = false;

#ifndef FACE_MATRIX
// The extras around the face fade in with a mood and out when it ends.
face::Mood gDecorMood = face::Mood::kNeutral;
face::Mood gDecorPrev = face::Mood::kNeutral;
uint32_t gDecorSince = 0;
#endif

float clampUnit(float value) {
  return value < 0.0f ? 0.0f : (value > 1.0f ? 1.0f : value);
}

#ifndef FACE_MATRIX
/** True for the short burst of joy that now and then crosses a calm face. */
bool delight(State state, uint32_t now) {
  return state == State::kIdle && !gNight && now - gEmotionSince >= kMoodHoldMs &&
         now % 14000 > 13100;
}
#endif

/** Returns the face target for the current state and mood. */
const face::Params& targetFor(State state, uint32_t now) {
  const bool moody =
      state == State::kSpeaking ||
      (state == State::kIdle && now - gEmotionSince < kMoodHoldMs);
  if (moody) {
    return face::kMoods[static_cast<uint8_t>(gEmotion)];
  }
#ifndef FACE_MATRIX
  if (delight(state, now)) {
    return face::kMoods[1];
  }
#endif
  switch (state) {
    case State::kListening:
      return face::kAttentive;
    case State::kLatch:
      return face::kWaiting;
    case State::kThinking:
      return face::kPondering;
    case State::kSpeaking:
      return face::kTalking;
    case State::kPaused:
      return face::kAsleep;
    case State::kError:
      return face::kSorry;
    case State::kIdle:
    default:
      // Night: the same sleeping face as pause, only dimmer. The device still
      // works, it just stops being a lamp.
      return gNight ? face::kAsleep : face::kCalm;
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
  // gTimerEnd counts in milliseconds and gTimerTotal in seconds: without the
  // factor the sweep is a thousand times too wide, and the ring spins instead
  // of running down - a flicker, seen on a real ten-minute timer.
  const float fraction = gTimerTotal > 0
                             ? static_cast<float>(left) / (gTimerTotal * 1000.0f)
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

/**
 * Sets the white of the eye for this state, with a slow breath while idle.
 *
 * The iris stays green in every state; the white is what carries the state.
 * Listening is mint on purpose: at a glance the face must say "I hear you".
 */
void updateInk(uint32_t now) {
  face::View& v = gView;
  v.lum = 1.0f;
  switch (gState) {
    case State::kIdle: {
      const float breathe = 0.5f + 0.5f * sinf(now / 1400.0f);
      if (gNight) {
        v.r = 24 + 26 * breathe;
        v.g = 32 + 30 * breathe;
        v.b = 44 + 34 * breathe;
        v.lum = 0.22f;
      } else {
        v.r = 168 + 56 * breathe;
        v.g = 184 + 52 * breathe;
        v.b = 202 + 46 * breathe;
      }
      break;
    }
    case State::kListening:
      v.r = 96; v.g = 252; v.b = 204;
      break;
    case State::kThinking:
      v.r = 250; v.g = 232; v.b = 192;
      break;
    case State::kLatch:
      v.r = 196; v.g = 238; v.b = 222;
      break;
    case State::kPaused:
      v.r = 55; v.g = 65; v.b = 82;
      v.lum = 0.22f;
      break;
    case State::kError:
      v.r = 255; v.g = 196; v.b = 196;
      break;
    case State::kSpeaking:
    default:
      v.r = 228; v.g = 240; v.b = 255;
      break;
  }
}

/** Picks the mood the face shows for the state and the last emotion. */
face::Mood moodNow(uint32_t now) {
  if (gNight || gState == State::kPaused) {
    return face::Mood::kSleep;
  }
  switch (gState) {
    case State::kListening:
    case State::kLatch:
      return face::Mood::kListen;
    case State::kThinking:
      return face::Mood::kThink;
    case State::kError:
      return face::Mood::kSorry;
    default:
      break;
  }
  const bool moody = gState == State::kSpeaking ||
                     (gState == State::kIdle && now - gEmotionSince < kMoodHoldMs);
  if (!moody) {
    return face::Mood::kNeutral;
  }
  switch (gEmotion) {
    case Emotion::kFreude:
      return face::Mood::kHappy;
    case Emotion::kNeugierig:
      return face::Mood::kCurious;
    case Emotion::kUeberrascht:
      return face::Mood::kSurprised;
    case Emotion::kNachdenklich:
      return face::Mood::kThoughtful;
    case Emotion::kTraurig:
      return face::Mood::kSad;
    case Emotion::kFrech:
      return face::Mood::kCheeky;
    case Emotion::kNeutral:
    default:
      return face::Mood::kNeutral;
  }
}

void drawFace(uint32_t now) {
  const float dt = (now - gLastFrame) / 1000.0f;
  gLastFrame = now;

  const face::Params& target = targetFor(gState, now);
  face::blend(gFaceParams, target, dt);

  // The mouth follows playback only. In listening the microphone level still
  // moves the strip, but the robot must not look as if it were talking.
  const bool speaking = gState == State::kSpeaking;
  const float wanted = speaking && gLevel > 0.02f
                           ? 0.16f + gLevel * 0.80f
                           : target.mouthOpen;
  gMouth += (wanted - gMouth) * (1.0f - expf(-dt / 0.035f));

  // The eye only wanders while nothing is going on. Listening, thinking and
  // every mood keep the look they were given.
  const bool glances = gState == State::kIdle && !gNight &&
                       now - gEmotionSince >= kMoodHoldMs;
  gLife.gaze(now, dt, glances, gView.gazeX, gView.gazeY);
  gView.blink = gLife.blink(now);
  gView.bob = speaking ? static_cast<int32_t>(sinf(now / 160.0f) * 1.5f) : 0;
  gView.mouth = gMouth;

  face::Mood mood = moodNow(now);
#ifndef FACE_MATRIX
  if (mood == face::Mood::kNeutral && delight(gState, now)) {
    mood = face::Mood::kHappy;
  }
  if (mood != gDecorMood) {
    gDecorPrev = gDecorMood;
    gDecorMood = mood;
    gDecorSince = now;
  }
  const float age = (now - gDecorSince) / 1000.0f;
  const float t = now / 1000.0f;
#endif

  updateInk(now);

  // While listening the pupil opens with the voice: the eye "takes it in".
  face::Params shown = gFaceParams;
  if (gState == State::kListening) {
    shown.pupilScale += 0.14f * gStripLevel;
  }

#ifndef FACE_MATRIX
  // Every mood moves a little on its own, so the eye never holds still.
  gView.tongue = mood == face::Mood::kNeutral || mood == face::Mood::kHappy ||
                 mood == face::Mood::kCheeky;
  switch (mood) {
    case face::Mood::kHappy:
      if (!speaking) {
        gView.bob = static_cast<int32_t>(sinf(t * 6.0f) * 2.0f);
      }
      break;
    case face::Mood::kCurious:
      gView.gazeX += sinf(t * 1.1f) * 5.0f;
      break;
    case face::Mood::kSurprised:
      // The eye pops wide, then settles.
      shown.eyeGrow += 8.0f * expf(-age / 0.2f);
      break;
    case face::Mood::kThoughtful:
      // Reads the ceiling, drifting from side to side.
      gView.gazeX += sinf(t * 0.9f) * 12.0f - 8.0f;
      break;
    case face::Mood::kSad:
      if (!speaking) {
        gView.bob = 2 + static_cast<int32_t>(sinf(t * 1.3f));
      }
      break;
    case face::Mood::kThink:
      // The eye rolls around a small circle while it thinks.
      gView.gazeX += cosf(t * 5.6f) * 14.0f - 14.0f;
      gView.gazeY += sinf(t * 5.6f) * 9.0f + 8.0f;
      break;
    default:
      break;
  }
#endif

  canvas.fillScreen(TFT_BLACK);
#ifdef FACE_MATRIX
  matrix::Frame frame;
  frame.mood = mood;
  frame.talking = gState == State::kSpeaking;
  frame.mouth = gMouth;
  frame.blink = gView.blink < 0.5f;
  frame.gazeX = gView.gazeX;
  frame.gazeY = gView.gazeY;
  frame.level = gStripLevel;
  frame.lum = gView.lum;
  if (gState == State::kListening || gState == State::kLatch) {
    frame.r = 110;
    frame.g = 215;
    frame.b = 255;
  }
  matrix::draw(canvas, frame, now, dt);
#else
  face::Extras extras;
  extras.mood = mood;
  extras.fade = clampUnit(age / 0.25f);
  extras.level = gStripLevel;
  extras.lum = gView.lum;
  face::Extras leaving = extras;
  leaving.mood = gDecorPrev;
  leaving.fade = 1.0f - clampUnit(age / 0.2f);
  face::drawUnder(canvas, leaving, now);
  face::drawUnder(canvas, extras, now);
  face::draw(canvas, shown, gView);
  face::drawOver(canvas, leaving, now);
  face::drawOver(canvas, extras, now);
#endif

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
  gLife.begin(now);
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

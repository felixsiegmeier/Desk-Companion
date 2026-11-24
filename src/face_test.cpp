// Face demo for the round GC9A01 display: every mood and every state.
// Run with: pio run -e face_test -t upload
//
// The face itself lives in app/face.cpp, the same code the companion runs, so
// what you see here is what the child sees.
//
// Per entry (5 s):
//   0.0-2.6 s  the face talks: a random-walk mouth at syllable rate, with a
//              small bob so the head moves with it
//   2.6-4.0 s  the expression rests as a still face
//   4.0-5.0 s  blend back to calm before the next one starts
//
// The tour runs the seven moods, then listening, thinking, sorry and asleep.

#include <Arduino.h>
#include <math.h>

#include "app/face.h"
#include "lcd.h"

namespace {

constexpr uint32_t kTalkMs = 2600;
constexpr uint32_t kSettleMs = 1400;
constexpr uint32_t kReturnMs = 1000;
constexpr uint32_t kTotalMs = kTalkMs + kSettleMs + kReturnMs;

constexpr uint32_t kSyllableMinMs = 75;
constexpr uint32_t kSyllableJitterMs = 70;
constexpr uint32_t kSyllableGapPercent = 14;
constexpr float kMouthFollowSeconds = 0.040f;

struct Entry {
  const char* name;
  const face::Params* params;
  uint8_t r, g, b;  // the white of the eye, as the companion shows it
};

const Entry kTour[] = {
    {face::kMoodNames[1], &face::kMoods[1], 228, 240, 255},
    {face::kMoodNames[2], &face::kMoods[2], 228, 240, 255},
    {face::kMoodNames[3], &face::kMoods[3], 228, 240, 255},
    {face::kMoodNames[4], &face::kMoods[4], 228, 240, 255},
    {face::kMoodNames[5], &face::kMoods[5], 228, 240, 255},
    {face::kMoodNames[6], &face::kMoods[6], 228, 240, 255},
    {"listening", &face::kAttentive, 96, 252, 204},
    {"thinking", &face::kPondering, 250, 232, 192},
    {"sorry", &face::kSorry, 255, 196, 196},
    {"asleep", &face::kAsleep, 55, 65, 82},
};
constexpr size_t kTourCount = sizeof(kTour) / sizeof(kTour[0]);

Lcd lcd;
lgfx::LGFX_Sprite canvas(&lcd);
face::Life life;
face::Params current = face::kCalm;
face::View view;
float whiteR = 190, whiteG = 210, whiteB = 225;

size_t tourPos = 0;
uint32_t startMs = 0;
uint32_t lastFrameMs = 0;
float talkLevel = 0.0f;
float talkTarget = 0.0f;
uint32_t nextSyllableMs = 0;

/** Advances the talking mouth as a random walk at roughly syllable rate. */
void updateSpeech(uint32_t now, float dt) {
  if (static_cast<int32_t>(now - nextSyllableMs) >= 0) {
    nextSyllableMs = now + kSyllableMinMs +
                     static_cast<uint32_t>(random(0, kSyllableJitterMs));
    const bool gap = random(0, 100) < kSyllableGapPercent;
    talkTarget = gap ? 0.05f : 0.35f + static_cast<float>(random(0, 60)) / 100.0f;
  }
  talkLevel += (talkTarget - talkLevel) * (1.0f - expf(-dt / kMouthFollowSeconds));
}

void drawCaption(const char* name) {
  canvas.setTextColor(canvas.color565(70, 85, 100));
  canvas.setTextDatum(textdatum_t::middle_center);
  canvas.setFont(&fonts::Font0);
  canvas.drawString(name, 120, 222);
  canvas.setTextDatum(textdatum_t::top_left);
}

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println();
  Serial.println("Desk Companion - face test (cyclops)");

  lcd.init();
  lcd.setRotation(0);
  lcd.setBrightness(90);

  // Render off-screen in PSRAM and push the finished frame in one transfer.
  // Drawing straight to the panel tears: you see the frame being built up.
  canvas.setColorDepth(16);
  canvas.setPsram(true);
  canvas.createSprite(lcd_cfg::kWidth, lcd_cfg::kHeight);
  if (canvas.getBuffer() == nullptr) {
    Serial.println("framebuffer allocation failed");
  }

  const uint32_t now = millis();
  startMs = now;
  lastFrameMs = now;
  life.begin(now);
  Serial.printf("Face: %s\n", kTour[tourPos].name);
}

void loop() {
  const uint32_t now = millis();
  if (now - startMs >= kTotalMs) {
    tourPos = (tourPos + 1) % kTourCount;
    startMs = now;
    Serial.printf("Face: %s\n", kTour[tourPos].name);
  }

  const uint32_t elapsed = now - startMs;
  const bool talking = elapsed < kTalkMs;
  const bool resting = elapsed < kTalkMs + kSettleMs;
  const Entry& entry = kTour[tourPos];

  const float dt = (now - lastFrameMs) / 1000.0f;
  lastFrameMs = now;
  face::blend(current, resting ? *entry.params : face::kCalm, dt);

  if (talking) {
    updateSpeech(now, dt);
  } else {
    talkLevel = 0.0f;
  }

  // Colour follows the entry while it is on, and eases back to the idle white.
  const uint8_t tr = resting ? entry.r : 190;
  const uint8_t tg = resting ? entry.g : 210;
  const uint8_t tb = resting ? entry.b : 225;
  const float k = 1.0f - expf(-dt / 0.12f);
  whiteR += (tr - whiteR) * k;
  whiteG += (tg - whiteG) * k;
  whiteB += (tb - whiteB) * k;
  view.r = static_cast<uint8_t>(whiteR);
  view.g = static_cast<uint8_t>(whiteG);
  view.b = static_cast<uint8_t>(whiteB);
  view.lum = entry.params == &face::kAsleep && resting ? 0.25f : 1.0f;
  view.blink = life.blink(now);
  life.gaze(now, dt, !resting, view.gazeX, view.gazeY);
  view.bob = talking ? static_cast<int32_t>(sinf(now / 160.0f) * 1.5f) : 0;
  view.mouth = talking ? 0.18f + talkLevel * 0.80f : current.mouthOpen;

  canvas.fillScreen(TFT_BLACK);
  face::draw(canvas, current, view);
  drawCaption(resting ? entry.name : "calm");
  canvas.pushSprite(0, 0);
}

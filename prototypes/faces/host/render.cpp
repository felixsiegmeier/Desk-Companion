// Renders the real src/app/face.cpp on the host.
//
//   render stills <dir>        one PPM per expression
//   render anim <kind> <file>  raw RGB frames, 20 fps; kind: idle, talk, tour
//
// The colours per state mirror ui.cpp's updateInk(); keep them in sync.

#include <math.h>
#include <stdio.h>
#include <string.h>

#include <string>
#include <vector>

#include <Arduino.h>

#include "face.h"

namespace {

constexpr float kFps = 20.0f;

struct Look {
  const char* name;
  const face::Params* params;
  uint8_t r, g, b;
  float lum;
  face::Mood mood;
  float mouth;  // -1 takes the expression's own opening
};

const uint8_t kIdle[3] = {196, 210, 225};
const uint8_t kSpeak[3] = {228, 240, 255};

const std::vector<Look>& looks() {
  static const std::vector<Look> all = {
      {"calm", &face::kCalm, kIdle[0], kIdle[1], kIdle[2], 1.0f, face::Mood::kNeutral, -1.0f},
      {"freude", &face::kMoods[1], kSpeak[0], kSpeak[1], kSpeak[2], 1.0f, face::Mood::kHappy, -1.0f},
      {"neugierig", &face::kMoods[2], kSpeak[0], kSpeak[1], kSpeak[2], 1.0f, face::Mood::kCurious, -1.0f},
      {"ueberrascht", &face::kMoods[3], kSpeak[0], kSpeak[1], kSpeak[2], 1.0f, face::Mood::kSurprised, -1.0f},
      {"nachdenklich", &face::kMoods[4], kSpeak[0], kSpeak[1], kSpeak[2], 1.0f, face::Mood::kThoughtful, -1.0f},
      {"traurig", &face::kMoods[5], kSpeak[0], kSpeak[1], kSpeak[2], 1.0f, face::Mood::kSad, -1.0f},
      {"frech", &face::kMoods[6], kSpeak[0], kSpeak[1], kSpeak[2], 1.0f, face::Mood::kCheeky, -1.0f},
      {"listening", &face::kAttentive, 96, 252, 204, 1.0f, face::Mood::kListen, -1.0f},
      {"latch", &face::kWaiting, 196, 238, 222, 1.0f, face::Mood::kListen, -1.0f},
      {"thinking", &face::kPondering, 250, 232, 192, 1.0f, face::Mood::kThink, -1.0f},
      {"speaking", &face::kTalking, kSpeak[0], kSpeak[1], kSpeak[2], 1.0f, face::Mood::kNeutral, -1.0f},
      {"sorry", &face::kSorry, 255, 196, 196, 1.0f, face::Mood::kSorry, -1.0f},
      {"paused", &face::kAsleep, 55, 65, 82, 0.22f, face::Mood::kSleep, -1.0f},
      {"freude_sprechen", &face::kTalking, kSpeak[0], kSpeak[1], kSpeak[2], 1.0f, face::Mood::kHappy, 0.85f},
      {"night", &face::kAsleep, 37, 47, 61, 0.22f, face::Mood::kSleep, -1.0f},
  };
  return all;
}

void writeFrame(FILE* f, const lgfx::LGFX_Sprite& s) {
  for (int i = 0; i < 240 * 240; ++i) {
    const uint16_t p = s.px[i];
    const uint8_t r = (p >> 11) & 31, g = (p >> 5) & 63, b = p & 31;
    const uint8_t rgb[3] = {static_cast<uint8_t>(r << 3 | r >> 2),
                            static_cast<uint8_t>(g << 2 | g >> 4),
                            static_cast<uint8_t>(b << 3 | b >> 2)};
    fwrite(rgb, 1, 3, f);
  }
}

face::View viewFor(const Look& l, float mouth) {
  face::View v;
  v.r = l.r;
  v.g = l.g;
  v.b = l.b;
  v.lum = l.lum;
  v.mouth = mouth;
  v.tongue = l.mood == face::Mood::kNeutral || l.mood == face::Mood::kHappy ||
             l.mood == face::Mood::kCheeky;
  return v;
}

// Mirrors ui.cpp's per-mood motion; keep them in sync.
void moodMotion(face::Mood mood, uint32_t now, bool talking, face::Params& p,
                face::View& v, float age) {
  const float t = now / 1000.0f;
  switch (mood) {
    case face::Mood::kHappy:
      if (!talking) v.bob = static_cast<int32_t>(sinf(t * 6.0f) * 2.0f);
      break;
    case face::Mood::kCurious: v.gazeX += sinf(t * 1.1f) * 5.0f; break;
    case face::Mood::kSurprised: p.eyeGrow += 8.0f * expf(-age / 0.2f); break;
    case face::Mood::kThoughtful: v.gazeX += sinf(t * 0.9f) * 12.0f - 8.0f; break;
    case face::Mood::kSad:
      if (!talking) v.bob = 2 + static_cast<int32_t>(sinf(t * 1.3f));
      break;
    case face::Mood::kThink:
      v.gazeX += cosf(t * 5.6f) * 14.0f - 14.0f;
      v.gazeY += sinf(t * 5.6f) * 9.0f + 8.0f;
      break;
    default: break;
  }
}

void drawLook(lgfx::LGFX_Sprite& canvas, const Look& l, face::Params p,
              face::View v, uint32_t now, float age, float level) {
  moodMotion(l.mood, now, l.mouth >= 0.0f, p, v, age);
  face::Extras e;
  e.mood = l.mood;
  e.level = level;
  e.lum = l.lum;
  canvas.fillScreen(TFT_BLACK);
  face::drawUnder(canvas, e, now);
  face::draw(canvas, p, v);
  face::drawOver(canvas, e, now);
}

int stills(const std::string& dir) {
  static lgfx::LGFX_Sprite canvas;
  for (const Look& l : looks()) {
    face::View v = viewFor(l, l.mouth >= 0.0f ? l.mouth : l.params->mouthOpen);
    // 1500 ms: a tear mid-way, Zs both up, a thought of two dots.
    drawLook(canvas, l, *l.params, v, 1500, 1.0f, 0.55f);
    const std::string path = dir + "/" + l.name + ".ppm";
    FILE* f = fopen(path.c_str(), "wb");
    if (!f) return 1;
    fprintf(f, "P6\n240 240\n255\n");
    writeFrame(f, canvas);
    fclose(f);
  }
  return 0;
}

int anim(const std::string& kind, const std::string& path) {
  static lgfx::LGFX_Sprite canvas;
  FILE* f = fopen(path.c_str(), "wb");
  if (!f) return 1;
  srand(7);
  face::Life life;
  life.begin(0);
  face::Params cur = face::kCalm;
  face::View view;
  float wr = kIdle[0], wg = kIdle[1], wb = kIdle[2];
  const float dt = 1.0f / kFps;
  float talk = 0, talkTarget = 0;
  uint32_t nextSyllable = 0;

  // Tour: each look for 2 s; the 7 moods, then the states.
  std::vector<const Look*> tour;
  for (const Look& l : looks()) {
    if (strcmp(l.name, "calm") && strcmp(l.name, "speaking") &&
        strcmp(l.name, "night") && strcmp(l.name, "freude_sprechen"))
      tour.push_back(&l);
  }
  const float seconds = kind == "idle" ? 9.0f : kind == "talk" ? 4.0f : tour.size() * 2.0f;
  const int frames = static_cast<int>(seconds * kFps);

  for (int i = 0; i < frames; ++i) {
    const uint32_t now = static_cast<uint32_t>(i * 1000 / kFps);
    const Look* look = &looks()[0];
    bool glances = false, talking = false;
    if (kind == "idle") {
      glances = true;
    } else if (kind == "talk") {
      look = &looks()[10];
      talking = true;
    } else {
      const size_t at = static_cast<size_t>(i / (2.0f * kFps));
      look = tour[at < tour.size() ? at : tour.size() - 1];
    }
    face::blend(cur, *look->params, dt);
    const float k = 1.0f - expf(-dt / 0.12f);
    wr += (look->r - wr) * k;
    wg += (look->g - wg) * k;
    wb += (look->b - wb) * k;
    view.r = static_cast<uint8_t>(wr);
    view.g = static_cast<uint8_t>(wg);
    view.b = static_cast<uint8_t>(wb);
    view.lum += (look->lum - view.lum) * k;
    view.blink = life.blink(now);
    life.gaze(now, dt, glances, view.gazeX, view.gazeY);
    view.bob = talking ? static_cast<int32_t>(sinf(now / 160.0f) * 1.5f) : 0;
    if (talking) {
      if (now >= nextSyllable) {
        nextSyllable = now + 75 + static_cast<uint32_t>(random(0, 70));
        talkTarget = random(0, 100) < 14 ? 0.05f : 0.35f + random(0, 60) / 100.0f;
      }
      talk += (talkTarget - talk) * (1.0f - expf(-dt / 0.04f));
      view.mouth = 0.16f + talk * 0.80f;
    } else {
      view.mouth = cur.mouthOpen;
    }
    drawLook(canvas, *look, cur, view, now, static_cast<float>(i % 40) / kFps,
             0.5f + 0.5f * sinf(now / 1000.0f * 6.0f));
    writeFrame(f, canvas);
  }
  fclose(f);
  return 0;
}

}  // namespace

int main(int argc, char** argv) {
  if (argc >= 3 && !strcmp(argv[1], "stills")) return stills(argv[2]);
  if (argc >= 4 && !strcmp(argv[1], "anim")) return anim(argv[2], argv[3]);
  fprintf(stderr, "usage: render stills <dir> | render anim idle|talk|tour <file>\n");
  return 2;
}

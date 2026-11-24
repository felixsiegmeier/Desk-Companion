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
};

const uint8_t kIdle[3] = {196, 210, 225};
const uint8_t kSpeak[3] = {228, 240, 255};

const std::vector<Look>& looks() {
  static const std::vector<Look> all = {
      {"calm", &face::kCalm, kIdle[0], kIdle[1], kIdle[2], 1.0f},
      {"freude", &face::kMoods[1], kSpeak[0], kSpeak[1], kSpeak[2], 1.0f},
      {"neugierig", &face::kMoods[2], kSpeak[0], kSpeak[1], kSpeak[2], 1.0f},
      {"ueberrascht", &face::kMoods[3], kSpeak[0], kSpeak[1], kSpeak[2], 1.0f},
      {"nachdenklich", &face::kMoods[4], kSpeak[0], kSpeak[1], kSpeak[2], 1.0f},
      {"traurig", &face::kMoods[5], kSpeak[0], kSpeak[1], kSpeak[2], 1.0f},
      {"frech", &face::kMoods[6], kSpeak[0], kSpeak[1], kSpeak[2], 1.0f},
      {"listening", &face::kAttentive, 96, 252, 204, 1.0f},
      {"latch", &face::kWaiting, 196, 238, 222, 1.0f},
      {"thinking", &face::kPondering, 250, 232, 192, 1.0f},
      {"speaking", &face::kTalking, kSpeak[0], kSpeak[1], kSpeak[2], 1.0f},
      {"sorry", &face::kSorry, 255, 196, 196, 1.0f},
      {"paused", &face::kAsleep, 55, 65, 82, 0.22f},
      {"night", &face::kAsleep, 37, 47, 61, 0.22f},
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
  return v;
}

int stills(const std::string& dir) {
  static lgfx::LGFX_Sprite canvas;
  for (const Look& l : looks()) {
    canvas.fillScreen(TFT_BLACK);
    face::draw(canvas, *l.params, viewFor(l, l.params->mouthOpen));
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
        strcmp(l.name, "night"))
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
    canvas.fillScreen(TFT_BLACK);
    face::draw(canvas, cur, view);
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

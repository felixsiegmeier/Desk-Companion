// Renders the real src/app/face_matrix.cpp on the host.
//
//   render_matrix stills <dir>   one PPM per look, settled
//   render_matrix tour <file>    raw RGB frames, 20 fps, every look for 3 s
//
// The looks mirror ui.cpp's matrixMood(); keep them in sync.

#include <math.h>
#include <stdio.h>
#include <string.h>

#include <string>
#include <vector>

#include "face_matrix.h"

namespace {

constexpr float kFps = 20.0f;

struct Look {
  const char* name;
  matrix::Mood mood;
  bool talking;
  float level;      // mic level, listening only
  uint32_t at;      // time of the still, picks the animation phase
  uint8_t r, g, b;
  float lum;
};

const std::vector<Look>& looks() {
  static const std::vector<Look> all = {
      {"neutral", matrix::Mood::kNeutral, false, 0, 1000, 70, 170, 255, 1},
      {"freude", matrix::Mood::kHappy, false, 0, 1100, 70, 170, 255, 1},
      {"neugierig", matrix::Mood::kCurious, false, 0, 1000, 70, 170, 255, 1},
      {"ueberrascht", matrix::Mood::kSurprised, false, 0, 1000, 70, 170, 255, 1},
      {"nachdenklich", matrix::Mood::kThoughtful, false, 0, 1000, 70, 170, 255, 1},
      {"traurig", matrix::Mood::kSad, false, 0, 1500, 70, 170, 255, 1},
      {"frech", matrix::Mood::kCheeky, false, 0, 1000, 70, 170, 255, 1},
      {"zuhoeren", matrix::Mood::kListen, false, 0.5f, 1000, 110, 215, 255, 1},
      {"denken", matrix::Mood::kThink, false, 0, 1000, 70, 170, 255, 1},
      {"schlafen", matrix::Mood::kSleep, false, 0, 3000, 70, 170, 255, 0.22f},
      {"sorry", matrix::Mood::kSorry, false, 0, 1500, 70, 170, 255, 1},
      {"sprechen", matrix::Mood::kNeutral, true, 0, 1000, 70, 170, 255, 1},
      {"freude_sprechen", matrix::Mood::kHappy, true, 0, 1000, 70, 170, 255, 1},
      {"neutral_blinzeln", matrix::Mood::kNeutral, false, 0, 1000, 70, 170, 255, 1},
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

matrix::Frame frameFor(const Look& l, uint32_t now) {
  matrix::Frame f;
  f.mood = l.mood;
  f.talking = l.talking;
  // A fixed, plausible mouth for stills; the tour wiggles it.
  f.mouth = l.talking ? 0.6f : 0.0f;
  f.blink = strcmp(l.name, "neutral_blinzeln") == 0;
  f.level = l.level;
  f.r = l.r;
  f.g = l.g;
  f.b = l.b;
  f.lum = l.lum;
  (void)now;
  return f;
}

int stills(const std::string& dir) {
  static lgfx::LGFX_Sprite canvas;
  for (const Look& l : looks()) {
    // Settle: run the last second at 20 fps so the dot fades have arrived.
    const float dt = 1.0f / kFps;
    for (int i = 20; i >= 0; --i) {
      canvas.fillScreen(TFT_BLACK);
      matrix::draw(canvas, frameFor(l, l.at), l.at - static_cast<uint32_t>(i * 50), dt);
    }
    const std::string path = dir + "/" + l.name + ".ppm";
    FILE* f = fopen(path.c_str(), "wb");
    if (!f) return 1;
    fprintf(f, "P6\n240 240\n255\n");
    writeFrame(f, canvas);
    fclose(f);
  }
  return 0;
}

int tour(const std::string& path) {
  static lgfx::LGFX_Sprite canvas;
  FILE* f = fopen(path.c_str(), "wb");
  if (!f) return 1;
  const float dt = 1.0f / kFps;
  const int perLook = static_cast<int>(3.0f * kFps);
  uint32_t now = 0;
  for (const Look& l : looks()) {
    if (!strcmp(l.name, "neutral_blinzeln")) continue;
    for (int i = 0; i < perLook; ++i, now += 50) {
      matrix::Frame fr = frameFor(l, now);
      const float t = now / 1000.0f;
      fr.gazeX = 8.0f * sinf(t * 1.3f);
      fr.gazeY = 4.0f * sinf(t * 0.7f);
      fr.blink = (now % 2600) < 120;
      if (l.talking) {
        fr.mouth = 0.5f + 0.5f * sinf(t * 14.0f);
      }
      if (l.mood == matrix::Mood::kListen) {
        fr.level = 0.5f + 0.5f * sinf(t * 6.0f);
      }
      canvas.fillScreen(TFT_BLACK);
      matrix::draw(canvas, fr, now, dt);
      writeFrame(f, canvas);
    }
  }
  fclose(f);
  return 0;
}

}  // namespace

int main(int argc, char** argv) {
  if (argc >= 3 && !strcmp(argv[1], "stills")) return stills(argv[2]);
  if (argc >= 3 && !strcmp(argv[1], "tour")) return tour(argv[2]);
  fprintf(stderr, "usage: render_matrix stills <dir> | tour <file>\n");
  return 2;
}

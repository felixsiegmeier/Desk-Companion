#include "face_matrix.h"

#include <math.h>
#include <stddef.h>

namespace matrix {
namespace {

constexpr int kSpan = 12;           // grid runs -12..12
constexpr int kSide = 2 * kSpan + 1;
constexpr int kStep = 10;           // px between dot centres
constexpr int kCentre = 120;
constexpr int kRadiusLimit = 112;   // dots outside the round display are skipped
constexpr int kOnRadius = 4;
constexpr int kOffRadius = 2;
constexpr float kFadeSeconds = 0.12f;

/** What colour a lit dot gets. Base is the face colour from the caller. */
enum Tint : uint8_t { kOff, kBase, kLight, kGlint, kPink, kWarm, kTear, kTintCount };

struct Rgb {
  uint8_t r, g, b;
};

constexpr Rgb kTintRgb[kTintCount] = {
    {0, 0, 0},        // off
    {0, 0, 0},        // base: taken from the frame
    {236, 246, 255},  // light: eye shine, listening meter
    {160, 210, 255},  // glint: the small second shine
    {255, 125, 175},  // pink: cheeks, tongue
    {255, 205, 95},   // warm: sparkles, question and exclamation marks
    {140, 228, 255},  // tear: tears, sweat
};

using Lit = uint8_t[kSide][kSide];

void put(Lit& lit, int gx, int gy, Tint tint = kBase) {
  if (gx < -kSpan || gx > kSpan || gy < -kSpan || gy > kSpan) {
    return;
  }
  lit[gx + kSpan][gy + kSpan] = tint;
}

/** Draws a picture from rows of text, '#' is a dot, top-left at (x0, y0). */
template <size_t N>
void art(Lit& lit, int x0, int y0, const char* const (&rows)[N], Tint tint) {
  for (size_t r = 0; r < N; ++r) {
    for (size_t c = 0; rows[r][c] != '\0'; ++c) {
      if (rows[r][c] == '#') {
        put(lit, x0 + static_cast<int>(c), y0 + static_cast<int>(r), tint);
      }
    }
  }
}

/** A block from column c0 to c1 and row top to bottom, corners cut if wanted. */
void block(Lit& lit, int c0, int c1, int top, int bottom, bool round = true,
           Tint tint = kBase) {
  for (int gy = top; gy <= bottom; ++gy) {
    for (int gx = c0; gx <= c1; ++gx) {
      const bool corner = (gx == c0 || gx == c1) && (gy == top || gy == bottom);
      if (!(round && corner)) {
        put(lit, gx, gy, tint);
      }
    }
  }
}

void row(Lit& lit, int c0, int c1, int gy, Tint tint = kBase) {
  for (int gx = c0; gx <= c1; ++gx) {
    put(lit, gx, gy, tint);
  }
}

// Where the eyes look. `sx` moves the whole eye by a column, `hx`/`hy` move the
// shine inside it, which is what makes a flat block of dots look at something.
struct Gaze {
  int sx = 0;
  int hx = 0;
  int hy = 0;
};

int clampInt(int v, int lo, int hi) { return v < lo ? lo : (v > hi ? hi : v); }

/** An open eye: rounded block with a shine, `shine` dots tall. */
void openEye(Lit& lit, int c0, int top, int bottom, const Gaze& g, bool blink,
             int shine = 1) {
  if (blink) {
    row(lit, c0, c0 + 3, (top + bottom) / 2);
    return;
  }
  block(lit, c0, c0 + 3, top, bottom);
  const int hx = c0 + 1 + g.hx;
  const int hy = clampInt(top + 1 + g.hy, top, bottom);
  put(lit, hx, hy, kLight);
  if (shine > 1) {
    put(lit, hx, clampInt(hy + 1, top, bottom), kLight);
  } else if (bottom - top >= 4) {
    // A small glint opposite the shine makes the eye wet instead of flat.
    put(lit, c0 + 2 - g.hx, bottom - 1, kGlint);
  }
}

/** A happy eye: a thick arch, like "^". */
void archEye(Lit& lit, int c0) {
  put(lit, c0 + 1, -4);
  put(lit, c0 + 2, -4);
  put(lit, c0, -3);
  put(lit, c0 + 3, -3);
  put(lit, c0, -2);
  put(lit, c0 + 3, -2);
}

/** A winking eye: a thin arch. */
void winkEye(Lit& lit, int c0) {
  put(lit, c0, -2);
  put(lit, c0 + 1, -3);
  put(lit, c0 + 2, -3);
  put(lit, c0 + 3, -2);
}

/** A sleeping eye: a thin bowl, like "u". */
void bowlEye(Lit& lit, int c0) {
  put(lit, c0, -3);
  put(lit, c0 + 1, -2);
  put(lit, c0 + 2, -2);
  put(lit, c0 + 3, -3);
}

/** Brow slanting up towards the nose: worried or sad. `side` is -1 or +1. */
void worriedBrow(Lit& lit, int side) {
  put(lit, side * 5, -6);
  put(lit, side * 4, -7);
  put(lit, side * 3, -7);
  put(lit, side * 2, -8);
}

/** Brow lifted into an arch: curious, surprised, thinking. */
void raisedBrow(Lit& lit, int side, int dy = 0) {
  put(lit, side * 2, -8 + dy);
  put(lit, side * 3, -9 + dy);
  put(lit, side * 4, -9 + dy);
  put(lit, side * 5, -8 + dy);
}

void cheeks(Lit& lit) {
  block(lit, -8, -7, 0, 1, false, kPink);
  block(lit, 7, 8, 0, 1, false, kPink);
}

void twinkle(Lit& lit, int cx, int cy, float phase) {
  const float p = phase - floorf(phase);
  if (p < 0.3f) {
    return;
  }
  put(lit, cx, cy, kWarm);
  if (p >= 0.55f) {
    put(lit, cx - 1, cy, kWarm);
    put(lit, cx + 1, cy, kWarm);
    put(lit, cx, cy - 1, kWarm);
    put(lit, cx, cy + 1, kWarm);
  }
}

void smallSmile(Lit& lit) {
  put(lit, -2, 3);
  put(lit, -1, 4);
  put(lit, 0, 4);
  put(lit, 1, 4);
  put(lit, 2, 3);
}

void wideSmile(Lit& lit) {
  for (int gx = -4; gx <= 4; ++gx) {
    put(lit, gx, gx == -4 || gx == 4 ? 2 : (gx == -3 || gx == 3 ? 3 : 4));
  }
}

/** Open, laughing mouth: a half disc with a pink tongue. */
void laugh(Lit& lit) {
  row(lit, -4, 4, 2);
  row(lit, -3, 3, 3);
  row(lit, -2, 2, 4);
  row(lit, -1, 1, 4, kPink);
}

void smallFrown(Lit& lit) {
  put(lit, -2, 5);
  put(lit, -1, 4);
  put(lit, 0, 4);
  put(lit, 1, 4);
  put(lit, 2, 5);
}

void wavyMouth(Lit& lit) {
  for (int gx = -3; gx <= 3; ++gx) {
    put(lit, gx, (gx & 1) ? 3 : 4);
  }
}

void ringMouth(Lit& lit) {
  row(lit, -1, 1, 3);
  put(lit, -2, 4);
  put(lit, 2, 4);
  put(lit, -2, 5);
  put(lit, 2, 5);
  row(lit, -1, 1, 6);
}

/** A small pursed mouth, for "hmm". */
void pursedMouth(Lit& lit) {
  put(lit, 0, 3);
  put(lit, -1, 4);
  put(lit, 1, 4);
  put(lit, 0, 5);
}

/**
 * The mouth while talking: it follows the playback level in four steps.
 * `drop` moves it down a row, `tongue` colours the floor of a big mouth.
 */
void talkMouth(Lit& lit, float m, int drop, bool tongue) {
  if (m < 0.2f) {
    row(lit, -1, 1, 3 + drop);
  } else if (m < 0.5f) {
    block(lit, -1, 1, 3 + drop, 4 + drop, false);
  } else if (m < 0.78f) {
    block(lit, -2, 2, 3 + drop, 5 + drop);
  } else {
    block(lit, -3, 3, 3 + drop, 6 + drop);
    if (tongue) {
      row(lit, -1, 1, 6 + drop, kPink);
      put(lit, 0, 5 + drop, kPink);
    }
  }
}

/** The face for a mood: eyes, brows, mouth and the little extras around it. */
void pose(Lit& lit, const Frame& f, uint32_t now) {
  const float t = now / 1000.0f;
  Gaze g;
  g.sx = clampInt(static_cast<int>(lroundf(f.gazeX / 5.0f)), -1, 1);
  g.hx = f.gazeX > 4.0f ? 1 : 0;
  g.hy = f.gazeY > 3.0f ? 1 : (f.gazeY < -3.0f ? -1 : 0);
  const bool blink = f.blink;
  const bool talk = f.talking;

  switch (f.mood) {
    case Mood::kNeutral: {
      const bool delight = !talk && now % 14000 > 13100;
      if (delight) {
        archEye(lit, -5);
        archEye(lit, 2);
        wideSmile(lit);
        cheeks(lit);
        break;
      }
      openEye(lit, -5 + g.sx, -5, -1, g, blink);
      openEye(lit, 2 + g.sx, -5, -1, g, blink);
      if (talk) {
        talkMouth(lit, f.mouth, 0, true);
      } else {
        smallSmile(lit);
      }
      break;
    }

    case Mood::kHappy:
      archEye(lit, -5 + g.sx);
      archEye(lit, 2 + g.sx);
      cheeks(lit);
      twinkle(lit, -8, -6, t * 0.9f);
      twinkle(lit, 8, -6, t * 0.9f + 0.5f);
      if (talk) {
        talkMouth(lit, f.mouth, 0, true);
      } else {
        laugh(lit);
      }
      break;

    case Mood::kCurious: {
      openEye(lit, -5 + g.sx, -6, -1, g, blink);
      openEye(lit, 2 + g.sx, -5, -1, g, blink);
      raisedBrow(lit, 1);
      static const char* const kQuestion[] = {"###", "..#", ".##", "...", ".#."};
      art(lit, 7, -6, kQuestion, kWarm);
      if (talk) {
        talkMouth(lit, f.mouth, 0, false);
      } else {
        put(lit, -2, 4);
        put(lit, -1, 4);
        put(lit, 0, 4);
        put(lit, 1, 3);
        put(lit, 2, 3);
      }
      break;
    }

    case Mood::kSurprised: {
      Gaze center;
      openEye(lit, -5, -7, -1, center, blink);
      openEye(lit, 2, -7, -1, center, blink);
      raisedBrow(lit, -1, -1);
      raisedBrow(lit, 1, -1);
      static const char* const kBang[] = {"#", "#", "#", ".", "#"};
      art(lit, 8, -6, kBang, kWarm);
      if (talk) {
        talkMouth(lit, f.mouth, 0, false);
      } else {
        ringMouth(lit);
      }
      break;
    }

    case Mood::kThoughtful: {
      // Looks up and drifts from side to side, as if reading the ceiling.
      Gaze up;
      up.sx = sinf(t * 0.9f) > 0.35f ? 1 : (sinf(t * 0.9f) < -0.35f ? -1 : 0);
      up.hx = up.sx >= 0 ? 1 : 0;
      up.hy = -1;
      openEye(lit, -5 + up.sx, -4, -1, up, blink);
      openEye(lit, 2 + up.sx, -5, -1, up, blink);
      raisedBrow(lit, 1);
      if (talk) {
        talkMouth(lit, f.mouth, 0, false);
      } else {
        pursedMouth(lit);
      }
      break;
    }

    case Mood::kSad: {
      openEye(lit, -5, -4, -1, Gaze{0, 0, 1}, blink, 2);
      openEye(lit, 2, -4, -1, Gaze{0, 0, 1}, blink, 2);
      worriedBrow(lit, -1);
      worriedBrow(lit, 1);
      // A tear runs down the left cheek, then a short pause.
      const float cycle = fmodf(t, 3.2f);
      if (cycle < 2.4f) {
        const int y = 1 + static_cast<int>(cycle / 2.4f * 7.0f);
        put(lit, -5, y, kTear);
        put(lit, -5, y - 1, kTear);
      }
      if (talk) {
        talkMouth(lit, f.mouth < 0.5f ? f.mouth : 0.5f, 1, false);
      } else {
        smallFrown(lit);
      }
      break;
    }

    case Mood::kCheeky: {
      openEye(lit, -5 + g.sx, -5, -1, g, blink);
      winkEye(lit, 2 + g.sx);
      raisedBrow(lit, -1);
      cheeks(lit);
      if (talk) {
        talkMouth(lit, f.mouth, 0, true);
      } else {
        wideSmile(lit);
        // The tongue wags from side to side.
        const int w = static_cast<int>(t * 3.0f) & 1;
        block(lit, w, w + 1, 5, 6, false, kPink);
      }
      break;
    }

    case Mood::kListen: {
      Gaze center;
      openEye(lit, -5, -6, -1, center, blink, 2);
      openEye(lit, 2, -6, -1, center, blink, 2);
      row(lit, -1, 1, 4);
      // Two bars at the sides, like ears, grow with the voice.
      const int n = clampInt(static_cast<int>(lroundf(f.level * 4.0f)), 0, 4);
      for (int side = -1; side <= 1; side += 2) {
        for (int gy = -n; gy <= n; ++gy) {
          put(lit, side * 9, gy, kLight);
          if (n >= 2 && gy >= -(n - 1) && gy <= n - 1) {
            put(lit, side * 10, gy, kLight);
          }
        }
        put(lit, side * 9, 0, kLight);
      }
      break;
    }

    case Mood::kThink: {
      // The eyes roam around while three dots above them count up.
      static const int8_t kOrbitX[4] = {0, 1, 0, -1};
      static const int8_t kOrbitY[4] = {-1, 0, 1, 0};
      const int step = static_cast<int>(now / 280) & 3;
      Gaze roam;
      roam.sx = kOrbitX[step];
      roam.hx = kOrbitX[step] >= 0 ? 1 : 0;
      roam.hy = kOrbitY[step];
      openEye(lit, -5 + roam.sx, -5, -1, roam, blink);
      openEye(lit, 2 + roam.sx, -5, -1, roam, blink);
      row(lit, -1, 1, 4);
      const int n = static_cast<int>(now / 350) % 4;
      for (int i = 0; i < n; ++i) {
        put(lit, -3 + 3 * i, -9, kLight);
      }
      break;
    }

    case Mood::kSleep: {
      bowlEye(lit, -5);
      bowlEye(lit, 2);
      if (sinf(t * 1.1f) > 0.0f) {
        row(lit, -1, 1, 4);
      } else {
        pursedMouth(lit);
      }
      // Two Zs float up one after the other.
      static const char* const kZ[] = {"###", ".#.", "###"};
      const float cycle = fmodf(t, 3.6f) / 3.6f;
      if (cycle > 0.25f) {
        art(lit, 7, -6, kZ, kWarm);
      }
      if (cycle > 0.6f) {
        art(lit, 4, -10, kZ, kWarm);
      }
      break;
    }

    case Mood::kSorry: {
      openEye(lit, -5, -4, -1, Gaze{0, 0, 1}, blink);
      openEye(lit, 2, -4, -1, Gaze{0, 0, 1}, blink);
      worriedBrow(lit, -1);
      worriedBrow(lit, 1);
      // A sweat drop, sliding a row down and back.
      const int slide = fmodf(t, 2.4f) > 1.2f ? 1 : 0;
      static const char* const kDrop[] = {".#.", "###", "###", ".#."};
      art(lit, 7, -5 + slide, kDrop, kTear);
      wavyMouth(lit);
      break;
    }
  }
}

/** Current brightness and tint per dot, faded towards the target each frame. */
float gLevel[kSide][kSide] = {};
uint8_t gTint[kSide][kSide] = {};

}  // namespace

void draw(Canvas& canvas, const Frame& frame, uint32_t now, float dt) {
  Lit target = {};
  pose(target, frame, now);

  const float k = 1.0f - expf(-dt / kFadeSeconds);
  const float breathe = 0.5f + 0.5f * sinf(now / 900.0f);
  for (int iy = 0; iy < kSide; ++iy) {
    for (int ix = 0; ix < kSide; ++ix) {
      const int gx = ix - kSpan;
      const int gy = iy - kSpan;
      const int x = kCentre + gx * kStep;
      const int y = kCentre + gy * kStep;
      const float dx = static_cast<float>(x - kCentre);
      const float dy = static_cast<float>(y - kCentre);
      if (sqrtf(dx * dx + dy * dy) > kRadiusLimit) {
        continue;
      }

      const uint8_t want = target[ix][iy];
      if (want != kOff) {
        // A dot that changes tint while lit snaps; one that lights up is born
        // in its tint. Fading dots keep the tint they had.
        gTint[ix][iy] = want;
      }
      const float goal = want != kOff ? 1.0f : 0.0f;
      gLevel[ix][iy] += (goal - gLevel[ix][iy]) * k;
      const float shimmer =
          0.9f + 0.1f * sinf(now / 380.0f + gx * 0.7f + gy * 0.9f);
      const float level = gLevel[ix][iy] * shimmer * frame.lum *
                          (0.92f + 0.08f * breathe);

      // The unlit grid always glows in the face colour; a tint only shows as
      // far as the dot is lit.
      const uint8_t tint = gTint[ix][iy];
      const bool tinted = tint != kOff && tint != kBase;
      const float mix = tinted ? fminf(gLevel[ix][iy], 1.0f) : 0.0f;
      const float rr = frame.r + (kTintRgb[tint].r - frame.r) * mix;
      const float gg = frame.g + (kTintRgb[tint].g - frame.g) * mix;
      const float bb = frame.b + (kTintRgb[tint].b - frame.b) * mix;
      const float off = 0.07f * frame.lum;
      const float bright = off + (1.0f - off) * level;
      const uint8_t r = static_cast<uint8_t>(rr * bright);
      const uint8_t g = static_cast<uint8_t>(gg * bright);
      const uint8_t b = static_cast<uint8_t>(bb * bright);
      const int radius = gLevel[ix][iy] > 0.5f ? kOnRadius : kOffRadius;
      canvas.fillCircle(x, y, radius, canvas.color565(r, g, b));
    }
  }
}

}  // namespace matrix

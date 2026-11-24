// Host stand-in for LovyanGFX: just the primitives face.cpp calls, drawn into
// an RGB565 buffer without anti-aliasing, like the display.
#pragma once

#include <stdint.h>

#define TFT_BLACK 0x0000

namespace lcd_cfg {
constexpr int32_t kWidth = 240;
constexpr int32_t kHeight = 240;
}  // namespace lcd_cfg

namespace lgfx {

struct LGFX_Sprite {
  static constexpr int32_t W = 240, H = 240;
  uint16_t px[W * H];

  uint16_t color565(uint8_t r, uint8_t g, uint8_t b) const {
    return static_cast<uint16_t>(((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3));
  }

  void set(int32_t x, int32_t y, uint16_t c) {
    if (x >= 0 && y >= 0 && x < W && y < H) px[y * W + x] = c;
  }

  void fillScreen(uint16_t c) {
    for (auto& p : px) p = c;
  }

  void fillEllipse(int32_t cx, int32_t cy, int32_t rx, int32_t ry, uint16_t c) {
    if (rx < 0 || ry < 0) return;
    const double a = rx + 0.5, b = ry + 0.5;
    for (int32_t y = -ry; y <= ry; ++y) {
      for (int32_t x = -rx; x <= rx; ++x) {
        if ((x * x) / (a * a) + (y * y) / (b * b) <= 1.0) set(cx + x, cy + y, c);
      }
    }
  }

  void fillCircle(int32_t x, int32_t y, int32_t r, uint16_t c) {
    fillEllipse(x, y, r, r, c);
  }

  void fillTriangle(int32_t x0, int32_t y0, int32_t x1, int32_t y1, int32_t x2,
                    int32_t y2, uint16_t c) {
    auto edge = [](int32_t ax, int32_t ay, int32_t bx, int32_t by, int32_t px_,
                   int32_t py_) {
      return (bx - ax) * (py_ - ay) - (by - ay) * (px_ - ax);
    };
    const int32_t minx = std_min(x0, x1, x2), maxx = std_max(x0, x1, x2);
    const int32_t miny = std_min(y0, y1, y2), maxy = std_max(y0, y1, y2);
    for (int32_t y = miny; y <= maxy; ++y) {
      for (int32_t x = minx; x <= maxx; ++x) {
        const int32_t w0 = edge(x1, y1, x2, y2, x, y);
        const int32_t w1 = edge(x2, y2, x0, y0, x, y);
        const int32_t w2 = edge(x0, y0, x1, y1, x, y);
        if ((w0 >= 0 && w1 >= 0 && w2 >= 0) || (w0 <= 0 && w1 <= 0 && w2 <= 0)) {
          set(x, y, c);
        }
      }
    }
  }

 private:
  static int32_t std_min(int32_t a, int32_t b, int32_t c) {
    return a < b ? (a < c ? a : c) : (b < c ? b : c);
  }
  static int32_t std_max(int32_t a, int32_t b, int32_t c) {
    return a > b ? (a > c ? a : c) : (b > c ? b : c);
  }
};

}  // namespace lgfx

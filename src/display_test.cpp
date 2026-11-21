// Temporary GC9A01 test sketch for the round 240x240 display.
// Run with: pio run -e display_test -t upload
//
// Wiring:
//   VCC 3V3   GND GND
//   SCL GPIO12   SDA GPIO11
//   CS  GPIO10   DC  GPIO9   RST GPIO14   BLK GPIO13
//
// Sequence: six full-screen colours with per-frame timing, a static test card,
// then a sweeping arc at whatever frame rate the panel allows. The backlight is
// ramped once at the start so you see whether BLK works and how bright it gets.
//
// ponytail: BLK gets a 12 kHz PWM straight from the pin. If the module has no
// series resistor for its backlight LEDs, add one on the BLK line.

#include <Arduino.h>

#include "lcd.h"

namespace {

constexpr int32_t kWidth = lcd_cfg::kWidth;
constexpr int32_t kHeight = lcd_cfg::kHeight;
constexpr int32_t kCenterX = kWidth / 2;
constexpr int32_t kCenterY = kHeight / 2;

constexpr uint8_t kBacklightSettle = 80;  // percent after the ramp

}  // namespace

Lcd lcd;

void showColor(uint32_t color, const char* name) {
  const uint32_t start = micros();
  lcd.fillScreen(color);
  const uint32_t elapsed = micros() - start;
  Serial.printf("  %-6s %6lu us\n", name, static_cast<unsigned long>(elapsed));
  delay(700);
}

void drawTestCard() {
  lcd.fillScreen(TFT_BLACK);

  // Concentric rings: shows whether the round viewport is centred.
  static const uint16_t kRadii[] = {20, 40, 60, 80, 100, 112};
  for (uint16_t r : kRadii) {
    lcd.drawCircle(kCenterX, kCenterY, r, TFT_DARKGREY);
  }

  // Cardinal ticks at 12/3/6/9 o'clock. They must sit on the visible edge;
  // uneven gaps mean the panel image is shifted.
  constexpr int32_t kTickInner = 112;
  constexpr int32_t kTickOuter = 118;
  lcd.drawFastVLine(kCenterX, kCenterY - kTickOuter, kTickOuter - kTickInner,
                    TFT_WHITE);
  lcd.drawFastVLine(kCenterX, kCenterY + kTickInner, kTickOuter - kTickInner,
                    TFT_WHITE);
  lcd.drawFastHLine(kCenterX - kTickOuter, kCenterY, kTickOuter - kTickInner,
                    TFT_WHITE);
  lcd.drawFastHLine(kCenterX + kTickInner, kCenterY, kTickOuter - kTickInner,
                    TFT_WHITE);

  lcd.fillCircle(kCenterX, kCenterY, 4, TFT_WHITE);

  // Text stays well inside the circle; y = centre +/- 50 is still on screen.
  lcd.setTextColor(TFT_WHITE, TFT_BLACK);
  lcd.setTextDatum(textdatum_t::middle_center);
  lcd.setFont(&fonts::Font4);
  lcd.drawString("GC9A01", kCenterX, kCenterY - 52);

  lcd.setFont(&fonts::Font2);
  lcd.drawString("240x240", kCenterX, kCenterY + 46);
  lcd.drawString("desk companion", kCenterX, kCenterY + 70);
  lcd.setTextDatum(textdatum_t::top_left);

  Serial.println("  test card drawn");
}

void drawSweep(uint32_t angle, uint32_t fps) {
  lcd.fillScreen(TFT_BLACK);

  lcd.drawCircle(kCenterX, kCenterY, 118, lcd.color565(30, 30, 40));

  // 40 degree head plus a fading tail.
  constexpr int32_t kTail = 5;
  for (int32_t i = 0; i < kTail; ++i) {
    const uint8_t level = static_cast<uint8_t>(220 - i * 40);
    const uint32_t a0 = angle - i * 6;
    lcd.fillArc(kCenterX, kCenterY, 30, 110,
                static_cast<float>(a0), static_cast<float>(a0 + 7),
                lcd.color565(0, level / 2, level));
  }
  lcd.fillCircle(kCenterX, kCenterY, 12, lcd.color565(0, 60, 120));

  lcd.setTextColor(TFT_WHITE);
  lcd.setTextDatum(textdatum_t::middle_center);
  lcd.setFont(&fonts::Font4);
  lcd.drawNumber(fps, kCenterX, kCenterY);
  lcd.setTextDatum(textdatum_t::top_left);
}

void setup() {
  Serial.begin(115200);
  delay(300);

  Serial.println();
  Serial.println("Desk Companion - GC9A01 test");
  Serial.printf("SPI: SCLK %u, MOSI %u, CS %u, DC %u, RST %u, BLK %u\n",
                lcd_cfg::kPinSclk, lcd_cfg::kPinMosi, lcd_cfg::kPinCs,
                lcd_cfg::kPinDc, lcd_cfg::kPinRst, lcd_cfg::kPinBlk);

  lcd.init();
  lcd.setRotation(0);
  Serial.printf("  panel %dx%d\n", static_cast<int>(lcd.width()),
                static_cast<int>(lcd.height()));

  // Backlight ramp: black screen, brightness 0 -> 100 -> settle.
  lcd.fillScreen(TFT_BLACK);
  for (int duty = 0; duty <= 100; duty += 5) {
    lcd.setBrightness(duty);
    delay(30);
  }
  for (int duty = 100; duty >= kBacklightSettle; duty -= 5) {
    lcd.setBrightness(duty);
    delay(30);
  }
  Serial.printf("  backlight ramped, settled at %u%%\n", kBacklightSettle);

  Serial.println("  full-screen fills:");
  showColor(TFT_RED, "red");
  showColor(TFT_GREEN, "green");
  showColor(TFT_BLUE, "blue");
  showColor(TFT_WHITE, "white");
  showColor(TFT_BLACK, "black");
  showColor(lcd.color565(128, 128, 128), "grey");

  Serial.println("  drawing test card");
  drawTestCard();
  delay(2500);

  Serial.println("  sweeping arc, fps printed on the panel");
}

void loop() {
  static uint32_t angle = 0;
  static uint32_t frames = 0;
  static uint32_t windowStart = 0;
  static uint32_t fps = 0;

  drawSweep(angle, fps);
  angle = (angle + 6) % 360;
  ++frames;

  const uint32_t now = millis();
  if (windowStart == 0) {
    windowStart = now;
  } else if (now - windowStart >= 1000) {
    fps = frames * 1000 / (now - windowStart);
    frames = 0;
    windowStart = now;
  }
}

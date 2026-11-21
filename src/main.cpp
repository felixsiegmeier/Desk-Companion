// Temporary WS2812 test sketch for the 8-pixel status stick.
// Data: GPIO21 through 330R, 5V from 5Vin, 1000uF across 5V/GND.
// The 3.3V data level is out of spec for a 5V WS2812B; if it flickers,
// add a 74AHCT125 level shifter instead of changing the firmware.
//
// The sketch cycles through colour and behaviour tests, one every 4 s.
// It uses millis() only, so the pattern can move into the feedback module.

#include <Adafruit_NeoPixel.h>
#include <Arduino.h>

namespace {

constexpr uint8_t kLedPin = 21;
constexpr uint16_t kLedCount = 8;
constexpr uint8_t kBrightness = 48;  // 0-255; keeps the stick well under 200 mA
constexpr uint32_t kDemoMs = 4000;

Adafruit_NeoPixel strip(kLedCount, kLedPin, NEO_GRB + NEO_KHZ800);

enum class Demo : uint8_t {
  kPixelWalk,
  kColorFill,
  kRainbow,
  kChase,
  kBreathe,
  kPulse,
  kThink,
  kSpeak,
  kError,
  kCount,
};

Demo gDemo = Demo::kPixelWalk;
uint32_t gDemoStart = 0;

const char* demoName(Demo demo) {
  switch (demo) {
    case Demo::kPixelWalk:
      return "pixel walk";
    case Demo::kColorFill:
      return "red / green / blue / white";
    case Demo::kRainbow:
      return "rainbow";
    case Demo::kChase:
      return "chase";
    case Demo::kBreathe:
      return "idle breathe (dim blue)";
    case Demo::kPulse:
      return "listening pulse (green)";
    case Demo::kThink:
      return "thinking chase (amber)";
    case Demo::kSpeak:
      return "speaking bars (blue/violet)";
    case Demo::kError:
      return "error blink (red)";
    default:
      return "?";
  }
}

// Returns a triangle wave between lo and hi over period milliseconds.
uint8_t triangle(uint32_t t, uint32_t period, uint8_t lo, uint8_t hi) {
  const uint32_t half = period / 2;
  const uint32_t phase = t % period;
  const uint32_t x = phase < half ? phase : period - phase;
  return static_cast<uint8_t>(lo + (hi - lo) * x / half);
}

void fill(uint32_t color) {
  for (uint16_t i = 0; i < kLedCount; ++i) {
    strip.setPixelColor(i, color);
  }
}

void renderPixelWalk(uint32_t t) {
  strip.clear();
  strip.setPixelColor((t / 250) % kLedCount, strip.Color(255, 255, 255));
}

void renderColorFill(uint32_t t) {
  static const uint32_t kColors[] = {
      strip.Color(255, 0, 0),
      strip.Color(0, 255, 0),
      strip.Color(0, 0, 255),
      strip.Color(255, 255, 255),
  };
  const uint8_t phase = (t / 800) % 5;
  if (phase == 4) {
    strip.clear();
  } else {
    fill(kColors[phase]);
  }
}

void renderRainbow(uint32_t t) {
  for (uint16_t i = 0; i < kLedCount; ++i) {
    const uint16_t hue =
        static_cast<uint16_t>(t / 8 + i * 65536UL / kLedCount);
    strip.setPixelColor(i, strip.ColorHSV(hue, 255, 255));
  }
}

void renderChase(uint32_t t) {
  strip.clear();
  const uint16_t head = (t / 120) % (kLedCount * 2);
  const uint16_t pos =
      head < kLedCount ? head : static_cast<uint16_t>(kLedCount * 2 - 1 - head);
  strip.setPixelColor(pos, strip.Color(255, 255, 255));
  strip.setPixelColor((pos + kLedCount - 1) % kLedCount, strip.Color(0, 0, 40));
}

void renderBreathe(uint32_t t) {
  strip.clear();
  strip.setPixelColor(0, strip.Color(0, 0, triangle(t, 4000, 4, 80)));
}

void renderPulse(uint32_t t) {
  fill(strip.Color(0, triangle(t, 1500, 10, 90), 0));
}

void renderThink(uint32_t t) {
  strip.clear();
  const uint16_t head = (t / 120) % kLedCount;
  strip.setPixelColor(head, strip.Color(255, 140, 0));
  strip.setPixelColor((head + kLedCount - 1) % kLedCount,
                      strip.Color(60, 30, 0));
}

void renderSpeak(uint32_t t) {
  strip.clear();
  const uint8_t bars = 1 + triangle(t, 900, 0, 7);
  for (uint8_t i = 0; i < bars; ++i) {
    const uint16_t hue = static_cast<uint16_t>(43000 + i * 1500);
    strip.setPixelColor(i, strip.ColorHSV(hue, 255, 255));
  }
}

void renderError(uint32_t t) {
  const uint32_t phase = t % 1000;
  const bool on = phase < 120 || (phase >= 240 && phase < 360);
  if (on) {
    fill(strip.Color(255, 0, 0));
  } else {
    strip.clear();
  }
}

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(300);

  Serial.println();
  Serial.println("Desk Companion - WS2812 test");
  Serial.printf("Chip: %s, flash: %u MB, PSRAM: %u MB\n",
                ESP.getChipModel(),
                static_cast<unsigned>(ESP.getFlashChipSize() / (1024U * 1024U)),
                static_cast<unsigned>(ESP.getPsramSize() / (1024U * 1024U)));
  Serial.printf("%u pixels on GPIO%u, brightness %u/255\n", kLedCount, kLedPin,
                kBrightness);

  strip.begin();
  strip.setBrightness(kBrightness);
  strip.clear();
  strip.show();

  gDemoStart = millis();
  Serial.printf("Demo: %s\n", demoName(gDemo));
}

void loop() {
  const uint32_t now = millis();
  uint32_t t = now - gDemoStart;

  if (t >= kDemoMs) {
    gDemo = static_cast<Demo>(
        (static_cast<uint8_t>(gDemo) + 1) % static_cast<uint8_t>(Demo::kCount));
    gDemoStart = now;
    t = 0;
    Serial.printf("Demo: %s\n", demoName(gDemo));
  }

  switch (gDemo) {
    case Demo::kPixelWalk:
      renderPixelWalk(t);
      break;
    case Demo::kColorFill:
      renderColorFill(t);
      break;
    case Demo::kRainbow:
      renderRainbow(t);
      break;
    case Demo::kChase:
      renderChase(t);
      break;
    case Demo::kBreathe:
      renderBreathe(t);
      break;
    case Demo::kPulse:
      renderPulse(t);
      break;
    case Demo::kThink:
      renderThink(t);
      break;
    case Demo::kSpeak:
      renderSpeak(t);
      break;
    case Demo::kError:
      renderError(t);
      break;
    default:
      strip.clear();
      break;
  }

  strip.show();
}

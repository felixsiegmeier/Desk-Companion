#include <Arduino.h>

namespace {

constexpr uint8_t kStatusLedPin = 48;  // onboard WS2812
constexpr uint8_t kStatusLevel = 5;    // per channel, 0-255
constexpr uint32_t kBlinkMs = 500;

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(500);

  Serial.println();
  Serial.println("Desk Companion - bring-up");
  Serial.printf("Chip: %s, cores: %d, flash: %u MB, PSRAM: %u MB\n",
                ESP.getChipModel(), ESP.getChipCores(),
                static_cast<unsigned>(ESP.getFlashChipSize() / (1024U * 1024U)),
                static_cast<unsigned>(ESP.getPsramSize() / (1024U * 1024U)));
  Serial.println("Expect: PSRAM 8 MB, onboard LED blinking dim white");
}

void loop() {
  neopixelWrite(kStatusLedPin, kStatusLevel, kStatusLevel, kStatusLevel);
  delay(kBlinkMs);
  neopixelWrite(kStatusLedPin, 0, 0, 0);
  delay(kBlinkMs);
}

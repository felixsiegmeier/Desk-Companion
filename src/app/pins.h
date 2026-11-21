// Single source of truth for the pin map. Keep in sync with README.md.
#pragma once

#include <Arduino.h>

namespace pins {

// Display (SPI2)
constexpr uint8_t kLcdSclk = 12;
constexpr uint8_t kLcdMosi = 11;
constexpr uint8_t kLcdCs = 10;
constexpr uint8_t kLcdDc = 9;
constexpr uint8_t kLcdRst = 14;
constexpr uint8_t kLcdBlk = 13;

// Microphone (I2S0, RX)
constexpr uint8_t kMicSck = 5;
constexpr uint8_t kMicWs = 6;
constexpr uint8_t kMicSd = 7;

// Amplifier (I2S1, TX)
constexpr uint8_t kAmpBclk = 15;
constexpr uint8_t kAmpLrc = 16;
constexpr uint8_t kAmpDin = 17;
constexpr uint8_t kAmpSd = 18;

// Input and status
constexpr uint8_t kButton = 4;
constexpr uint8_t kLedStick = 21;
constexpr uint8_t kLedCount = 8;

}  // namespace pins

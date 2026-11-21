// Shared GC9A01 panel configuration for the bring-up sketches.
// Pins and timings live here so every test sketch drives the same hardware.
//
// Wiring: VCC 3V3, GND GND, SCL GPIO12, SDA GPIO11, CS GPIO10, DC GPIO9,
//         RST GPIO14, BLK GPIO13.

#pragma once

#include <LovyanGFX.hpp>

namespace lcd_cfg {

constexpr uint8_t kPinSclk = 12;
constexpr uint8_t kPinMosi = 11;
constexpr uint8_t kPinCs = 10;
constexpr uint8_t kPinDc = 9;
constexpr uint8_t kPinRst = 14;
constexpr uint8_t kPinBlk = 13;

constexpr int32_t kWidth = 240;
constexpr int32_t kHeight = 240;

}  // namespace lcd_cfg

/** LovyanGFX device with the GC9A01 bus, panel and backlight configured inline. */
class Lcd : public lgfx::LGFX_Device {
 public:
  Lcd() {
    {
      auto cfg = bus_.config();
      cfg.spi_host = SPI2_HOST;
      cfg.spi_mode = 0;
      cfg.freq_write = 40000000;
      cfg.freq_read = 16000000;
      cfg.spi_3wire = false;
      cfg.use_lock = true;
      cfg.dma_channel = SPI_DMA_CH_AUTO;
      cfg.pin_sclk = lcd_cfg::kPinSclk;
      cfg.pin_mosi = lcd_cfg::kPinMosi;
      cfg.pin_miso = -1;
      cfg.pin_dc = lcd_cfg::kPinDc;
      bus_.config(cfg);
      panel_.setBus(&bus_);
    }
    {
      auto cfg = panel_.config();
      cfg.pin_cs = lcd_cfg::kPinCs;
      cfg.pin_rst = lcd_cfg::kPinRst;
      cfg.pin_busy = -1;
      cfg.memory_width = lcd_cfg::kWidth;
      cfg.memory_height = lcd_cfg::kHeight;
      cfg.panel_width = lcd_cfg::kWidth;
      cfg.panel_height = lcd_cfg::kHeight;
      cfg.offset_x = 0;
      cfg.offset_y = 0;
      cfg.offset_rotation = 0;
      cfg.readable = false;
      cfg.invert = true;  // GC9A01 modules are usually inverted
      cfg.rgb_order = false;
      cfg.dlen_16bit = false;
      cfg.bus_shared = false;
      panel_.config(cfg);
    }
    {
      auto cfg = light_.config();
      cfg.pin_bl = lcd_cfg::kPinBlk;
      cfg.invert = false;
      cfg.freq = 12000;
      cfg.pwm_channel = 7;
      light_.config(cfg);
      panel_.setLight(&light_);
    }
    setPanel(&panel_);
  }

 private:
  lgfx::Bus_SPI bus_;
  lgfx::Panel_GC9A01 panel_;
  lgfx::Light_PWM light_;
};

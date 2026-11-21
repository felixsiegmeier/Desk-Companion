# Desk Companion

Firmware for a small AI desk companion for kids. The ESP32-S3 is a satellite:
audio capture, playback, display and wake word run on-device. Speech-to-text,
LLM and tool calls live in a service on the home server.

Status: **bring-up** - board only, no peripherals wired yet.

## Hardware

| Part | Role |
| --- | --- |
| ESP32-S3 DevKitC-1 clone, N16R8 (16 MB flash, 8 MB octal PSRAM) | MCU |
| GC9A01 1.28" round IPS, 240x240, SPI | face |
| INMP441 I2S MEMS | microphone |
| MAX98357A I2S class-D amplifier | speaker |
| WS2812B 8-pixel stick | status / eyes |

## Pin map

| Function | GPIO |
| --- | --- |
| Display SCLK / MOSI / CS / DC / RST | 12 / 11 / 10 / 9 / 14 |
| Display backlight (PWM) | 13 |
| INMP441 SCK / WS / SD | 5 / 6 / 7 |
| MAX98357A BCLK / LRC / DIN / SD | 15 / 16 / 17 / 18 |
| WS2812 data | 21 |
| Onboard WS2812 | 48 |

Reserved: 0, 3, 19, 20, 35-37 (octal PSRAM), 39-46.

## Build and flash

1. VS Code with the PlatformIO IDE extension.
2. Open this folder, wait for the first dependency install.
3. Connect the **UART** USB-C port (CH343 USB-serial), then:

```sh
pio run -t upload
pio device monitor
```

Expected serial output: chip model, 16 MB flash, 8 MB PSRAM, onboard LED
blinking dim white.

## Bring-up checklist

- [ ] Board: serial output and onboard LED
- [ ] Display: colour bars, backlight current measured
- [ ] INMP441: I2S levels, L/R tied to GND
- [ ] MAX98357A: test tone at low volume
- [ ] WS2812 stick: rainbow test
- [ ] ESP to server link

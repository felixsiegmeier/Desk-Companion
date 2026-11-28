# Desk Companion

Firmware for a small AI desk companion for kids. The ESP32-S3 is a satellite:
audio capture, playback, display and wake word run on-device. Speech-to-text,
LLM and tool calls live in a service on the home server.

Status: **first conversations work.** Button, microphone, amplifier, display,
LED stick and button are wired and the device runs a full turn against the Pi
service: record, ask, speak, stay listening for a follow-up.

## Hardware

| Part | Role |
| --- | --- |
| ESP32-S3 DevKitC-1 clone, N16R8 (16 MB flash, 8 MB octal PSRAM) | MCU |
| GC9A01 1.28" round IPS, 240x240, SPI | face |
| INMP441 I2S MEMS | microphone |
| MAX98357A I2S class-D amplifier | speaker |
| WS2812B 8-pixel stick | status / eyes |

Power: the 5V pin on this clone is dead (0 V on both USB-C ports). The stick and
the MAX98357A run from an external 5 V supply (here: a USB power bank via a cut
USB-A cable) with a common ground. Never feed that 5 V into the ESP's 5V pin
while USB is connected.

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
pio run -t upload          # LED test, src/main.cpp
pio run -e amp_test -t upload      # MAX98357A test, src/amp_test.cpp
pio run -e button_test -t upload   # button + stick + amp, src/button_test.cpp
pio run -e display_test -t upload  # GC9A01 test, src/display_test.cpp
pio run -e face_test -t upload     # emotion face demo, src/face_test.cpp
pio run -e mic_test -t upload      # INMP441 levels, src/mic_test.cpp
pio run -e loopback_test -t upload # mic to amp via button, src/loopback_test.cpp
pio run -e tts_test -t upload      # SAM speech, src/tts_test.cpp
pio run -e companion -t upload     # the product firmware, src/app/
pio device monitor
```

The product firmware needs `include/secrets.h` with the WiFi credentials and
the server address. That file is gitignored; see `include/secrets.h` for the
fields.

The service needs `service/.env` (gitignored, template: `service/.env.example`)
and one profile per child under `service/prompts/`. The repository ships no
child profiles, no names and no places: copy the templates in
`service/prompts/examples/` and fill in your own. Everything that names a
person or a place — the profiles, the family facts, the robot names, the
speech-to-text vocabulary and the home town — lives in those local files.

Only one sketch runs at a time. Without `-e` the default environment builds
`src/main.cpp`; each test environment builds its own `src/<name>.cpp` instead.

Expected serial output: chip model, 16 MB flash, 8 MB PSRAM, onboard LED
blinking dim white.

## Bring-up checklist

- [x] Board: serial output and onboard LED
- [x] MAX98357A: test tone at low volume
- [x] WS2812 stick: rainbow test
- [x] Display: colour bars, backlight current measured
- [x] INMP441: I2S levels, L/R tied to GND
- [x] Button on GPIO4
- [x] Loopback: mic to amp, button triggered
- [x] ESP to server link (raw POST, streamed reply)
- [x] Pi service (in `service/`, deployed with `service/deploy.sh`)
- [ ] LED behaviour, face expressions in the firmware
- [ ] 5 V supply for amplifier and stick

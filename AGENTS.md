# AGENTS — desk-companion

ESP32-S3 firmware for a kids' desk companion. Arduino framework via PlatformIO.
The device is a satellite; STT, LLM and tool calls run on a home server.

## Build

- `pio run` — compile
- `pio run -t upload` — flash over the UART USB-C port
- `pio device monitor` — serial, 115200

## Hardware

- ESP32-S3 DevKitC-1 clone, N16R8: 16 MB flash, 8 MB octal PSRAM.
- Pin map in README; keep it in sync with `src/pins.h`.
- Reserved: 0, 3, 19, 20, 35-37, 39-46.
- 3V3: display, INMP441. 5Vin: MAX98357A, WS2812 via external supply (this clone's 5V pin is dead).

## Conventions

- C++17, English comments and docs.
- No secrets, keys, tokens or server URLs in the repo.
- No blocking work in `loop()` once audio starts; use tasks and queues.
- Trigger is abstracted: button now, wake word later; keep a `TurnTrigger` seam.
- Prefer small modules (`display`, `button`, `audio_in`, `audio_out`, `feedback`, `net`) over one sketch.
- Hardware-in-the-loop: every change must build; peripherals are verified on the bench.

## Vault context

The Obsidian vault is the project's planning layer:
`~/Documents/Obsidian Vault`

- `Projects/Desk Companion/_START.md` — project hub: goal, architecture, decisions, open points
- `Projects/Desk Companion/Desk Companion — Pin-Plan.md` — wiring, power, bring-up order
- `Projects/Desk Companion/Desk Companion — Audio und Feedback.md` — button semantics, VAD, tones, LED states
- `Projects/Desk Companion/Desk Companion — Server und Raspberry Pi.md` — server prerequisites
- `00_Meta/Companion/Core.md` — durable user and project memory
- `AGENTS.md` — vault-wide conventions (only relevant when editing the vault)
- `00_Meta/copilot/copilot-conversations/agent__Okay..._let's_start_a_new_Project_for_an_IA-empowered_desk@20261120_161928.md` — planning chat from 2026-11-20

Read `_START.md` and the pin plan before changing hardware assumptions. When a hardware decision changes, update the pin plan and `_START.md` in the same task. Otherwise the vault is read-only. The chat transcript is a snapshot and may lag; `CURRENT_PLAN.md` and the vault notes are authoritative.

## Safety

- Never exceed 20 mA per GPIO.
- Do not power 5 V parts from 3V3.
- Check that PSRAM is detected after any board configuration change.

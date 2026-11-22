# Desk Companion service

The Pi half of the project: speech to text, the language model, the voice, the
prompt layers and the night jobs. The firmware in `../src/` is a satellite and
calls one endpoint.

```
app.py            FastAPI: /turn_raw, /turn, /tts, /stt, /llm, /voices,
                  /health, /forget
stt.py            Groq whisper-large-v3-turbo, loads .env
llm.py            OpenAI-compatible chat, reasoning disabled
prompting.py      composes the system prompt, cached by mtime
conv.py           conversation state, written to state/session-<device>.json
turns.py          turn log; probes go to a separate file
consolidate.py    nightly memory rewrite, systemd timer 03:30
style.py          weekly tone notes, systemd timer Sunday 04:10
probe_persona.py  fixed question set to check the persona wording
analyse.py        review a stretch of conversations: failures, timings, tool
                  calls, answers that claim something no tool confirmed
prompts/          persona, child profiles, family, locked rules
systemd/          unit and timer files
```

## Installed on the Pi

```
~/desk-companion-service/
  .env                 secrets and voice settings, never committed
  logs/                turns-<date>.jsonl, probes-<date>.jsonl
  state/               session-<device>.json, survives a restart
  memory/              learned facts, rewritten nightly
  style/               learned tone, rewritten weekly
```

Those five are runtime state and stay on the Pi. `deploy.sh` excludes them, so a
deploy can never wipe a conversation or a remembered fact.

## Deploy

```
./deploy.sh                      # default user@192.0.2.10
./deploy.sh felix@other-host
```

Copies the code and restarts `desk-companion.service`. Prompt edits alone need no
restart: `prompting.py` caches by modification time, the next answer picks them
up.

## Run by hand

```
~/piper-venv/bin/uvicorn app:app --host 0.0.0.0 --port 8080
~/piper-venv/bin/python consolidate.py --date 2026-11-22 --dry-run
~/piper-venv/bin/python style.py --days 7 --dry-run
```

## Endpoints the device uses

| Endpoint | Body | Answer |
| --- | --- | --- |
| `POST /turn_raw?device=nora` | WAV, 16 kHz mono | WAV, 22.05 kHz mono, streamed |
| `POST /forget?device=nora` | – | ends the conversation, deletes its state |

The reply carries `X-Emotion: freude` (one of `neutral`, `freude`, `neugierig`,
`ueberrascht`, `nachdenklich`, `traurig`, `frech`). It is a response header
because it is known before the first audio byte: the device moves its face while
the first sentence is still being synthesised.

`?probe=1` keeps a test turn out of the real log. It does stay in the
conversation, which is what makes memory testable — call `/forget` afterwards.

# Singing prototype — O Tannenbaum

An offline experiment, not part of the device. It asks the same Edge TTS voice
the companion uses to speak each word, then moves the pitch onto the melody with
WORLD resynthesis. The result is speech-to-singing: intelligible, robotic and
deliberately a little off-key.

## Run

```sh
cd /path/to/desk-companion
python3 -m venv prototypes/singing/.venv
prototypes/singing/.venv/bin/pip install -r prototypes/singing/requirements.txt
prototypes/singing/.venv/bin/python prototypes/singing/sing.py
```

Outputs in `prototypes/singing/out/`:

- `oh_tannenbaum_voice.wav` / `.mp3` — voice only
- `oh_tannenbaum_mix.wav` / `.mp3` — voice plus a quiet music-box guide

The word recordings are cached in `out/cache/`; delete it to re-render.

## What to listen for

- Is the melody recognisable without reading the title?
- Are the words understandable, especially "Tannenbaum", "Blätter", "schneit"?
- Is the detune charming or just broken? The current settings use about
  10 cents per note, 5 Hz vibrato and a flat final note.

## Limits

Edge TTS is a speech model. It has no sustained notes and no singing training.
This script does not make it a singer; it imposes a melody on speech. For real
singing, use a singing synthesizer or record a human.

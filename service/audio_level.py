"""Measures a captured turn: is there speech in it at all?

Whisper never answers "nothing" on near-silence; it invents something. A latch
that opened on a click therefore became thirteen turns in a row one evening,
every transcript a hallucination ("Vielen Dank.", "gekommen."), and every answer
fed the next latch. The transcript cannot be trusted to catch that, so the audio
is measured before the model runs.

The measure has to survive a loud, short click *and* a quiet word. So the bar
for "voiced" rises with the turn's own peak: a click lifts the bar above itself
and disqualifies itself, while a word sits well above the room.

Only follow-up turns are filtered. A button press is a deliberate act and its
capture is trusted.
"""

from __future__ import annotations

import math
import os
from array import array

SAMPLE_RATE = 16000
FRAME_MS = 20
HEADER = 44  # the device's WAV header

# Frames at or above the bar count as voiced. A syllable is about 150 ms, a
# short word about 250 ms. The device itself needs 100 ms above its wake
# threshold before it even starts a capture, so this only has to catch a blip
# that is a hair longer than that.
MIN_VOICED_MS = int(os.environ.get("FOLLOWUP_MIN_VOICED_MS", "120"))
# The bar never drops below this: the room floor sits at 20-40 rms.
FLOOR = float(os.environ.get("FOLLOWUP_FLOOR", "120"))
# How far below the turn's own peak the bar sits.
PEAK_SHARE = 0.35
# One-pole high-pass, about 127 Hz at 16 kHz. Removes the microphone's drift
# and leaves speech, which starts at 120 Hz and carries its content above.
HP_ALPHA = 0.95


def analyse(wav: bytes) -> dict:
    """Measures the speech content of one captured turn.

    The capture is high-passed first. The device's own filter sits at 13 Hz,
    which is useless against the drift that fooled the latch: over thirteen
    turns the false captures held **87 % of their energy below 60 Hz**, a
    wandering DC offset of the microphone, while speech has 0 % there and 96 %
    between 120 and 1000 Hz. Filtering is what separates them; the level alone
    never could.

    Args:
        wav (bytes): 16 kHz mono 16-bit WAV, as the device uploads it.

    Returns:
        dict: ``peak`` (loudest 20 ms frame), ``voiced_ms`` (time at or above
            the bar), ``threshold`` (the bar that was used) and ``duration_ms``.
    """
    pcm = wav[HEADER:]
    per_frame = SAMPLE_RATE * FRAME_MS // 1000
    samples = array("h")
    samples.frombytes(pcm[: len(pcm) - len(pcm) % 2])

    filtered = []
    prev_in = 0.0
    prev_out = 0.0
    for value in samples:
        out = value - prev_in + HP_ALPHA * prev_out
        prev_in = value
        prev_out = out
        filtered.append(out)

    levels = []
    for start in range(0, len(filtered) - per_frame + 1, per_frame):
        frame = filtered[start:start + per_frame]
        total = 0.0
        for value in frame:
            total += value * value
        levels.append(math.sqrt(total / len(frame)))

    peak = max(levels) if levels else 0.0
    threshold = max(FLOOR, PEAK_SHARE * peak)
    voiced = sum(1 for level in levels if level >= threshold)
    return {
        "peak": peak,
        "voiced_ms": voiced * FRAME_MS,
        "threshold": threshold,
        "duration_ms": len(levels) * FRAME_MS,
    }


def has_speech(wav: bytes) -> tuple[bool, dict]:
    """Tells whether a captured turn contains speech worth an answer.

    Args:
        wav (bytes): 16 kHz mono 16-bit WAV, as the device uploads it.

    Returns:
        tuple: True when the turn should run, and the measurement for the log.
    """
    level = analyse(wav)
    return level["voiced_ms"] >= MIN_VOICED_MS, level

"""Renders a deliberately off-key sung prototype of "O Tannenbaum".

The voice is the same Edge TTS voice the companion uses. Edge TTS is a speech
model, so the script does not ask it to sing: it speaks each word, then WORLD
resynthesis replaces the pitch with a melody. The result is speech-to-singing,
not a real singing voice. That is the point of the prototype.

Run from the repository root:

    .venv/bin/python prototypes/singing/sing.py

Outputs land in ``prototypes/singing/out/`` as WAV and MP3.
"""

from __future__ import annotations

import asyncio
import hashlib
import subprocess
import tempfile
import warnings
from dataclasses import dataclass
from pathlib import Path

import edge_tts
import numpy as np
import pyworld as pw
from scipy.io import wavfile
from scipy.ndimage import gaussian_filter1d
from scipy.signal import butter, fftconvolve, find_peaks, sosfilt

warnings.filterwarnings(
    "ignore", message="pkg_resources is deprecated as an API")

FS = 22050
FRAME_MS = 5.0
BEAT_S = 0.52
VOICE = "de-DE-SeraphinaMultilingualNeural"
PITCH = "+30Hz"
RATE = "-12%"
SEED = 7

OUT = Path(__file__).parent / "out"
CACHE = OUT / "cache"

C4, D4, E4, F4, G4, A4, B4, C5 = 60, 62, 64, 65, 67, 69, 71, 72


@dataclass(frozen=True)
class Note:
    """One sung note.

    Attributes:
        midi (int): MIDI note number.
        beats (float): Length in beats.
    """

    midi: int
    beats: float


@dataclass(frozen=True)
class Word:
    """A word and the notes it carries.

    Attributes:
        text (str): German text, one TTS request.
        notes (tuple[Note, ...]): One note per syllable.
        syllables (int): Syllable count, used to split the audio.
    """

    text: str
    notes: tuple[Note, ...]
    syllables: int


def _n(midi: int, beats: float) -> Note:
    """Builds a note.

    Args:
        midi (int): MIDI note number.
        beats (float): Length in beats.

    Returns:
        Note: The note.
    """
    return Note(midi, beats)


# Melody: German Wikipedia's LilyPond score, transposed from G major to C major.
# One note per syllable. The first and last two lines share the same phrase.
PHRASE_A = (
    Word("O", (_n(G4, 0.5),), 1),
    Word("Tannenbaum", (_n(C4, 0.75), _n(C4, 0.25), _n(C4, 1.0)), 3),
    Word("o", (_n(D4, 1.0),), 1),
    Word("Tannenbaum", (_n(E4, 0.75), _n(E4, 0.25), _n(E4, 1.5)), 3),
    Word("wie", (_n(E4, 0.5),), 1),
    Word("treu", (_n(D4, 0.5),), 1),
    Word("sind", (_n(E4, 0.5),), 1),
    Word("deine", (_n(F4, 1.0), _n(B4, 1.0)), 2),
    Word("Blätter", (_n(D4, 1.0), _n(C4, 2.0)), 2),
)

PHRASE_B = (
    Word("Du", (_n(G4, 0.5),), 1),
    Word("grünst", (_n(G4, 0.75),), 1),
    Word("nicht", (_n(E4, 0.25),), 1),
    Word("nur", (_n(A4, 1.5),), 1),
    Word("zur", (_n(G4, 0.5),), 1),
    Word("Sommerzeit", (_n(F4, 0.75), _n(F4, 0.25), _n(F4, 1.5)), 3),
    Word("nein", (_n(F4, 0.5),), 1),
    Word("auch", (_n(F4, 0.75),), 1),
    Word("im", (_n(D4, 0.25),), 1),
    Word("Winter", (_n(G4, 1.5), _n(F4, 0.5)), 2),
    Word("wenn", (_n(F4, 1.0),), 1),
    Word("es", (_n(E4, 1.0),), 1),
    Word("schneit", (_n(E4, 1.0),), 1),
)

SONG = (
    ("A", PHRASE_A),
    ("B", PHRASE_B),
    ("A", PHRASE_A),
)


def _hz(midi: int) -> float:
    """Converts a MIDI note to hertz.

    Args:
        midi (int): MIDI note number.

    Returns:
        float: Frequency in hertz.
    """
    return 440.0 * 2.0 ** ((midi - 69) / 12.0)


def _trim(x: np.ndarray, threshold: float = 0.01) -> np.ndarray:
    """Cuts leading and trailing silence from a word.

    Args:
        x (np.ndarray): Mono samples, -1..1.
        threshold (float): First/last amplitude that counts as sound.

    Returns:
        np.ndarray: The trimmed samples.
    """
    idx = np.flatnonzero(np.abs(x) > threshold)
    if not len(idx):
        return x
    start = max(0, idx[0] - int(0.01 * FS))
    end = min(len(x), idx[-1] + int(0.03 * FS))
    return x[start:end]


def _read_word(path: Path) -> np.ndarray:
    """Loads a mono WAV as float samples.

    Args:
        path (Path): WAV file.

    Returns:
        np.ndarray: Samples in -1..1.
    """
    fs, raw = wavfile.read(path)
    if fs != FS:
        raise ValueError(f"{path}: expected {FS} Hz, got {fs}")
    if raw.ndim > 1:
        raw = raw[:, 0]
    return _trim(raw.astype(np.float64) / 32768.0)


def _render_word(word: str) -> np.ndarray:
    """Speaks one word and returns its samples, with a disk cache.

    Args:
        word (str): German word.

    Returns:
        np.ndarray: Mono samples at ``FS``.

    Raises:
        RuntimeError: If Edge TTS or ffmpeg fails three times.
    """
    CACHE.mkdir(parents=True, exist_ok=True)
    slug = "".join(c if c.isalnum() else "_" for c in word.lower())
    digest = hashlib.sha1(word.encode("utf-8")).hexdigest()[:6]
    wav = CACHE / f"{slug}-{digest}.wav"
    if wav.exists():
        try:
            return _read_word(wav)
        except Exception:  # noqa: BLE001 - a broken cache file is re-rendered
            wav.unlink(missing_ok=True)

    last: Exception | None = None
    for _ in range(3):
        try:
            with tempfile.TemporaryDirectory() as tmp:
                mp3 = Path(tmp) / "word.mp3"
                raw = Path(tmp) / "word.wav"

                async def speak() -> None:
                    communicate = edge_tts.Communicate(
                        word, VOICE, pitch=PITCH, rate=RATE)
                    await communicate.save(str(mp3))

                asyncio.run(speak())
                subprocess.run(
                    ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                     "-i", str(mp3), "-ar", str(FS), "-ac", "1",
                     "-c:a", "pcm_s16le", str(raw)],
                    check=True,
                )
                wavfile.write(wav, FS, (np.clip(_read_word(raw), -1, 1)
                                        * 32767).astype(np.int16))
                return _read_word(wav)
        except Exception as exc:  # noqa: BLE001 - retry the network call
            last = exc
    raise RuntimeError(f"cannot render {word!r}: {last}")


def _syllable_boundaries(x: np.ndarray, count: int) -> list[float]:
    """Estimates syllable boundaries in a spoken word.

    Uses the RMS envelope and its valleys. Falls back to equal spacing when the
    detector finds too few valleys.

    Args:
        x (np.ndarray): Mono word samples.
        count (int): Number of syllables.

    Returns:
        list[float]: Boundary positions in seconds, length ``count - 1``.
    """
    if count <= 1:
        return []
    hop = int(0.01 * FS)
    frames = max(1, (len(x) - hop) // hop)
    rms = np.array([
        np.sqrt(np.mean(x[i * hop:i * hop + hop] ** 2)) for i in range(frames)
    ])
    rms = gaussian_filter1d(rms, sigma=2.0)
    peaks, _ = find_peaks(-rms, distance=max(1, int(0.08 / 0.01)),
                          prominence=max(0.002, float(rms.max()) * 0.04))
    if len(peaks) >= count - 1:
        # Keep the deepest valleys, then restore their time order.
        deepest = sorted(peaks, key=lambda i: rms[i])[:count - 1]
        return sorted(float(i * 0.01) for i in deepest)
    return [len(x) / FS * i / count for i in range(1, count)]


def _resample(mat: np.ndarray, frames: int) -> np.ndarray:
    """Resamples a feature matrix along time.

    Args:
        mat (np.ndarray): Matrix with one row per frame.
        frames (int): Target row count.

    Returns:
        np.ndarray: Resampled matrix.
    """
    if len(mat) == frames:
        return mat
    old = np.linspace(0.0, 1.0, len(mat))
    new = np.linspace(0.0, 1.0, frames)
    return np.stack([np.interp(new, old, mat[:, i])
                     for i in range(mat.shape[1])], axis=1)


def _smooth_voiced(f0: np.ndarray, voiced: np.ndarray,
                   sigma: float = 3.0) -> np.ndarray:
    """Smooths a pitch track without dragging unvoiced frames to zero.

    Args:
        f0 (np.ndarray): Pitch in hertz, zero where unvoiced.
        voiced (np.ndarray): Boolean voicing mask.
        sigma (float): Gaussian width in frames.

    Returns:
        np.ndarray: Smoothed pitch, zero where unvoiced.
    """
    mask = voiced.astype(float)
    num = gaussian_filter1d(f0 * mask, sigma=sigma)
    den = gaussian_filter1d(mask, sigma=sigma)
    out = np.divide(num, den, out=np.zeros_like(num), where=den > 1e-6)
    out[~voiced] = 0.0
    return out


def _sing_word(word: Word, rng: np.random.Generator,
               final: bool) -> tuple[np.ndarray, np.ndarray]:
    """Turns one spoken word into a sung word.

    Args:
        word (Word): Text and notes.
        rng (np.random.Generator): Deterministic humanisation.
        final (bool): True for the last word of the song, which ends flat.

    Returns:
        tuple[np.ndarray, np.ndarray]: Sung voice and music-box guide.
    """
    x = _render_word(word.text)
    total_beats = sum(note.beats for note in word.notes)
    target_s = total_beats * BEAT_S
    frames = max(1, int(round(target_s * 1000 / FRAME_MS)))

    f0, t = pw.harvest(x, FS, f0_floor=80.0, f0_ceil=600.0,
                       frame_period=FRAME_MS)
    sp = pw.cheaptrick(x, f0, t, FS)
    ap = pw.d4c(x, f0, t, FS)
    voiced = f0 > 0
    if not voiced.any():
        empty = np.zeros(int(target_s * FS), dtype=np.float64)
        return empty, empty.copy()

    sp2 = _resample(sp, frames)
    ap2 = _resample(ap, frames)
    voiced2 = np.interp(np.linspace(0, len(f0) - 1, frames),
                        np.arange(len(f0)), voiced.astype(float)) > 0.5

    # Place the note changes at estimated syllable valleys, then stretch the
    # whole word. Cutting the word would lose coarticulation; moving the pitch
    # under it keeps the consonants where the TTS put them.
    boundaries = _syllable_boundaries(x, word.syllables)
    note_at = np.zeros(frames, dtype=int)
    edge = 0.0
    for note_index, boundary in enumerate(boundaries + [len(x) / FS]):
        start = int(round(edge / (len(x) / FS) * frames))
        end = int(round(boundary / (len(x) / FS) * frames))
        note_at[start:end] = min(note_index, len(word.notes) - 1)
        edge = boundary

    target = np.zeros(frames, dtype=np.float64)
    music = np.zeros(int(target_s * FS), dtype=np.float64)
    time = np.arange(frames) * FRAME_MS / 1000.0
    for note_index, note in enumerate(word.notes):
        # A little detune and a slow drift make it human rather than a synth.
        detune = rng.uniform(-12.0, 12.0)
        if final and note_index == len(word.notes) - 1:
            detune -= 10.0  # a tired last note, not a perfect cadence
        drift = rng.uniform(-4.0, 4.0)
        vibrato = 11.0 * np.sin(2 * np.pi * rng.uniform(4.8, 5.6) * time
                                + rng.uniform(0, 2 * np.pi))
        hz = _hz(note.midi) * 2 ** ((detune + drift + vibrato) / 1200.0)
        target[note_at == note_index] = hz[note_at == note_index]

    # Portamento: short glides between notes, no glides through consonants.
    target = _smooth_voiced(target, voiced2, sigma=3.0)
    target[~voiced2] = 0.0

    y = pw.synthesize(target, sp2, ap2, FS, frame_period=FRAME_MS)

    # A quiet music-box copy of the melody gives the ear a reference. Each
    # note starts where its syllable starts, not all at the word start.
    for note_index, note in enumerate(word.notes):
        active = np.flatnonzero(note_at == note_index)
        if not len(active):
            continue
        start = int(active[0] * FRAME_MS / 1000.0 * FS)
        length = min(note.beats * BEAT_S, 0.7)
        tt = np.arange(int(length * FS)) / FS
        if not len(tt):
            continue
        env = np.exp(-tt / 0.22) * (1.0 - np.exp(-tt / 0.004))
        tone = (np.sin(2 * np.pi * _hz(note.midi) * tt)
                + 0.35 * np.sin(4 * np.pi * _hz(note.midi) * tt)
                + 0.12 * np.sin(6 * np.pi * _hz(note.midi) * tt))
        end = min(len(music), start + len(tt))
        music[start:end] += (tone * env * 0.18)[:end - start]

    y = np.pad(y, (0, max(0, len(music) - len(y))))
    y = y[:len(music)]
    return y, music


def _crossfade(left: np.ndarray, right: np.ndarray,
               ms: float = 24.0) -> np.ndarray:
    """Joins two blocks with an equal-power crossfade.

    Args:
        left (np.ndarray): First block.
        right (np.ndarray): Second block.
        ms (float): Crossfade length.

    Returns:
        np.ndarray: Joined samples.
    """
    n = min(len(left), len(right), int(ms * FS / 1000))
    if n <= 0:
        return np.concatenate([left, right])
    fade = np.linspace(0.0, np.pi / 2, n)
    joined = np.empty(len(left) + len(right) - n)
    joined[:len(left)] = left
    joined[len(left) - n:len(left)] = (left[-n:] * np.cos(fade)
                                       + right[:n] * np.sin(fade))
    joined[len(left):] = right[n:]
    return joined


def _build() -> tuple[np.ndarray, np.ndarray]:
    """Builds the voice track and the music-box guide.

    Returns:
        tuple[np.ndarray, np.ndarray]: Voice and guide, same length.
    """
    rng = np.random.default_rng(SEED)
    voice = np.zeros(0)
    guide = np.zeros(0)
    for phrase_index, (_, phrase) in enumerate(SONG):
        for word_index, word in enumerate(phrase):
            final = (phrase_index == len(SONG) - 1
                     and word_index == len(phrase) - 1)
            block_voice, block_guide = _sing_word(word, rng, final)
            if len(voice):
                voice = _crossfade(voice, block_voice)
                guide = _crossfade(guide, block_guide)
            else:
                voice = block_voice
                guide = block_guide
        if phrase_index < len(SONG) - 1:
            gap = np.zeros(int(0.35 * FS))
            voice = np.concatenate([voice, gap])
            guide = np.concatenate([guide, gap])
    return voice, guide


def _master(x: np.ndarray) -> np.ndarray:
    """Filters, adds a small room, and normalises.

    Args:
        x (np.ndarray): Mono samples.

    Returns:
        np.ndarray: Mastered samples.
    """
    sos = butter(2, 80.0, btype="highpass", fs=FS, output="sos")
    x = sosfilt(sos, x)

    rng = np.random.default_rng(11)
    length = int(0.8 * FS)
    ir = rng.normal(0.0, 1.0, length) * np.exp(-np.arange(length) / (0.22 * FS))
    ir[0] = 1.0
    ir /= np.sqrt(np.sum(ir ** 2))
    wet = fftconvolve(x, ir)[:len(x)]
    x = 0.82 * x + 0.18 * wet

    peak = float(np.max(np.abs(x))) or 1.0
    return x / peak * 0.89


def _write(name: str, samples: np.ndarray) -> None:
    """Writes a WAV and an MP3.

    Args:
        name (str): Base file name without extension.
        samples (np.ndarray): Mono samples.
    """
    OUT.mkdir(parents=True, exist_ok=True)
    wav = OUT / f"{name}.wav"
    wavfile.write(wav, FS, (np.clip(samples, -1, 1) * 32767).astype(np.int16))
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(wav),
         "-codec:a", "libmp3lame", "-b:a", "192k", str(wav.with_suffix(".mp3"))],
        check=True,
    )
    print(f"{wav}  {len(samples) / FS:.1f} s")


def main() -> None:
    """Renders the prototype and writes both versions."""
    voice, guide = _build()
    _write("oh_tannenbaum_voice", _master(voice))
    # The guide is deliberately quiet; it is a pitch reference, not a backing
    # track. Mixing before mastering keeps the balance stable.
    _write("oh_tannenbaum_mix", _master(voice + 0.22 * guide))


if __name__ == "__main__":
    main()

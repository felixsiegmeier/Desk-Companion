"""Speech-to-text through the Groq API.

Kept separate from app.py so the HTTP layer stays readable and the provider can
be swapped without touching the endpoints.
"""

import os
from pathlib import Path

import httpx

GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
# The turbo is distilled (4 decoder layers instead of 32) and degrades first on
# the hard audio: a child's voice, quiet speech, a room around it. The full
# model costs about a second more and hears the child better. GROQ_STT_MODEL
# overrides it, so the turbo stays available for a latency A/B.
MODEL = os.environ.get("GROQ_STT_MODEL", "whisper-large-v3")

# Whisper decodes the start of the audio conditioned on this text, so the names
# and places a child voice mangles most come back right (a mangled name is
# corrected against a word the decoder has already seen). Written as a sentence,
# not a bare list: fed a list, Whisper tends to continue it on unclear audio and
# hands the list back as the transcript. It is a fixed vocabulary and never the
# previous utterance, for the same reason - old text makes it repeat itself on
# near-silence, which is exactly the "Vielen Dank." hallucination already seen.
# `is_hint_echo` catches the residue.
#
# The real names, pets and places are local configuration: `STT_HINT` in the
# `.env`. Unset, the decoder is conditioned on the robot alone.
DEFAULT_HINT = "Ein Kind spricht mit dem kleinen Schreibtischroboter."


def hint() -> str:
    """Returns the decoder hint for Whisper.

    Read at call time, not at import: the service loads its ``.env`` after the
    modules are imported, so a module-level read would miss it.

    Returns:
        str: ``STT_HINT`` from the environment, or a generic sentence.
    """
    return os.environ.get("STT_HINT") or DEFAULT_HINT


def _words(text: str) -> list[str]:
    """Splits text into lowercase words without punctuation."""
    cleaned = "".join(ch if ch.isalnum() else " " for ch in text.lower())
    return [word for word in cleaned.split() if word]


def is_hint_echo(text: str) -> bool:
    """Tells whether a transcript is just the decoder hint read back.

    Whisper continues its initial prompt on unclear audio, so a silence can
    come back as the hint's own words. That is the prompt, not the child, and
    the model must not act on it.

    Args:
        text (str): The transcript.

    Returns:
        bool: True when nearly every word of the transcript is a hint word.
    """
    said = _words(text)
    if len(said) < 2:
        return False
    known = set(_words(hint()))
    share = sum(1 for word in said if word in known) / len(said)
    return share >= 0.8


def load_env(path: Path | None = None) -> None:
    """Loads KEY=VALUE pairs from the service .env into the environment.

    Args:
        path (Path | None): File to read. Defaults to ``.env`` next to this file.
    """
    env_path = path or Path(__file__).with_name(".env")
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


async def transcribe(wav: bytes, language: str = "de") -> str:
    """Transcribes a WAV file with Groq Whisper.

    Args:
        wav (bytes): PCM WAV audio, mono or stereo.
        language (str): ISO language hint for the model.

    Returns:
        str: The transcript, empty if nothing was recognised.

    Raises:
        RuntimeError: If the API key is missing or the request fails.
    """
    key = os.environ.get("GROQ_API_KEY", "")
    if not key:
        raise RuntimeError("GROQ_API_KEY is not set")

    data = {
        "model": MODEL,
        "language": language,
        "response_format": "json",
        "temperature": "0",
        "prompt": hint(),
    }
    files = {"file": ("audio.wav", wav, "audio/wav")}
    headers = {"Authorization": f"Bearer {key}"}

    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(GROQ_URL, headers=headers, data=data, files=files)

    if response.status_code != 200:
        raise RuntimeError(f"groq {response.status_code}: {response.text[:200]}")
    return response.json().get("text", "").strip()

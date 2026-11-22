"""Speech-to-text through the Groq API.

Kept separate from app.py so the HTTP layer stays readable and the provider can
be swapped without touching the endpoints.
"""

import os
from pathlib import Path

import httpx

GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
MODEL = os.environ.get("GROQ_STT_MODEL", "whisper-large-v3-turbo")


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
    }
    files = {"file": ("audio.wav", wav, "audio/wav")}
    headers = {"Authorization": f"Bearer {key}"}

    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(GROQ_URL, headers=headers, data=data, files=files)

    if response.status_code != 200:
        raise RuntimeError(f"groq {response.status_code}: {response.text[:200]}")
    return response.json().get("text", "").strip()

"""Measures one turn: header, first audio, end."""

import asyncio
import sys
import time
from pathlib import Path

import httpx
import stt

URL = "http://127.0.0.1:8080/turn_raw"


async def run(wav: Path, device: str = "nora") -> None:
    started = time.monotonic()
    async with httpx.AsyncClient(timeout=90.0) as client:
        async with client.stream(
            "POST", URL, params={"device": device, "probe": 1},
            content=wav.read_bytes(),
            headers={"Content-Type": "audio/wav"},
        ) as response:
            t_header = time.monotonic() - started
            emotion = response.headers.get("x-emotion", "?")
            total = 0
            t_first_audio = None
            async for chunk in response.aiter_bytes(4096):
                total += len(chunk)
                if t_first_audio is None and total > 44 + 4000:
                    t_first_audio = time.monotonic() - started
    end = time.monotonic() - started
    print(f"emotion {emotion:12s} header {t_header:4.2f}s "
          f"first audio {t_first_audio:4.2f}s total {end:4.2f}s "
          f"{total / 44100:4.1f}s audio")


if __name__ == "__main__":
    stt.load_env(Path(".env"))
    asyncio.run(run(Path(sys.argv[1])))

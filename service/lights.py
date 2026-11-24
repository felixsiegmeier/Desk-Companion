"""The last colour sent to a device's LED strip.

A night light should keep the colour the child picked instead of replacing it
with warm white. The device keeps its override in RAM only, so the service
remembers the last colour and its expiry here. Night mode itself lives in
:mod:`night`; this module is only the colour memory.

State lives on disk next to the other runtime files, so a service restart does
not forget a colour that is still running.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

STATE = Path(__file__).parent / "state"
FILE = STATE / "lights.json"

_last: dict[str, dict] = {}


def load() -> None:
    """Reads the stored colours."""
    global _last
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    _last = data if isinstance(data, dict) else {}


def _save() -> None:
    """Writes the colours atomically."""
    STATE.mkdir(exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_last), encoding="utf-8")
    tmp.replace(FILE)


def remember(device: str, table: list[tuple[int, int, int]], level: float,
             seconds: int) -> None:
    """Stores the colour that is now on the strip.

    Args:
        device (str): Device id.
        table (list[tuple[int, int, int]]): One RGB triple per colour.
        level (float): Brightness 0..1.
        seconds (int): How long the colour stays, in seconds.
    """
    _last[device] = {
        "table": [[int(r), int(g), int(b)] for r, g, b in table],
        "level": float(level),
        "expires": time.time() + max(1, int(seconds)),
    }
    _save()


def active(device: str) -> dict | None:
    """Returns the colour still running on a device, if any.

    Args:
        device (str): Device id.

    Returns:
        dict | None: ``{"table": [[r, g, b], ...], "level": ..., "expires": ...}``
        or None when nothing is active.
    """
    item = _last.get(device)
    if not isinstance(item, dict) or item.get("expires", 0) <= time.time():
        return None
    return item

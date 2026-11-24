"""Night mode: the device keeps working, it just stops being a lamp.

Not the same as :mod:`paused`. Pause blocks input because a parent wants quiet;
night keeps everything available and dims what is visible, because the child is
going to sleep. The first interaction - a button press, which starts a turn -
ends it, and the service clears the flag when that turn arrives. A follow-up
heard in the latch is not a fresh interaction and leaves the mode alone, so
"Danke, gute Nacht" after the night light does not wake the room. A night light
is an active colour and stays visible even while the mode is on.

State lives on disk and is published at connect, so a restart at 3 a.m. does not
light the room.
"""

from __future__ import annotations

import json
from pathlib import Path

STATE = Path(__file__).parent / "state"
FILE = STATE / "night.json"

_on: dict[str, bool] = {}


def load() -> None:
    """Reads the stored flags."""
    global _on
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    _on = {key: bool(value) for key, value in data.items()} if isinstance(data, dict) else {}


def _save() -> None:
    """Writes the flags atomically."""
    STATE.mkdir(exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_on), encoding="utf-8")
    tmp.replace(FILE)


def is_on(device: str) -> bool:
    """Tells whether a device is in night mode.

    Args:
        device (str): Device id.

    Returns:
        bool: True while it should stay dark.
    """
    return _on.get(device, False)


def set_on(device: str, on: bool) -> bool:
    """Switches night mode for a device.

    Args:
        device (str): Device id.
        on (bool): True to dim down.

    Returns:
        bool: The state afterwards.
    """
    if on:
        _on[device] = True
    else:
        _on.pop(device, None)
    _save()
    return on

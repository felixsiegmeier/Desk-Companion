"""Pause switch: a device that is off for input.

A parent may want to stop the robot without unplugging it. Paused means: the
device shows a sleeping face, no LEDs, and a button press answers with one
sentence instead of opening the microphone.

The state is stored on disk so a restart does not quietly wake it up, and it is
published over MQTT so the device reacts within a second.
"""

import json
import time
from pathlib import Path

STATE = Path(__file__).parent / "state"
FILE = STATE / "paused.json"

_paused: dict[str, float] = {}


def load() -> None:
    """Reads the stored state."""
    global _paused
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    _paused = data if isinstance(data, dict) else {}


def _save() -> None:
    """Writes the state atomically."""
    STATE.mkdir(exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_paused, ensure_ascii=False), encoding="utf-8")
    tmp.replace(FILE)


def is_paused(device: str) -> bool:
    """Tells whether a device is paused.

    Args:
        device (str): Device id.

    Returns:
        bool: True when it should stay silent.
    """
    return device in _paused


def set_paused(device: str, paused: bool) -> bool:
    """Switches a device on or off.

    Args:
        device (str): Device id.
        paused (bool): True to pause.

    Returns:
        bool: The state afterwards.
    """
    if paused and device not in _paused:
        _paused[device] = time.time()
    elif not paused:
        _paused.pop(device, None)
    else:
        return True
    _save()
    return paused


def paused_since(device: str) -> float:
    """Returns when a device was paused, 0 if it is awake.

    Args:
        device (str): Device id.

    Returns:
        float: Unix timestamp or 0.
    """
    return _paused.get(device, 0.0)

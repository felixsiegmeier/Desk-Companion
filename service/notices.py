"""Things the robot has to tell, waiting to be asked.

A timer that fires into an empty room is lost. Every spoken notice is therefore
also stored here and announced to the device as a badge; the next conversation
picks it up and clears it.
"""

import json
import time
from pathlib import Path

STATE = Path(__file__).parent / "state"
FILE = STATE / "notices.json"
MAX_KEPT = 5


def _read() -> dict:
    """Returns the stored notices per device."""
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: dict) -> None:
    """Writes the notice file atomically.

    Args:
        data (dict): Device id to list of notices.
    """
    STATE.mkdir(exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(FILE)


def add(device: str, text: str) -> int:
    """Stores a notice and returns how many that device has waiting.

    Args:
        device (str): Device id.
        text (str): What the robot should say when asked.

    Returns:
        int: Number of waiting notices.
    """
    data = _read()
    entries = data.setdefault(device, [])
    entries.append({"text": text.strip(), "ts": time.strftime("%H:%M"),
                    "at": time.time()})
    data[device] = entries[-MAX_KEPT:]
    _write(data)
    return len(data[device])


def count(device: str) -> int:
    """Returns how many notices wait for a device.

    Args:
        device (str): Device id.

    Returns:
        int: Number of waiting notices.
    """
    return len(_read().get(device, []))


def peek(device: str, min_age_s: float = 0.0) -> list[dict]:
    """Returns the waiting notices without clearing them.

    Args:
        device (str): Device id.
        min_age_s (float): Skip notices younger than this. A message spoken a
            second ago is not "offen" and should not be repeated.

    Returns:
        list[dict]: Notices with text and time.
    """
    now = time.time()
    return [item for item in _read().get(device, [])
            if now - item.get("at", 0) >= min_age_s]


def take(device: str) -> list[dict]:
    """Returns and clears the notices of a device.

    Args:
        device (str): Device id.

    Returns:
        list[dict]: The notices that were waiting.
    """
    data = _read()
    entries = data.pop(device, [])
    if entries:
        _write(data)
    return entries

"""Volume: ten steps per device, stored so a restart does not shout.

The device keeps no state of its own here; the service owns the number and
publishes it whenever a device connects. That way a re-flash or a power cut
cannot leave the loudspeaker at a level nobody set.

Step 0 is silent, 10 is full. The default is 8, which the amplifier has room
for without clipping the voice.
"""

from __future__ import annotations

import json
from pathlib import Path

STATE = Path(__file__).parent / "state"
FILE = STATE / "volume.json"

DEFAULT = 8
MAX_STEP = 10

_steps: dict[str, int] = {}


def load() -> None:
    """Reads the stored steps."""
    global _steps
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    _steps = {key: int(value) for key, value in data.items()} if isinstance(data, dict) else {}


def _save() -> None:
    """Writes the steps atomically."""
    STATE.mkdir(exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_steps), encoding="utf-8")
    tmp.replace(FILE)


def step(device: str) -> int:
    """Returns the volume step of a device.

    Args:
        device (str): Device id.

    Returns:
        int: 0 to 10.
    """
    return max(0, min(MAX_STEP, _steps.get(device, DEFAULT)))


def set_step(device: str, value: int) -> int:
    """Sets the volume step of a device.

    Args:
        device (str): Device id.
        value (int): Requested step; clamped to 0..10.

    Returns:
        int: The step afterwards.
    """
    step_value = max(0, min(MAX_STEP, int(value)))
    _steps[device] = step_value
    _save()
    return step_value


def shift(device: str, delta: int) -> int:
    """Moves the volume by a number of steps.

    Args:
        device (str): Device id.
        delta (int): Positive for louder, negative for quieter.

    Returns:
        int: The step afterwards.
    """
    return set_step(device, step(device) + delta)

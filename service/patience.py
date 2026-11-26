"""How many turns in a row made no sense before the device stops following up.

Speech from another room reaches the latch as speech, so neither the microphone
threshold nor the level gate can drop it - it is only *unintelligible*, and every
answer used to re-arm the latch. One evening the robot followed a family
conversation in the next room for six turns. Two answers that had to ask back in
a row is the point to stop listening on its own; the button still wakes it, so
the child is never locked out.

Kept in memory only: a restart is a fresh interaction anyway, and a stale streak
from before a reboot would be wrong.
"""

GIVE_UP_AFTER = 2

_streak: dict[str, int] = {}


def reset(device: str) -> None:
    """Forgets the streak of a device.

    Args:
        device (str): Device id.
    """
    _streak.pop(device, None)


def note_unclear(device: str) -> bool:
    """Counts one turn that made no sense and tells whether patience is spent.

    Args:
        device (str): Device id.

    Returns:
        bool: True when the device should stop following up.
    """
    _streak[device] = _streak.get(device, 0) + 1
    return _streak[device] >= GIVE_UP_AFTER


def streak(device: str) -> int:
    """Returns how many turns in a row made no sense.

    Args:
        device (str): Device id.

    Returns:
        int: The current streak, 0 when the last turn was understood.
    """
    return _streak.get(device, 0)

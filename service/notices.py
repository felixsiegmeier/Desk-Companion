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


def add(device: str, text: str, ident: str = "") -> int:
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
                    "at": time.time(), "ident": ident})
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


def drop(ident: str) -> None:
    """Removes a notice by the id of its recording.

    Args:
        ident (str): Stored message id.
    """
    if not ident:
        return
    data = _read()
    changed = False
    for device in list(data):
        before = data[device]
        after = [item for item in before if item.get("ident") != ident]
        if len(after) != len(before):
            changed = True
        if after:
            data[device] = after
        else:
            data.pop(device)
    if changed:
        _write(data)


def playback(device: str, min_age_s: float = 0.0) -> list[dict]:
    """Returns the notices that should be played before the next answer.

    Someone is at the device, so the recorded message is simply played instead of
    being described. Notices are only created after a silence, so there is
    nothing to filter by age.

    Args:
        device (str): Device id.
        min_age_s (float): Ignore anything younger than this.

    Returns:
        list[dict]: Notices with a stored recording, oldest first.
    """
    now = time.time()
    return [item for item in _read().get(device, [])
            if item.get("ident") and now - item.get("at", 0) >= min_age_s]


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


def _words(text: str) -> list[str]:
    """Splits a text into lowercase words, punctuation dropped."""
    cleaned = "".join(char if char.isalnum() else " " for char in text.lower())
    return cleaned.split()


def deliver(device: str, answer: str) -> list[dict]:
    """Clears only the notices the answer actually passed on.

    A reply that says "there are two messages waiting" without their content
    must not clear them: the child's next question would hit an empty list.

    Args:
        device (str): Device id.
        answer (str): What the robot said.

    Returns:
        list[dict]: The notices that were delivered and removed.
    """
    data = _read()
    entries = data.get(device, [])
    if not entries:
        return []

    said = _words(answer)
    said_text = " ".join(said)
    delivered, kept = [], []
    for item in entries:
        words = _words(item["text"])
        distinctive = [word for word in set(words) if len(word) >= 5]
        hits = sum(1 for word in distinctive if word in said)
        if (item["text"].lower().strip() and
                " ".join(words) in said_text) or hits >= 2 or any(
                len(word) >= 6 for word in distinctive if word in said):
            delivered.append(item)
        else:
            kept.append(item)

    if delivered:
        if kept:
            data[device] = kept
        else:
            data.pop(device, None)
        _write(data)
    return delivered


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

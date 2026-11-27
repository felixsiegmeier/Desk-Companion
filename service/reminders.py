"""Reminders: a time, a text, and nothing running on the display.

The difference to a timer is not the mechanism but the intent. A timer is a
countdown you watch ("five more minutes"). A reminder is a note for later
("tomorrow at eight: breakfast"): it has to survive a week, it must be possible
to ask what is planned, and it must be possible to delete it again.

Stored in ``state/reminders.json``; the device only learns "there is one within
the next hours" so it can show a green dot.
"""

import asyncio
import json
import time
from pathlib import Path

STATE = Path(__file__).parent / "state"
FILE = STATE / "reminders.json"

TICK_S = 10
SOON_S = 6 * 3600
MAX_KEPT = 20

_reminders: list[dict] = []
_announce = None
_publish_soon = None
_task: asyncio.Task | None = None
_last_soon: dict[str, int] = {}


def load() -> None:
    """Reads the stored reminders, ignoring a broken file."""
    global _reminders
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = []
    _reminders = data if isinstance(data, list) else []


def _save() -> None:
    """Writes the reminder list atomically."""
    STATE.mkdir(exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_reminders, ensure_ascii=False), encoding="utf-8")
    tmp.replace(FILE)


def add(device: str, text: str, due: float, spoken: str = "") -> dict:
    """Stores a reminder.

    Args:
        device (str): Device id.
        text (str): The short note, shown in the app and in listings.
        due (float): Unix timestamp.
        spoken (str): The phrasing for the announcement, made when the reminder
            was set. Empty falls back to phrasing at the due time.

    Returns:
        dict: The stored reminder.
    """
    reminder = {
        "id": int(due),
        "device": device,
        "text": text.strip(),
        "spoken": spoken.strip(),
        "due": due,
        "created": time.time(),
    }
    if not reminder["text"]:
        return reminder
    _reminders[:] = [item for item in _reminders if item["id"] != reminder["id"]]
    _reminders.append(reminder)
    _reminders.sort(key=lambda item: item["due"])
    if len(_reminders) > MAX_KEPT:
        del _reminders[:-MAX_KEPT]
    _save()
    return reminder


def for_device(device: str) -> list[dict]:
    """Returns the reminders of a device, earliest first.

    Args:
        device (str): Device id.

    Returns:
        list[dict]: Stored reminders.
    """
    return sorted((item for item in _reminders if item["device"] == device),
                  key=lambda item: item["due"])


def soon_count(device: str) -> int:
    """Counts the reminders due within the next hours.

    Args:
        device (str): Device id.

    Returns:
        int: Number of upcoming reminders inside ``SOON_S``.
    """
    now = time.time()
    return len([item for item in _reminders
                if item["device"] == device and 0 <= item["due"] - now <= SOON_S])


def delete(device: str, query: str = "") -> list[dict]:
    """Deletes reminders of a device, all or the ones matching a query.

    Args:
        device (str): Device id.
        query (str): Id, time ("08:00") or text fragment; empty deletes all.

    Returns:
        list[dict]: The reminders that were removed.
    """
    wanted = query.strip().lower()
    keep, removed = [], []
    for item in _reminders:
        if item["device"] != device:
            keep.append(item)
            continue
        clock = time.strftime("%H:%M", time.localtime(item["due"]))
        if (not wanted or wanted == str(item["id"]) or wanted in clock
                or wanted in item["text"].lower()):
            removed.append(item)
        else:
            keep.append(item)
    if removed:
        _reminders[:] = keep
        _save()
    return removed


async def _run() -> None:
    """Fires due reminders and keeps the soon-dot up to date."""
    while True:
        await asyncio.sleep(TICK_S)
        now = time.time()

        due = [item for item in _reminders if item["due"] <= now]
        if due:
            _reminders[:] = [item for item in _reminders if item["due"] > now]
            _save()
            for item in due:
                try:
                    await _announce(item["device"], item["text"],
                                    item.get("spoken", ""))
                except Exception as exc:  # noqa: BLE001
                    print(f"reminder[{item['device']}]: {exc}", flush=True)

        for device in {item["device"] for item in _reminders} | set(_last_soon):
            count = soon_count(device)
            if _last_soon.get(device, -1) != count and _publish_soon is not None:
                _last_soon[device] = count
                try:
                    await _publish_soon(device, count)
                except Exception:  # noqa: BLE001 - the dot is cosmetic
                    pass


def start(announce, publish_soon) -> None:
    """Loads the store and starts the background check.

    Args:
        announce: Coroutine ``(device, text, spoken)`` that speaks a reminder.
            ``spoken`` is the phrasing made when the reminder was set, empty
            when it still has to be made.
        publish_soon: Coroutine ``(device, count)`` for the green dot.
    """
    global _announce, _publish_soon, _task
    _announce = announce
    _publish_soon = publish_soon
    load()
    if _task is None or _task.done():
        _task = asyncio.create_task(_run())

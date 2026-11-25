"""Timers that speak when they are due.

A timer is a text and a due time; the service speaks it through the same path a
phone message takes. The list lives in ``state/timers.json`` so a restart does
not forget it, and the check runs in the background.
"""

import asyncio
import json
import time
from pathlib import Path

STATE = Path(__file__).parent / "state"
FILE = STATE / "timers.json"

# How often due times are checked. Five seconds is invisible for a child and
# keeps the loop cheap.
TICK_S = 5
MAX_SECONDS = 7 * 86400

_timers: list[dict] = []
_announce = None
_on_done = None
_task: asyncio.Task | None = None


def load() -> None:
    """Reads the stored timers from disk, ignoring a broken file."""
    global _timers
    try:
        _timers = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        _timers = []
    if not isinstance(_timers, list):
        _timers = []


def _save() -> None:
    """Writes the timer list, dropping nothing."""
    STATE.mkdir(exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_timers, ensure_ascii=False), encoding="utf-8")
    tmp.replace(FILE)


def add(device: str, text: str, seconds: int) -> dict:
    """Adds a timer.

    Args:
        device (str): Device id.
        text (str): What to say when it fires.
        seconds (int): Delay, at most ``MAX_SECONDS``.

    Returns:
        dict: The stored timer.
    """
    delay = max(1, min(int(seconds), MAX_SECONDS))
    timer = {
        "device": device,
        "text": text.strip(),
        "due": time.time() + delay,
        "seconds": delay,
    }
    if timer["text"]:
        _timers.append(timer)
        _save()
    return timer


def add_at(device: str, text: str, due: float) -> dict:
    """Adds a reminder for an absolute time.

    Args:
        device (str): Device id.
        text (str): What to say when it fires.
        due (float): Unix timestamp.

    Returns:
        dict: The stored timer.
    """
    seconds = max(1, int(due - time.time()))
    timer = {
        "device": device,
        "text": text.strip(),
        "due": due,
        "seconds": seconds,
    }
    if timer["text"]:
        _timers.append(timer)
        _save()
    return timer


def pending(device: str) -> list[dict]:
    """Returns the timers of a device, earliest first.

    Args:
        device (str): Device id.

    Returns:
        list[dict]: Stored timers.
    """
    return sorted((t for t in _timers if t["device"] == device),
                  key=lambda t: t["due"])


def delete(device: str, query: str = "") -> list[dict]:
    """Deletes timers of a device, all or the ones matching a query.

    Reminders could be listed and deleted, timers could not: a child who asked
    to stop a running timer got "das habe ich nicht gefunden" because the model
    only had the reminder tools.

    Args:
        device (str): Device id.
        query (str): Text fragment; empty deletes all of the device's timers.

    Returns:
        list[dict]: The timers that were removed.
    """
    wanted = query.strip().lower()
    keep, removed = [], []
    for item in _timers:
        if item["device"] == device and (not wanted
                                         or wanted in item["text"].lower()):
            removed.append(item)
        else:
            keep.append(item)
    if removed:
        _timers[:] = keep
        _save()
    return removed


async def _run() -> None:
    """Checks the due times and speaks what is due."""
    while True:
        await asyncio.sleep(TICK_S)
        if not _timers or _announce is None:
            continue
        now = time.time()
        due = [t for t in _timers if t["due"] <= now]
        if not due:
            continue
        _timers[:] = [t for t in _timers if t["due"] > now]
        _save()
        for timer in due:
            try:
                await _announce(timer["device"], timer["text"])
            except Exception as exc:  # noqa: BLE001
                print(f"timer[{timer['device']}]: {exc}", flush=True)
            if _on_done is not None:
                try:
                    await _on_done(timer["device"])
                except Exception:  # noqa: BLE001 - the ring is cosmetic
                    pass


def start(announce, on_done=None) -> None:
    """Loads the stored timers and starts the background check.

    Args:
        announce: Coroutine ``(device, text)`` that speaks a text.
        on_done: Optional coroutine ``(device)`` called when one fired.
    """
    global _announce, _on_done, _task
    _announce = announce
    _on_done = on_done
    load()
    if _task is None or _task.done():
        _task = asyncio.create_task(_run())

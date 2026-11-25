"""Short-term conversation state, one session per device.

A session ends after a period of silence. Nothing is cut at a turn limit: when
the transcript grows too large the oldest part is summarised and dropped, so a
long conversation stays coherent without growing without bound.

The session is written to ``state/`` after every turn. The history used to live
in RAM only, so a restart of the service — a config change, a deploy, a crash —
ended the conversation without anyone asking for it.

Files:

    state/session-<device>.json   messages, running summary, timestamps
"""

import json
import os
import time
from pathlib import Path

SERVICE_DIR = Path(__file__).parent
STATE = SERVICE_DIR / "state"

IDLE_TIMEOUT_S = int(os.environ.get("SESSION_IDLE_MINUTES", "8")) * 60
MAX_CONTEXT_CHARS = 4000
KEEP_RECENT = 8

_sessions: dict[str, dict] = {}


def _path(device: str) -> Path:
    """Returns the state file of a device."""
    return STATE / f"session-{device}.json"


def _new() -> dict:
    """Creates an empty session dict."""
    return {"messages": [], "summary": "", "started": time.time(),
            "last": time.time(), "last_say": "", "said_at": 0.0}


def _load(device: str) -> dict | None:
    """Reads a session from disk.

    Args:
        device (str): Device id.

    Returns:
        dict | None: The stored session, or None when there is none or the file
        is unreadable.
    """
    try:
        data = json.loads(_path(device).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
        return None
    return {
        "messages": data["messages"],
        "summary": data.get("summary") or "",
        "started": float(data.get("started") or time.time()),
        "last": float(data.get("last") or time.time()),
        "last_say": data.get("last_say") or "",
        "said_at": float(data.get("said_at") or 0.0),
    }


def _save(device: str) -> None:
    """Writes the session of a device to disk atomically.

    Args:
        device (str): Device id.
    """
    session = _sessions.get(device)
    if session is None:
        return
    STATE.mkdir(exist_ok=True)
    path = _path(device)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(session, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _drop(device: str) -> None:
    """Deletes the state file of a device, ignoring a missing one."""
    try:
        _path(device).unlink()
    except FileNotFoundError:
        pass


def get(device: str) -> tuple[dict, dict | None]:
    """Returns the active session, starting one if needed.

    A stored session is picked up after a restart. It is dropped when it is
    older than the idle timeout, so the robot does not resume a conversation
    from yesterday as if nothing happened.

    Args:
        device (str): Device id.

    Returns:
        tuple: The active session and the expired one it replaced, if any.
    """
    now = time.time()
    current = _sessions.get(device)
    if current is None:
        current = _load(device)
        if current is not None:
            _sessions[device] = current

    expired = None
    if current and now - current["last"] > IDLE_TIMEOUT_S:
        expired = current
        _sessions.pop(device, None)
        _drop(device)
        current = None

    if current is None:
        current = _new()
        _sessions[device] = current
    current["last"] = now
    return current, expired


def reset(device: str) -> None:
    """Drops the session of a device, in memory and on disk.

    Used to end a conversation on purpose: a test turn, a wrong reply the child
    should not carry into the next question.

    Args:
        device (str): Device id.
    """
    _sessions.pop(device, None)
    _drop(device)


def add(device: str, user_text: str, reply: str, tool_note: str = "") -> None:
    """Appends one exchange to the session and writes it to disk.

    Args:
        device (str): Device id.
        user_text (str): What the child said.
        reply (str): What the robot answered.
        tool_note (str): The tools used in this turn, one per call. It is stored
            as its own assistant message because the model has to see what it
            did: the spoken text was the only record before, so anything done
            silently was invisible next turn.
    """
    session = _sessions[device]
    session["messages"].append({"role": "user", "content": user_text})
    session["messages"].append({"role": "assistant", "content": reply})
    if tool_note:
        session["messages"].append({"role": "assistant",
                                    "content": f"[Werkzeug: {tool_note}]"})
    session["last"] = time.time()
    session["last_reply_at"] = time.time()
    _save(device)


def last_reply_at(device: str) -> float:
    """Returns when the robot last answered, 0 if it never did.

    Args:
        device (str): Device id.

    Returns:
        float: Unix timestamp.
    """
    session = _sessions.get(device)
    return session.get("last_reply_at", 0.0) if session else 0.0


def add_announcement(device: str, text: str) -> None:
    """Adds something the robot said on its own to the conversation.

    An announcement is not a reply to the child, but without it in the history a
    "ja, verstanden" a second later has no referent and the model invents one.

    Args:
        device (str): Device id.
        text (str): The spoken announcement.
    """
    session = _sessions.get(device)
    if session is None or not text.strip():
        return
    session["messages"].append({"role": "assistant", "content": text.strip()})
    session["last"] = time.time()
    _save(device)


def history(device: str) -> list[dict]:
    """Returns the message list to send as history."""
    return _sessions[device]["messages"]


def summary(device: str) -> str:
    """Returns the running summary of the dropped part of the conversation."""
    return _sessions[device]["summary"]


def set_summary(device: str, text: str) -> None:
    """Replaces the running summary and writes it to disk."""
    _sessions[device]["summary"] = text
    _save(device)


def char_count(device: str) -> int:
    """Returns the total character count of the retained messages."""
    return sum(len(m["content"]) for m in _sessions[device]["messages"])


def over_budget(device: str) -> bool:
    """Tells whether the session should be compressed before the next call.

    Only when there is something to drop. A single very long exchange is kept:
    summarising the message the child just said would lose the context the
    answer needs.

    Args:
        device (str): Device id.

    Returns:
        bool: True when the session is long and old messages can be dropped.
    """
    if len(_sessions[device]["messages"]) <= KEEP_RECENT:
        return False
    return char_count(device) > MAX_CONTEXT_CHARS


def take_oldest(device: str) -> list[dict]:
    """Removes and returns all but the most recent messages.

    Args:
        device (str): Device id.

    Returns:
        list[dict]: The messages that were dropped from the session.
    """
    messages = _sessions[device]["messages"]
    if len(messages) <= KEEP_RECENT:
        return []
    dropped = messages[:-KEEP_RECENT]
    _sessions[device]["messages"] = messages[-KEEP_RECENT:]
    _save(device)
    return dropped

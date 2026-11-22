"""Reviews a stretch of conversations: turns, tool calls, and likely lies.

Run on the Pi from the service directory::

    python analyse.py            # last 40 turns of today
    python analyse.py 60         # last 60 turns
    python analyse.py 40 2026-11-22

This looks at the device, not at the child: failures, latencies, tool calls and
answers that claim something no tool confirmed. It does read the transcripts,
because a review without them cannot tell a broken turn from a grumpy one.
"""

import json
import sys
from datetime import datetime
from pathlib import Path

TURNS = Path("logs/turns-2026-11-22.jsonl")
ACTIONS = Path("logs/actions-2026-11-22.jsonl")

CLAIMS = (
    "ist an", "ist aus", "sind an", "sind aus", "leuchtet", "brennt",
    "gelöscht", "geloescht", "gestellt", "eingestellt", "erledigt",
    "hab ich gemacht", "steht auf", "ist weg",
)
TOOLS = ("set_room_light", "set_light", "set_timer", "set_reminder",
         "delete_reminder", "set_light")


def read(path: Path) -> list[dict]:
    """Reads a JSONL file."""
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out


def stamp(record: dict) -> datetime:
    """Parses the timestamp of a record."""
    return datetime.strptime(record["ts"], "%Y-%m-%dT%H:%M:%S")


def main() -> None:
    """Prints a compact review."""
    global TURNS, ACTIONS
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    if len(sys.argv) > 2:
        TURNS = Path(f"logs/turns-{sys.argv[2]}.jsonl")
        ACTIONS = Path(f"logs/actions-{sys.argv[2]}.jsonl")
    turns = read(TURNS)[-count:]
    actions = read(ACTIONS)
    if not turns:
        print("keine Turns")
        return

    start = stamp(turns[0])
    same_window = [a for a in actions if stamp(a) >= start]
    action_times = [stamp(a) for a in same_window]

    print(f"{len(turns)} Turns, {len(same_window)} Werkzeugaufrufe, "
          f"von {start:%H:%M} bis {stamp(turns[-1]):%H:%M}")

    tools_used: dict[str, int] = {}
    for action in same_window:
        tools_used[action["tool"]] = tools_used.get(action["tool"], 0) + 1
    print("Werkzeuge:", ", ".join(f"{k} {v}x" for k, v in sorted(tools_used.items())))

    import statistics
    stt = [t.get("stt_s") for t in turns if isinstance(t.get("stt_s"), (int, float))]
    first = [t.get("llm_s") for t in turns if isinstance(t.get("llm_s"), (int, float))]
    lengths = [len(t.get("reply") or "") for t in turns]
    if stt:
        print(f"STT median {statistics.median(stt):.2f}s, "
              f"Modell median {statistics.median(first):.2f}s, "
              f"Antwort median {statistics.median(lengths):.0f} Zeichen")

    suspicious = 0
    for turn in turns:
        when = stamp(turn)
        text = (turn.get("transcript") or "").strip()
        reply = (turn.get("reply") or "").strip()
        # The turn is logged when its audio ends, the tool call happens a few
        # seconds earlier in the same turn.
        delta = (when - action_times[0]).total_seconds() if action_times else 0
        near = [t for t in action_times if -15 <= (t - when).total_seconds() <= 3]
        claims = any(word in reply.lower() for word in CLAIMS)
        marker = ""
        if claims and not near:
            marker = "  <-- behauptet Aktion ohne Werkzeug"
            suspicious += 1
        print(f"\n{when:%H:%M:%S} {text}")
        print(f"          -> {reply[:150]}{marker}")

    print(f"\nverdaechtig: {suspicious}")


if __name__ == "__main__":
    main()

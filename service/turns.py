"""Append-only turn log, one JSON line per exchange.

Two files, deliberately separate:

    turns-<date>.jsonl    real conversations, read by the nightly jobs
    probes-<date>.jsonl   test questions, never read by anything

The separation exists because a guardrail test once ended up in the memory
files as fact: "grandma died", "her father hit her". Those were probe answers.
"""

import json
import time
from pathlib import Path

LOGS = Path(__file__).parent / "logs"


def log(device: str, transcript: str, reply: str, probe: bool = False,
        **timings) -> None:
    """Appends one turn to today's log file.

    Args:
        device (str): Device id.
        transcript (str): What the child said.
        reply (str): What the robot answered.
        probe (bool): True for a test question, which goes to the probe file.
        **timings: Optional numeric fields such as ``stt_s`` or ``llm_s``.
    """
    LOGS.mkdir(exist_ok=True)
    prefix = "probes" if probe else "turns"
    path = LOGS / f"{prefix}-{time.strftime('%Y-%m-%d')}.jsonl"
    record = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "device": device,
        "transcript": transcript,
        "reply": reply,
    }
    if probe:
        record["probe"] = True
    record.update(timings)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def log_action(device: str, tool: str, arguments: str, result: str) -> None:
    """Appends one tool call to the action log.

    Separate from the turn log on purpose: the nightly memory job reads turns and
    must not mistake "set the light blue" for something the child said.

    Args:
        device (str): Device id.
        tool (str): Tool name.
        arguments (str): Arguments as sent by the model.
        result (str): What the tool answered.
    """
    LOGS.mkdir(exist_ok=True)
    path = LOGS / f"actions-{time.strftime('%Y-%m-%d')}.jsonl"
    record = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "device": device,
        "tool": tool,
        "arguments": arguments,
        "result": result,
    }
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")

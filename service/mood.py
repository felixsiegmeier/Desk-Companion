"""A colour of its own, now and then: rarity is a budget, not a wish.

The robot may underline a sentence with a colour on its own strip - sky blue for
the weather, sun yellow for the sun. The child asked for exactly that: the
*possibility* always there, used only occasionally.

The division of labour is the point:

- the model picks the **colour**, because only it knows what the sentence is
  about. It puts it in the emotion tag it writes anyway: ``[freude:himmelblau]``.
- this module picks the **moment**. A model cannot count turns, and asking it
  for a decorative action at a chosen moment failed in every shape that was
  tried; here it only has to name a colour it wanted anyway.
- so the service allows a colour on some answers and ignores it on the rest.
  The tag is invisible either way, and the model is told not to speak about a
  colour unless the answer asks for it - so a dropped colour cannot become a
  claim that is not true.

The rules are cheap: a conversation has to run :data:`MIN_TURNS` turns before
the first chance, the next chance is at least :data:`COOLDOWN_S` seconds and
:data:`MIN_TURNS` turns later, and then a coin decides.

The pacing counts *chances*, not colours: a coin that came up no still keeps
the next one away, otherwise the gesture would be guaranteed in every session
instead of rare.

State is per device: the turns of the running conversation, the time of the
last turn and the turn and time of the last chance. A pause longer than
:data:`SESSION_GAP_S` ends the conversation, so the next one starts its own
count instead of inheriting a stale one.
"""

from __future__ import annotations

import json
import random
import time
from pathlib import Path

import mqtt

STATE = Path(__file__).parent / "state"
FILE = STATE / "mood.json"

MIN_TURNS = 4        # a conversation runs this long before the first chance
COOLDOWN_S = 420     # and this long between two chances
CHANCE = 0.5         # then a coin; the same beat every time would be a ritual
SESSION_GAP_S = 300  # a pause this long starts a new conversation
SECONDS = 25         # how long the colour stands; a gesture, not a lamp

# The colours a child can name, without the two whites: an accent, not a lamp.
# Built from the table so a new colour needs no second edit.
NAMES = ", ".join(name for name in mqtt.COLOURS if "weiss" not in name)

# Appended to the system prompt for the one answer that may carry a colour. It
# says what it is and where the colour goes; the model picks the word, so the
# colour can match the sentence instead of a dice roll.
NOTE = (
    "# Farbige Antwort (nicht vorlesen)\n"
    "Diese Zeilen sind eine Anweisung, kein Gespraechsteil. Diese Antwort hat "
    "zwei Teile. Erstens die Antwort auf das, was das Kind gesagt hat. "
    "Zweitens, als letzter Satz, ein halber Satz zu einer Farbe, die zu deiner "
    "Aussage passt - beim Wetter ein Himmelblau, bei der Sonne ein Sonnengelb. "
    "Dieselbe Farbe haengst du an deine Stimmungszeile, zum Beispiel "
    "[neugierig:himmelblau] oder [freude:sonnengelb]; bildhafte Woerter wie "
    f"himmelblau sind in Ordnung, sonst {NAMES}. Beispiel fuer den letzten "
    "Satz: 'Ich hab mir mal himmelblau gemacht.' Nimm im Satz genau das Wort, "
    "das auch in der Stimmungszeile steht. Nur wenn das Kind traurig ist "
    "oder es um etwas Ernstes geht, laesst du beides."
)

_machines: dict[str, dict] = {}


def load() -> None:
    """Reads the stored counters."""
    global _machines
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    _machines = data if isinstance(data, dict) else {}


def _save() -> None:
    """Writes the counters atomically."""
    STATE.mkdir(exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_machines), encoding="utf-8")
    tmp.replace(FILE)


def _machine(device: str) -> dict:
    """Returns the mutable counter block of a device.

    A fresh device starts past the cooldown, so its first conversation is
    governed by the turn count alone.

    Args:
        device (str): Device id.

    Returns:
        dict: The stored block, created empty when none exists yet.
    """
    return _machines.setdefault(device, {
        "turns": 0,
        "last_ts": 0.0,
        "last_chance_turn": 0,
        "last_chance_ts": time.time() - COOLDOWN_S,
    })


def begin_turn(device: str) -> bool:
    """Counts one turn and tells whether a colour is allowed this time.

    Call once per real turn, before the answer is requested. Every call counts,
    whether or not the window opens. The pacing is spent by the *chance*, not
    by the colour that comes back, so a conversation never gets asked twice on
    the same beat.

    Args:
        device (str): Device id.

    Returns:
        bool: True when a colour may be honoured in this answer.
    """
    now = time.time()
    data = _machine(device)
    if now - float(data.get("last_ts", 0.0)) > SESSION_GAP_S:
        data["turns"] = 0
        data["last_chance_turn"] = 0
    turns = int(data.get("turns", 0)) + 1
    data["turns"] = turns
    data["last_ts"] = now

    allowed = False
    if (turns >= MIN_TURNS
            and turns - int(data.get("last_chance_turn", 0)) >= MIN_TURNS
            and now - float(data.get("last_chance_ts", 0.0)) >= COOLDOWN_S):
        data["last_chance_turn"] = turns
        data["last_chance_ts"] = now
        allowed = random.random() < CHANCE
    _save()
    return allowed

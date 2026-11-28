"""Turns a streamed model answer into sentences and audio.

The model answers in plain text and starts with an emotion tag on its own line::

    [freude]
    Na gut, wenn's sein muss. Ich mag Regen eigentlich.

The tag is read before the first byte of the response is sent, so the device can
set its face from the ``X-Emotion`` header while the audio is still being made.
The text itself stays plain: no JSON to parse, nothing that can break the turn.

One Edge TTS request per sentence, fed through sox. A single request for the
whole reply would delay the first sound until the last sentence exists;
per sentence the first sound arrives as soon as the first sentence is written.
Small sentences are joined with the next one because each request costs about a
second of startup, which would otherwise leave a hole.

Tools are called in the same stream. The text before a call is spoken first, so
"Moment, ich schau nach" is audible while the lookup runs, and the answer after
the tool result continues the same spoken reply.
"""

import asyncio
import json
import os
import re
import time
from typing import AsyncIterator

import edge_tts

import home
import knowledge
import llm
import mqtt
import night
import volume
import reminders
import timers
import weather
import turns

SAMPLE_RATE = 22050
TTS_RATE = os.environ.get("TTS_RATE", "+10%")
SOX = "/usr/bin/sox"

# Must match ui::Emotion in the firmware, except "unklar": it is service-only,
# a signal for the patience counter, and the firmware falls back to neutral,
# which is the face it should wear anyway.
EMOTIONS = (
    "neutral",
    "freude",
    "neugierig",
    "ueberrascht",
    "nachdenklich",
    "traurig",
    "frech",
    "unklar",
)

TOOLS = [{
    "type": "function",
    "function": {
        "name": "set_light",
        "description": (
            "Stellt Farbe und Helligkeit der LED-Leiste unter dem Gesicht ein. "
            "Nur benutzen, wenn das Kind Licht, Farbe oder Helligkeit erwaehnt."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "colors": {
                    "type": "array",
                    "items": {"type": "string", "enum": sorted(mqtt.COLOURS)},
                    "minItems": 1,
                    "maxItems": mqtt.MAX_COLOURS,
                    "description": (
                        "Eine bis drei Farben. Bei mehreren wird die Leiste "
                        "gleichmaessig aufgeteilt, die erste Farbe links."
                    ),
                },
                "level": {
                    "type": "number",
                    "description": (
                        "Helligkeit von 0 bis 1; ohne Angabe volle Helligkeit"
                    ),
                },
                "seconds": {
                    "type": "integer",
                    "description": (
                        "Wie lange die Farbe bleibt, in Sekunden, hoechstens "
                        f"{mqtt.MAX_SECONDS}"
                    ),
                },
            },
            "required": ["colors"],
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "night_mode",
        "description": (
            "Schaltet den Nachtmodus ein oder aus. Im Nachtmodus ist das "
            "Gesicht nur noch dunkel zu sehen und die LED-Leiste aus - ausser "
            "es brennt gerade ein Nachtlicht. Nur benutzen, wenn das Kind gute "
            "Nacht sagt, schlafen geht oder ausdruecklich den Nachtmodus will."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "on": {
                    "type": "boolean",
                    "description": "true fuer Nachtmodus an, false fuer aus",
                },
            },
            "required": ["on"],
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "night_light",
        "description": (
            "Macht aus der LED-Leiste ein dimmes Nachtlicht in der zuletzt "
            "gewaehlten Farbe, ohne Farbe warmweiss, und schaltet den "
            "Nachtmodus ein, damit das Gesicht dunkel wird. Nur wenn das Kind "
            "ein Nachtlicht oder eine Nachtlampe will, nicht bei normalen "
            "Farbwuenschen."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "minutes": {
                    "type": "integer",
                    "description": "Wie lange das Licht bleibt, 1 bis 120",
                },
            },
            "required": [],
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "set_volume",
        "description": (
            "Macht den Roboter lauter oder leiser. Nur wenn das Kind die "
            "Lautstaerke erwaehnt, nicht bei normalen Antworten."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "direction": {
                    "type": "string",
                    "enum": ["lauter", "leiser"],
                    "description": "Richtung der Aenderung",
                },
            },
            "required": ["direction"],
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "set_timer",
        "description": (
            "Stellt einen Timer, der nach einer Wartezeit etwas sagt, zum "
            "Beispiel 'in zehn Minuten ans Essen erinnern'. Der Timer laeuft "
            "auf dem Display ab. Immer nur benutzen, wenn das Kind eine "
            "Wartezeit oder einen Wecker will."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "seconds": {
                    "type": "integer",
                    "description": "Wartezeit in Sekunden, zum Beispiel 600",
                },
                "text": {
                    "type": "string",
                    "description": "Was dann gesagt werden soll, ein kurzer Satz",
                },
            },
            "required": ["seconds", "text"],
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "delete_timer",
        "description": (
            "Loescht einen laufenden Timer, zum Beispiel wenn das Kind sagt "
            "'loesch den Timer' oder 'stopp ihn'. Ohne which werden alle Timer "
            "dieses Geraets geloescht."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "which": {
                    "type": "string",
                    "description": (
                        "Ein Wort aus dem Text des Timers, damit nur dieser "
                        "geloescht wird; leer loescht alle."
                    ),
                },
            },
            "required": [],
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "set_reminder",
        "description": (
            "Legt einen Wecker oder eine Erinnerung fuer eine Uhrzeit an, zum "
            "Beispiel 'morgen um acht ans Fruehstueck'. Bleibt gespeichert, bis "
            "sie ausloest oder geloescht wird. Fuer 'in zehn Minuten' nimm "
            "set_timer."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "at": {
                    "type": "string",
                    "description": "Uhrzeit als HH:MM, zum Beispiel 08:00",
                },
                "day": {
                    "type": "string",
                    "enum": ["heute", "morgen"],
                    "description": "Tag; Standard heute",
                },
                "seconds": {
                    "type": "integer",
                    "description": (
                        "Alternative zur Uhrzeit: Wartezeit in Sekunden, fuer "
                        "'in zwei Stunden'. Nicht mit at zusammen benutzen."
                    ),
                },
                "text": {
                    "type": "string",
                    "description": (
                        "Was dann gesagt werden soll, ein kurzer Satz mit dem, "
                        "woran erinnert wird, nicht nur ein Stichwort. Also "
                        "'die Brotdose auspacken' statt 'Brotdose'."
                    ),
                },
            },
            "required": ["text"],
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "list_reminders",
        "description": (
            "Nennt alles, was ansteht: die laufenden Timer mit ihrer Restzeit, "
            "die gespeicherten Erinnerungen und Wecker. Benutzen, wenn das Kind "
            "fragt, was ansteht, ob ein Timer laeuft oder was der gruene Punkt "
            "bedeutet."
        ),
        "parameters": {"type": "object", "properties": {}},
    },
}, {
    "type": "function",
    "function": {
        "name": "delete_reminder",
        "description": (
            "Loescht eine Erinnerung, zum Beispiel 'die um acht' oder 'das "
            "Fruehstueck'. Ohne Angabe werden alle geloescht. Wenn das Kind "
            "loeschen sagt, loesche direkt: rufe das Werkzeug auf und liste "
            "nicht erst auf."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "which": {
                    "type": "string",
                    "description": (
                        "Uhrzeit wie 08:00 oder ein Wort aus dem Text. Leer "
                        "loescht alle."
                    ),
                },
            },
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": (
            "Sagt das Wetter am Wohnort, oder in einem genannten Ort in "
            "Deutschland. Nur benutzen, wenn das Kind nach Wetter, Regen, "
            "Schnee oder Temperatur draussen fragt."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "when": {
                    "type": "string",
                    "enum": ["heute", "morgen"],
                    "description": "Tag der Vorhersage",
                },
                "place": {
                    "type": "string",
                    "description": (
                        "Ortsname in Deutschland, nur wenn das Kind nach einem "
                        "anderen Ort fragt, zum Beispiel 'Berlin'. Leer lassen "
                        "fuer den Wohnort."
                    ),
                },
            },
            "required": ["when"],
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "look_up",
        "description": (
            "Schlaegt ein Thema in einem Lexikon nach. Nur fuer Sachfragen "
            "ueber die Welt ('was ist ein Vulkan', 'wer war Einstein'). Nicht "
            "fuer Fragen ueber die Familie und nicht fuer das Wetter."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "topic": {
                    "type": "string",
                    "description": (
                        "Ein Stichwort wie in einem Lexikon: 'Vulkan', "
                        "'Juri Gagarin', 'Regenbogen'. Keine ganze Frage und "
                        "keine Aufzaehlung von Begriffen."
                    ),
                },
            },
            "required": ["topic"],
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "room_climate",
        "description": (
            "Nennt Temperatur und Luftfeuchte eines Zimmers. Der Sensor meldet "
            "nur alle halbe Stunde, deshalb kann der Wert alt sein. Nur "
            "benutzen, wenn das Kind nach Waerme, Kaelte oder dem Zimmer fragt."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "room": {
                    "type": "string",
                    "description": "Zimmer, zum Beispiel Kinderzimmer",
                },
            },
            "required": ["room"],
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "set_room_light",
        "description": (
            "Schaltet Licht an, aus oder dimmt es. Zimmer: Wohnzimmer, Kueche, "
            "Flur, Garage, Schlafzimmer. Einzelne Lampen: 'Deckenlampe "
            "Wohnzimmer' (das sind zwei Birnen, die zusammen gehoeren), "
            "'Esstischlampe', 'Ledstreifen', 'Schranklicht Kueche', "
            "'Schranklicht Schlafzimmer'. 'Kueche' schaltet Deckenlampe, "
            "LED-Streifen und Schranklicht zusammen. Kinderzimmer hat kein "
            "erreichbares Licht. Dimmen: 'heller' oder 'voll' heisst "
            "brightness 100, 'dunkler' 20 bis 30; ohne brightness bleibt die "
            "bisherige Helligkeit. Immer nur auf ausdruecklichen Wunsch benutzen."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "room": {
                    "type": "string",
                    "description": (
                        "Zimmer oder Lampe, zum Beispiel 'Wohnzimmer', "
                        "'Deckenlampe Wohnzimmer' oder 'Esstischlampe'. Im "
                        "Zweifel nimm das Zimmer."
                    ),
                },
                "brightness": {
                    "type": "integer",
                    "description": (
                        "Helligkeit in Prozent, 1 bis 100. Nur wenn das Kind "
                        "dimmen oder eine bestimmte Helligkeit will."
                    ),
                },
                "on": {
                    "type": "boolean",
                    "description": "true zum Anschalten, false zum Ausschalten",
                },
                "colour": {
                    "type": "string",
                    "description": (
                        "Optional fuer das Kinderzimmer: Farbe als r,g,b, "
                        "zum Beispiel 255,140,0"
                    ),
                },
            },
            "required": ["room", "on"],
        },
    },
}]

ABORT_TAG = "abbruch"

# A child saying "that was not for you" or "stop" is not a conversation turn.
# The patterns stay narrow: a false abort is worse than an extra answer.
_ABORT_NOT_FOR_ME = re.compile(
    r"\b(?:ging|war|ist)\s+(?:gerade\s+)?nicht\s+(?:an|fuer|für)\s+dich\b",
    re.IGNORECASE,
)
_ABORT_REQUEST = re.compile(
    r"\b(?:abbrechen|abbruch|abruch|brich\s+ab|brech\s+ab)\b"
    r"|\b(?:sei\s+still|sei\s+ruhig|sei\s+leise)\b"
    r"|\b(?:hoer|hör)\s+auf\b"
    r"|\b(?:stop|stopp)\b"
    r"|\bignorier(?:e)?\s+das\b",
    re.IGNORECASE,
)
_ABORT_SCHALTE = re.compile(
    r"\bschalt(?:e)?\s+(?:(?:mal|bitte|doch|jetzt)\s+)*ab\b",
    re.IGNORECASE,
)
_LIGHT_WORDS = (
    "licht", "lampe", "leuchte", "led", "streifen", "wohnzimmer", "kueche",
    "küche", "flur", "garage", "schlafzimmer", "kinderzimmer", "esstisch",
    "deckenlampe", "schranklicht", "nachtlicht",
)


def is_abort_request(text: str) -> bool:
    """Tells whether the child explicitly asked to cancel the turn.

    Covers the case the model kept missing: the speech was not for the robot, or
    the robot should stop. "Schalte ab" aborts; "schalte das Licht ab" stays a
    light command.

    Args:
        text (str): What the child said.

    Returns:
        bool: True when the turn should end silently.
    """
    lowered = (text or "").lower()
    if _ABORT_NOT_FOR_ME.search(lowered) or _ABORT_REQUEST.search(lowered):
        return True
    if _ABORT_SCHALTE.search(lowered):
        return not any(word in lowered for word in _LIGHT_WORDS)
    return False


SENTENCE_END = ".!?…"
MIN_SENTENCE = 28   # below this, merge with the next sentence
MAX_SENTENCE = 220  # no punctuation for this long: cut at a comma or space
MAX_TAG = 24        # a tag longer than this is not a tag
MAX_ROUNDS = 2      # one tool round; a second would just add latency
# The persona asks for at most 240 characters (500 for a story); that is what
# keeps answers brief. This cap is only the safety net, and it has to sit
# clearly *above* the persona's ask: a token is worth far fewer characters than
# it looks in German, so 140 tokens ran out near the persona's own 240-char
# line and cut the model off mid-word. Eleven logged answers ended in a half
# word ("... kommun", "... gar n"); all of them were long ones.
# A tool call counts as output too: with 90 tokens the JSON was cut off mid
# field, which looked like the model refusing to set a timer.
MAX_ANSWER_TOKENS = 240
# A story or an explanation may run longer; the persona allows 500 characters
# there, so this net goes well above it.
LONG_ANSWER_TOKENS = 500
LONG_HINTS = ("erzaehl", "erzähl", "geschichte", "erklar", "erklär", "warum",
              "erzaehlung", "marchen", "märchen")

_PAUSE_MS = {".": 220, "!": 260, "?": 380, "…": 320, ",": 100}
_DEFAULT_PAUSE_MS = 300

# The model likes to bracket a mood in the middle or at the end of a reply as
# well. Anything in brackets up to this length is protocol and never spoken.
_TAG = re.compile(r"\[[^\]]{1,24}\]")


# A child giving an order, not asking a question. Only these turns force a tool
# call; everything else stays a conversation.
ORDER_HINTS = (
    "mach ", "machst ", "schalte", "schalt ", "dreh ", "drehe", "dimme",
    "loesche", "lösche", "erinnere", "wecker", "timer", "stell ",
)


LIGHT_COLOURS = (
    "rot", "blau", "grün", "gruen", "gelb", "orange", "lila", "violett",
    "pink", "rosa", "weiß", "weiss", "farb", "leiste",
)
LIGHT_ACTIONS = (
    "mach", "zeig", "umkehr", "tausch", "stell", "schalt", "dreh", "wechsel",
    "änder", "aender", "ändere", "nimm", "kannst du", "kannst du mir",
    "angekommen", "nicht richtig", "immer noch",
)

# Matching on the whole word, not anywhere inside it. "mach" inside "gemacht"
# turned the question "hast du das eben gemacht?" into a light order and made
# the model re-issue the command instead of answering; "rot" inside "Brot" is
# the same trap.
_ORDER_WORDS = re.compile(
    r"\b(" + "|".join(re.escape(word.strip()) for word in LIGHT_ACTIONS) + r")")
_COLOUR_WORDS = re.compile(
    r"\b(" + "|".join(re.escape(word.strip()) for word in LIGHT_COLOURS) + r")")


def forced_tool(question: str) -> str:
    """Tells which tool a turn must call, or an empty string.

    The model sometimes answers "done" in prose without calling anything. For
    orders that is a lie the child notices, so the call is enforced. Colour
    requests were missed: "machen", "zeigen" and "tauschen" did not match the
    order hints, so the strip was never changed.

    Args:
        question (str): What the child said.

    Returns:
        str: ``set_light`` for a light order, ``""`` when no call is required.
    """
    lowered = " " + question.lower().strip() + " "
    if _COLOUR_WORDS.search(lowered) and _ORDER_WORDS.search(lowered):
        return "set_light"
    return "required" if any(hint in lowered for hint in ORDER_HINTS) else ""


def wants_tool(question: str) -> bool:
    """Tells whether a turn is an order that needs a tool.

    Args:
        question (str): What the child said.

    Returns:
        bool: True when a tool call should be required.
    """
    return bool(forced_tool(question))


def answer_tokens(question: str) -> int:
    """Picks the answer length for a question.

    Args:
        question (str): What the child asked, already transcribed.

    Returns:
        int: Token budget for the answer.
    """
    lowered = question.lower()
    return LONG_ANSWER_TOKENS if any(hint in lowered for hint in LONG_HINTS) \
        else MAX_ANSWER_TOKENS


def strip_tags(text: str) -> str:
    """Removes bracketed tags anywhere in a text.

    Args:
        text (str): Model output, possibly with ``[grummel]`` in it.

    Returns:
        str: The text without tags and without doubled spaces.
    """
    cleaned = _TAG.sub(" ", text)
    return " ".join(cleaned.split())


def pause_ms(text: str) -> int:
    """Returns the pause after a sentence, from its last character.

    Args:
        text (str): The spoken sentence.

    Returns:
        int: Silence in milliseconds.
    """
    stripped = text.rstrip().rstrip('"»“')
    return _PAUSE_MS.get(stripped[-1:], _DEFAULT_PAUSE_MS)


def silence(ms: int) -> bytes:
    """Returns silence as 16-bit mono PCM.

    Args:
        ms (int): Length in milliseconds.

    Returns:
        bytes: Zeroed PCM at ``SAMPLE_RATE``.
    """
    return bytes(int(SAMPLE_RATE * ms / 1000) * 2)


def sentence_end(buffer: str) -> int:
    """Finds the first place where the buffer holds a complete sentence.

    Args:
        buffer (str): Text read so far.

    Returns:
        int: Index just past the sentence end, or 0 if the buffer must grow.
    """
    for index, char in enumerate(buffer):
        if char in SENTENCE_END and index + 1 >= MIN_SENTENCE:
            return index + 1
    if len(buffer) >= MAX_SENTENCE:
        for mark in (", ", " "):
            cut = buffer.rfind(mark, 0, MAX_SENTENCE)
            if cut > 0:
                return cut + 1
    return 0


# The character each device speaks with, so a reminder sounds like the robot
# and not like a calendar. Only the wording; the facts stay in the note.
# Per-device tone comes from ``REMINDER_VOICES`` in the environment (JSON,
# id -> tone), the repository names no one.
DEFAULT_REMINDER_VOICE = "freundlich und klar"


def reminder_voice(device: str) -> str:
    """Returns the reminder tone for a device.

    Args:
        device (str): Device id.

    Returns:
        str: The configured tone, or a neutral fallback.
    """
    raw = os.environ.get("REMINDER_VOICES", "").strip()
    if raw:
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if isinstance(data, dict) and device in data:
            return str(data[device])
    return DEFAULT_REMINDER_VOICE

REMINDER_PROMPT = """Ein Familienroboter sagt einem Kind gerade eine Erinnerung an.

Vorgabe fuer den Ton: {voice}.

Regeln:
- Ein bis zwei kurze Saetze, gesprochen, wie zu einem Kind.
- Nur der Inhalt der Erinnerung. Erfinde nichts dazu: nicht, dass jemand wartet,
  keine Orte, keine Namen, keine Gegenstaende, die nicht in der Notiz stehen.
- Nenne keinen Zeitpunkt und keine Tageszeit: kein "heute", kein "morgen",
  kein "jetzt", keine Uhrzeit. Die Ansage kommt genau rechtzeitig, mehr braucht
  es nicht.
- Die Notiz ist nur ein Stichwort. Formuliere sie aus, lies sie nicht woertlich
  vor.
- Sprich das Kind hoechstens einmal mit Namen an, nicht in jeder Ansage.
- Kein Grummeln ansagen, keine Aufzaehlung, keine Sternchen, keine Emoticons,
  keine Anfuehrungszeichen, keine Rueckfrage am Ende.
- Nichts ueber dich, deinen Koerper oder deine Technik.
- Ausgabe: nur die Ansage."""


async def reminder_spoken(device: str, text: str) -> str:
    """Turns a reminder note into a spoken sentence in the robot's voice.

    Called when the reminder is created, not when it fires: the request is
    still in view then. "14:20 die Brotdose auspacken" stays an instruction to
    unpack, where the bare word "Brotdose" would later be guessed at.

    Args:
        device (str): Device id, also the child's name.
        text (str): The note, a keyword or a short sentence.

    Returns:
        str: One or two sentences, or "" when the model gave nothing.
    """
    system = REMINDER_PROMPT.format(
        voice=reminder_voice(device))
    user = f"Kind: {device.title()}\nErinnerung: {text.strip()}"
    try:
        spoken = await llm.complete(system, user, max_tokens=120,
                                    temperature=0.7)
    except Exception as exc:  # noqa: BLE001
        print(f"reminder[{device}]: Sprache fehlgeschlagen: "
              f"{type(exc).__name__}: {exc}", flush=True)
        return ""
    return spoken.strip()


async def _set_reminder(device: str, text: str, clock: str, day: str,
                        seconds=None) -> str:
    """Creates a reminder for a wall-clock time or a delay.

    Args:
        device (str): Device id.
        text (str): What to say.
        clock (str): ``HH:MM``; empty when ``seconds`` is used.
        day (str): ``heute`` or ``morgen``.
        seconds: Optional delay in seconds instead of a clock time.

    Returns:
        str: Confirmation for the model.
    """
    if not text.strip():
        return "Kein Text fuer die Erinnerung angegeben."

    if not clock.strip() and seconds not in (None, ""):
        due = time.time() + max(60, int(seconds))
    else:
        try:
            hour, minute = (int(part)
                            for part in clock.replace(".", ":").split(":"))
        except ValueError:
            return "Die Uhrzeit war nicht lesbar."
        now = time.localtime()
        due = time.mktime((now.tm_year, now.tm_mon, now.tm_mday, hour, minute,
                           0, 0, 0, -1))
        if day.strip().lower() == "morgen" or due <= time.time():
            due += 86400
    reminder = reminders.add(device, text, due,
                             await reminder_spoken(device, text))
    stamp = time.strftime("%d.%m. um %H:%M", time.localtime(reminder["due"]))
    return f"Erinnerung fuer {stamp} gespeichert: '{reminder['text']}'."


def _load_arguments(raw: str) -> dict:
    """Parses tool arguments, repairing a stream that ended a character early.

    A dropped delta can cut the closing quote or brace; the call is still
    usable, so it is completed instead of failing the turn.

    Args:
        raw (str): Arguments as they arrived.

    Returns:
        dict: Parsed arguments.

    Raises:
        json.JSONDecodeError: If no repair works.
    """
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        for suffix in ('"}', '"}}', "}", "}}"):
            try:
                return json.loads(raw + suffix)
            except json.JSONDecodeError:
                continue
        raise


def _parse_rgb(value) -> tuple[int, int, int] | None:
    """Parses ``"255,140,0"`` into a colour triple.

    Args:
        value: The model's colour argument, any type.

    Returns:
        tuple[int, int, int] | None: The colour, or None when unusable.
    """
    if not value:
        return None
    try:
        red, green, blue = (int(part) for part in str(value).split(","))
    except ValueError:
        return None
    return (max(0, min(255, red)), max(0, min(255, green)),
            max(0, min(255, blue)))


def split_tag(text: str) -> tuple[str, str, str]:
    """Splits a leading emotion tag off a complete answer.

    Used by the endpoints that get the whole reply at once instead of a stream.

    Args:
        text (str): The model answer, possibly starting with ``[freude]`` or
            ``[freude:himmelblau]``.

    Returns:
        tuple: The emotion name, the optional colour from behind the colon
            (empty when the tag carries none), and the answer without the tag.
    """
    stripped = text.lstrip()
    if stripped.startswith("[") and "]" in stripped[:MAX_TAG + 1]:
        tag, _, rest = stripped.partition("]")
        emotion, colour = parse_tag(tag[1:])
        return emotion, colour, strip_tags(rest)
    return "neutral", "", strip_tags(text)


def parse_tag(body: str) -> tuple[str, str]:
    """Splits the inside of a tag into an emotion and an optional colour.

    A colour behind a colon is protocol too, never prose: the tag as a whole is
    stripped from the answer either way, so an invented word cannot be spoken.

    Args:
        body (str): Text between the brackets, for example ``freude:tuerkis``.

    Returns:
        tuple: The emotion name, ``neutral`` when unknown, and the colour word
            as the model wrote it, empty when there is none.
    """
    name, _, colour = body.partition(":")
    name = name.strip().lower()
    if name not in EMOTIONS:
        print(f"speech: unknown emotion '{name}'", flush=True)
        name = "neutral"
    return name, colour.strip().lower()


class Aborted(Exception):
    """Raised when the model decided the speech was not for it."""


async def read_tag(deltas) -> tuple[str, str, str]:
    """Reads the emotion tag from the start of a streamed answer.

    Stops as soon as the tag is known: the first characters decide, so a model
    that forgets the tag costs no waiting time.

    Args:
        deltas: Async iterator of model text pieces.

    Returns:
        tuple: The emotion name, the optional colour behind the colon (empty
            when there is none), and the text that follows the tag.
    """
    buffer = ""
    while True:
        stripped = buffer.lstrip()
        if stripped.startswith("["):
            if "]" in stripped:
                tag, _, rest = stripped.partition("]")
                body = tag[1:].strip().lower()
                if body == ABORT_TAG:
                    raise Aborted()
                name, colour = parse_tag(tag[1:])
                return name, colour, rest.strip()
            if len(stripped) > MAX_TAG:
                return "neutral", "", buffer
        elif stripped:
            return "neutral", "", buffer

        try:
            buffer += await deltas.__anext__()
        except StopAsyncIteration:
            return "neutral", "", buffer


async def execute(call: dict, device: str) -> str:
    """Runs one tool call and returns its result for the model.

    Args:
        call (dict): ``{"id", "name", "arguments"}`` from the stream.
        device (str): Device id, so the command reaches the right device.

    Returns:
        str: Short German result the model can use in its answer.
    """
    try:
        arguments = _load_arguments(call.get("arguments") or "{}")
    except json.JSONDecodeError:
        return "Fehler: die Argumente waren kein gueltiges JSON."

    name = call.get("name", "")
    if name == "set_room_light":
        brightness = arguments.get("brightness")
        return await home.switch_light(
            str(arguments.get("room", "")),
            bool(arguments.get("on", False)),
            int(brightness) if brightness not in (None, "") else None,
            _parse_rgb(arguments.get("colour")),
        )

    if name == "get_weather":
        return await weather.report(str(arguments.get("when", "heute")),
                                    str(arguments.get("place", "")))

    if name == "look_up":
        return await knowledge.look_up(str(arguments.get("topic", "")))

    if name == "room_climate":
        return home.climate(str(arguments.get("room", "")))

    if name == "set_reminder":
        return await _set_reminder(device, str(arguments.get("text", "")),
                                   str(arguments.get("at", "")),
                                   str(arguments.get("day", "heute")),
                                   arguments.get("seconds"))

    if name == "list_reminders":
        # One answer to "what is pending", and it has to include the running
        # timers: a child asked whether a timer was running while the ring was
        # on the screen, the model called this tool, heard "Es steht nichts an"
        # and told the child there was no timer.
        running = timers.pending(device)
        now = time.time()
        lines = [f"Timer laeuft, noch {max(0, int(item['due'] - now))} Sekunden: "
                 f"{item['text']}" for item in running]
        stored = reminders.for_device(device)
        lines += [f"{time.strftime('%d.%m. %H:%M', time.localtime(item['due']))}: "
                  f"{item['text']}" for item in stored]
        if not lines:
            return "Es steht nichts an, kein Timer und keine Erinnerung."
        return "Anstehend: " + "; ".join(lines)

    if name == "delete_reminder":
        gone = reminders.delete(device, str(arguments.get("which", "")))
        if not gone:
            return "Dazu habe ich nichts gefunden."
        return f"Geloescht: {len(gone)}."

    if name == "set_timer":
        text = str(arguments.get("text", ""))
        timer = timers.add(device, text, int(arguments.get("seconds", 60)))
        if not timer["text"]:
            return "Kein Text fuer den Timer angegeben."
        if timer["seconds"] < 120:
            when = f"{timer['seconds']} Sekunden"
        else:
            when = f"{timer['seconds'] / 60:.0f} Minuten"
        await mqtt.timer(device, timer["seconds"], timer["seconds"])
        return f"Timer gestellt: in {when} '{timer['text']}'."

    if name == "delete_timer":
        gone = timers.delete(device, str(arguments.get("which", "")))
        if not gone:
            return "Es laeuft kein solcher Timer."
        rest = timers.pending(device)
        if rest:
            left = max(0, int(rest[0]["due"] - time.time()))
            await mqtt.timer(device, left, rest[0]["seconds"])
        else:
            await mqtt.timer(device, 0, 1)
        return f"Geloescht: {len(gone)}."

    if name == "night_mode":
        wanted = bool(arguments.get("on", True))
        night.set_on(device, wanted)
        await mqtt.night(device, wanted)
        return "Nachtmodus an." if wanted else "Nachtmodus aus."

    if name == "night_light":
        night.set_on(device, True)
        await mqtt.night(device, True)
        return await mqtt.night_light(device, int(arguments.get("minutes", 15)))

    if name == "set_volume":
        louder = str(arguments.get("direction", "leiser")) == "lauter"
        level = volume.shift(device, 1 if louder else -1)
        await mqtt.volume(device, level)
        return f"Lautstaerke {level} von {volume.MAX_STEP}."

    if name == "set_light":
        colours = arguments.get("colors") or arguments.get("color") or ["weiss"]
        return await mqtt.set_light(
            device,
            colours,
            arguments.get("level", 1.0),
            arguments.get("seconds", 60),
        )
    return f"Unbekanntes Werkzeug: {name}."


class Spoken:
    """Streams one answer as PCM, sentence by sentence.

    Attributes:
        parts (list[str]): Every sentence that was sent to the voice.
    """

    def __init__(self, prefix: str, deltas, ledger: dict, messages: list[dict],
                 device: str, voice: str, pitch: str,
                 max_tokens: int = MAX_ANSWER_TOKENS,
                 intro: list[str] | None = None) -> None:
        """Stores the start of the answer and the open model stream.

        Args:
            prefix (str): Text already read from the stream, tag removed.
            deltas: Async iterator of model text pieces.
            ledger (dict): Collects the tool calls of this round.
            messages (list[dict]): The conversation, for a second round.
            device (str): Device id.
            voice (str): Edge voice name.
            pitch (str): Pitch offset such as ``+30Hz``.
            max_tokens (int): The answer budget, reused for the round after a
                tool call so both rounds share the same cap.
            intro (list[str] | None): Stored recordings to play before the
                answer.
        """
        self._prefix = prefix
        self._deltas = deltas
        self._ledger = ledger
        self._messages = messages
        self._device = device
        self._voice = voice
        self._pitch = pitch
        self._max_tokens = max_tokens
        self._intro = intro or []
        # Why the last model round stopped, for the log and the tail-drop.
        self._finish = ""
        self.parts: list[str] = []
        self.actions: list[str] = []

    @property
    def text(self) -> str:
        """Returns the answer as spoken so far."""
        return " ".join(part for part in self.parts if part)

    def _note_action(self, name: str, arguments: str, result: str) -> None:
        """Records one tool call for the conversation history.

        The session keeps only spoken text, so "hast du das eben gemacht?" was
        answered from the model's own old sentences - and anything it did
        silently was invisible. This note is what the model sees next turn.

        Args:
            name (str): Tool name.
            arguments (str): The JSON arguments as the model sent them.
            result (str): What the tool answered.
        """
        args = " ".join(arguments.split())
        answer = " ".join(result.split())
        if len(answer) > 70:
            answer = answer[:69] + "…"
        self.actions.append(f"{name}({args}) -> {answer}")

    @property
    def usage(self) -> dict:
        """Returns the token usage of the last model round, if reported."""
        return dict(self._ledger.get("usage") or {})

    @property
    def finish_reason(self) -> str:
        """Returns why the last model round stopped, or an empty string.

        ``"length"`` means the model was cut off by its token cap. The caller
        logs it, and ``_sentences`` uses it to drop the cut-off tail.
        """
        return self._finish

    async def _sentences(self, prefix: str, deltas,
                         ledger: dict) -> AsyncIterator[str]:
        """Yields complete sentences as the model writes them.

        The tail left when the stream ends is spoken too - unless the model was
        cut off by its token cap (``finish_reason == "length"``). Then that tail
        is half a word; it is dropped instead of spoken, because a chopped-off
        word sounds like a broken device and the meaning is lost anyway.

        Args:
            prefix (str): Text already read from the stream, tag removed.
            deltas: Async iterator of model text pieces.
            ledger (dict): Carries the stream's ``finish_reason``.

        Yields:
            str: One complete sentence at a time.
        """
        buffer = prefix
        while True:
            cut = sentence_end(buffer)
            if cut:
                text = strip_tags(buffer[:cut])
                buffer = buffer[cut:]
                if text:
                    yield text
                continue
            try:
                buffer += await deltas.__anext__()
            except StopAsyncIteration:
                break
        rest = strip_tags(buffer)
        if rest and ledger.get("finish_reason") != "length":
            yield rest

    async def pcm(self) -> AsyncIterator[bytes]:
        """Yields the spoken answer as 22.05 kHz mono 16-bit PCM."""
        queue: asyncio.Queue = asyncio.Queue(maxsize=24)
        task = asyncio.create_task(self._produce(queue))
        # The device asks for the next block only after it has played the last,
        # so the time spent waiting here is exactly the gap the child hears. It
        # can only come from the producer: a sentence's TTS was slower than the
        # audio still buffered.
        waits: list[float] = []
        first = True
        try:
            while True:
                wanted = time.monotonic()
                block = await queue.get()
                waited = time.monotonic() - wanted
                if first:
                    first = False  # the first block is the normal start delay
                elif waited > 0.2:
                    waits.append(waited)
                if block is None:
                    break
                yield block
        finally:
            if waits:
                print(f"speech: {len(waits)} gaps in the answer, worst "
                      f"{max(waits):.1f} s", flush=True)
            task.cancel()

    async def _produce(self, queue: asyncio.Queue) -> None:
        """Synthesises every sentence, calls tools, then continues the answer."""
        prefix, deltas, ledger = self._prefix, self._deltas, self._ledger
        # Every sentence the child has already heard in this turn, in order.
        played: list[str] = []
        try:
            # Messages nobody heard are played as themselves, before the answer.
            for path in self._intro:
                async for block in _play_file(path):
                    await queue.put(block)
                await queue.put(silence(350))
            for round_index in range(MAX_ROUNDS):
                said: list[str] = []
                # A tool turn is two model rounds, and the second one often
                # repeats what the first already said: "Gute Nacht, Mika.
                # Schlaf gut." was played twice, and the same thing happened to
                # a joke that was tagged with a colour. The repetition sits at
                # the *front* of the round, so leading sentences that repeat
                # what the child already heard are dropped. Everything after
                # the first divergence is spoken normally.
                repeat = 0
                async for sentence in self._sentences(prefix, deltas, ledger):
                    if (0 <= repeat < len(played)
                            and _plain(sentence) == _plain(played[repeat])):
                        repeat += 1
                        continue
                    repeat = -1
                    self.parts.append(sentence)
                    said.append(sentence)
                    played.append(sentence)
                    async for block in _speak(sentence, self._voice, self._pitch):
                        await queue.put(block)
                    await queue.put(silence(pause_ms(sentence)))

                # Why this round stopped, before the ledger is replaced below.
                self._finish = str(ledger.get("finish_reason") or "")
                calls = ledger.get("calls") or []
                if calls:
                    # A tool turn is two model rounds. Printing each round's text
                    # is the only way to see which one repeated itself: a doubled
                    # answer reached the child that way ("Gute Nacht" twice).
                    print(f"speech: round {round_index}: {' '.join(said)!r}",
                          flush=True)
                if not calls or round_index == MAX_ROUNDS - 1:
                    break

                messages = list(self._messages)
                messages.append({
                    "role": "assistant",
                    "content": " ".join(said),
                    "tool_calls": [{
                        "id": call["id"] or f"call_{index}",
                        "type": "function",
                        "function": {
                            "name": call["name"],
                            "arguments": call["arguments"] or "{}",
                        },
                    } for index, call in enumerate(calls)],
                })
                for index, call in enumerate(calls):
                    # A failing tool (no DNS, a timeout) must not end the turn:
                    # the model then has to say so instead of going silent.
                    try:
                        result = await execute(call, self._device)
                    except Exception as exc:  # noqa: BLE001 - reported to the model
                        print(f"tool[{self._device}]: {call['name']} failed: "
                              f"{type(exc).__name__}: {exc}", flush=True)
                        result = ("Fehler: das konnte ich gerade nicht abfragen. "
                                  "Sag das dem Kind ehrlich, kurz.")
                    turns.log_action(self._device, call["name"],
                                     call["arguments"] or "{}", result)
                    self._note_action(call["name"], call["arguments"] or "{}",
                                      result)
                    print(f"tool[{self._device}]: {call['name']} -> {result}",
                          flush=True)
                    messages.append({
                        "role": "tool",
                        "tool_call_id": call["id"] or f"call_{index}",
                        "content": result,
                    })

                ledger = {"calls": []}
                deltas = llm.stream_messages(messages,
                                             max_tokens=self._max_tokens,
                                             tools=TOOLS, ledger=ledger)
                _, _, prefix = await read_tag(deltas)
        except Exception as exc:  # noqa: BLE001 - one bad sentence must not kill the turn
            print(f"speech: {exc}", flush=True)
        finally:
            await queue.put(None)


class Plain:
    """Speaks a fixed text, for answers that skip the model.

    Attributes:
        text (str): The text being spoken.
    """

    def __init__(self, text: str, voice: str, pitch: str) -> None:
        """Stores the text and the voice to speak it with.

        Args:
            text (str): What to say.
            voice (str): Edge voice name.
            pitch (str): Pitch offset.
        """
        self._text = text
        self._voice = voice
        self._pitch = pitch
        # A fixed sentence uses no tools and no model round; the attributes keep
        # Plain and Spoken interchangeable for the caller.
        self.actions: list[str] = []
        self.finish_reason = ""

    @property
    def text(self) -> str:
        """Returns the fixed text."""
        return self._text

    async def pcm(self) -> AsyncIterator[bytes]:
        """Yields the text as 22.05 kHz mono 16-bit PCM."""
        async for block in _speak(self._text, self._voice, self._pitch):
            yield block


async def _play_file(path: str) -> AsyncIterator[bytes]:
    """Streams the PCM of a stored WAV, skipping its header.

    Args:
        path (str): File to play.

    Yields:
        bytes: PCM blocks.
    """
    try:
        with open(path, "rb") as handle:
            handle.read(44)  # WAV header, the stream has its own
            while True:
                block = handle.read(8192)
                if not block:
                    break
                yield block
    except OSError as exc:
        print(f"speech: cannot play {path}: {exc}", flush=True)


def _plain(text: str) -> str:
    """Reduces a sentence to letters and digits, for repeat detection.

    Args:
        text (str): A sentence as the model wrote it.

    Returns:
        str: Lowercase text without punctuation or extra spaces.
    """
    return " ".join("".join(ch for ch in text.lower() if ch.isalnum() or ch == " ")
                    .split())


async def _speak(text: str, voice: str, pitch: str) -> AsyncIterator[bytes]:
    """Synthesises one sentence and yields its PCM.

    Args:
        text (str): The sentence to speak.
        voice (str): Edge voice name.
        pitch (str): Pitch offset.

    Yields:
        bytes: PCM blocks as sox decodes them.
    """
    sox = await asyncio.create_subprocess_exec(
        SOX, "-t", "mp3", "-", "-t", "raw", "-e", "signed-integer",
        "-b", "16", "-r", str(SAMPLE_RATE), "-c", "1", "-",
        "highpass", "60", "gain", os.environ.get("TTS_GAIN_DB", "-12"),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )

    async def pump() -> None:
        try:
            communicate = edge_tts.Communicate(
                text, voice, pitch=pitch, rate=TTS_RATE
            )
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    sox.stdin.write(chunk["data"])
                    await sox.stdin.drain()
        finally:
            sox.stdin.close()

    pump_task = asyncio.create_task(pump())
    try:
        while True:
            block = await sox.stdout.read(8192)
            if not block:
                break
            yield block
    finally:
        pump_task.cancel()
        if sox.returncode is None:
            sox.terminate()


async def open_answer(user_text: str, history: list[dict], system: str,
                      device: str, voice: str, pitch: str,
                      max_tokens: int = MAX_ANSWER_TOKENS,
                      intro: list[str] | None = None) -> tuple[str, str, Spoken]:
    """Starts the answer and reads its emotion tag.

    Args:
        user_text (str): What the child said.
        history (list[dict]): Previous turns of this session.
        system (str): Composed system prompt.
        device (str): Device id, for tool commands.
        voice (str): Edge voice name.
        pitch (str): Pitch offset.
        max_tokens (int): Cap on the answer length in tokens.
        intro (list[str] | None): Stored recordings to play before the answer.

    Returns:
        tuple: The emotion name, the optional colour the model put in its tag
            (empty when there is none), and the stream that speaks the answer.
    """
    messages = [{"role": "system", "content": system}]
    messages.extend(history)
    messages.append({"role": "user", "content": user_text})

    ledger: dict = {"calls": []}
    deltas = llm.stream_messages(messages, max_tokens=max_tokens, tools=TOOLS,
                                 ledger=ledger,
                                 force_tool=forced_tool(user_text))
    emotion, colour, prefix = await read_tag(deltas)
    return emotion, colour, Spoken(prefix, deltas, ledger, messages, device,
                                   voice, pitch, max_tokens, intro)

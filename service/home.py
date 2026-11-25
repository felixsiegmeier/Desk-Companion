"""Lights in the house, whichever system they come from.

Nothing in the house knows what a "ceiling lamp" is: Hue sells single bulbs, the
kitchen room is a Hue group plus a Tasmota cupboard light. A child says "the
light", so this module keeps a small registry of *logical* lights and fans a
command out to whatever devices make up that light.

Braucht eine Lampe, die aus zwei Birnen besteht, oder ein Zimmer aus zwei
Systemen — hier steht es an einer Stelle.
"""

import json
import threading
import time
from datetime import datetime

import paho.mqtt.client as mqtt

import hue

HOST = "127.0.0.1"
PORT = 1883

# What a child calls each light, and which devices are behind it.
#
#   hue_group   name of a room in the Hue app
#   hue_lights  exact lamp names in the Hue bridge
#   tasmota     MQTT topic prefixes (cmnd/<prefix>/POWER)
#
# Labels are what the robot says. The MQTT topic of the bedroom cupboard still
# says "arbeitszimmer"; the light moved years ago.
TARGETS: dict[str, dict] = {
    "wohnzimmer": {"label": "Wohnzimmer", "hue_group": "Wohnzimmer"},
    "deckenlampe wohnzimmer": {
        "label": "Wohnzimmer Deckenlampe",
        "hue_lights": ["Wohnzimmer 1", "Wohnzimmer 2"],
    },
    "wohnzimmer deckenlampe": {
        "label": "Wohnzimmer Deckenlampe",
        "hue_lights": ["Wohnzimmer 1", "Wohnzimmer 2"],
    },
    "esstischlampe": {"label": "Esstischlampe", "hue_lights": ["Esstischlampe"]},
    "kueche": {
        "label": "Kueche",
        "hue_group": "Küche",
        "tasmota": ["kueche/schranklicht"],
    },
    "kueche schranklicht": {
        "label": "Kueche Schranklicht",
        "tasmota": ["kueche/schranklicht"],
    },
    "schlafzimmer": {
        "label": "Schlafzimmer",
        "tasmota": ["arbeitszimmer/schranklicht"],
    },
    "kinderzimmer": {
        "label": "Kinderzimmer",
        "tasmota": ["kinderzimmer/bettlicht"],
    },
    "flur": {"label": "Flur", "hue_group": "Flur oben"},
    "garage": {"label": "Garage", "hue_group": "Garage"},
    "ledstreifen": {"label": "Ledstreifen", "hue_lights": ["Ledstreifen"]},
    "wachtellicht": {"label": "Wachtellicht", "hue_lights": ["Wachtellicht"]},
}

# Sensors, for the climate tool.
ROOMS = {
    "kinderzimmer": "Kinderzimmer",
    "schlafzimmer": "Schlafzimmer",
    "bad": "Bad oben",
    "bad oben": "Bad oben",
    "bad unten": "Bad unten",
    "flur": "Flurfenster oben",
}

FRESH_MINUTES = 20
STALE_HOURS = 6

_lock = threading.Lock()
_cache: dict[str, dict] = {}
_lwt: dict[str, str] = {}
_client: mqtt.Client | None = None


def _on_connect(client: mqtt.Client, userdata, flags, reason_code, properties) -> None:
    """Subscribes to the sensor and presence topics when the broker answers."""
    client.subscribe("zigbee2mqtt/+", qos=0)
    client.subscribe("tele/+/+/LWT", qos=0)


def _on_message(client: mqtt.Client, userdata, message: mqtt.MQTTMessage) -> None:
    """Stores the newest sensor payload or device presence."""
    if message.topic.endswith("/LWT"):
        prefix = message.topic[len("tele/"):-len("/LWT")]
        with _lock:
            _lwt[prefix] = message.payload.decode("utf-8", "replace")
        return
    name = message.topic.split("/", 1)[-1]
    if name.startswith("bridge"):
        return
    try:
        payload = json.loads(message.payload.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return
    if "temperature" not in payload and "humidity" not in payload:
        return
    with _lock:
        _cache[name] = {"data": payload, "ts": time.time()}


def start() -> None:
    """Connects in the background and keeps the caches warm."""
    global _client
    if _client is not None:
        return
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = _on_connect
    client.on_message = _on_message
    try:
        client.connect_async(HOST, PORT)
        client.loop_start()
    except Exception as exc:  # noqa: BLE001 - the tools stay useful without it
        print(f"home: mqtt unavailable: {exc}", flush=True)
        return
    _client = client


def resolve(name: str) -> tuple[str, dict] | None:
    """Finds the logical light a child means.

    Args:
        name (str): Spoken room or lamp name.

    Returns:
        tuple[str, dict] | None: Key and definition, longest match wins.
    """
    key = hue.normalise(name)
    if key in TARGETS:
        return key, TARGETS[key]
    found = [(spoken, target) for spoken, target in TARGETS.items()
             if spoken in key or key in spoken]
    if not found:
        return None
    return max(found, key=lambda item: len(item[0]))


def _tasmota_body(on: bool, brightness: int | None,
                  colour: tuple[int, int, int] | None) -> list[tuple[str, str]]:
    """Builds the publish list for a Tasmota light."""
    commands: list[tuple[str, str]] = []
    if brightness is not None and on:
        commands.append(("Dimmer", str(max(0, min(100, brightness)))))
    if colour is not None and on:
        red, green, blue = colour
        commands.append(("Color", f"{red:02X}{green:02X}{blue:02X}"))
    commands.append(("POWER", "ON" if on else "OFF"))
    return commands


async def switch_light(name: str, on: bool,
                       brightness: int | None = None,
                       colour: tuple[int, int, int] | None = None) -> str:
    """Switches a logical light and reports what happened.

    Args:
        name (str): Room or lamp as the child said it.
        on (bool): True to turn on.
        brightness (int | None): 1..100 percent.
        colour (tuple[int, int, int] | None): r,g,b for colour lights.

    Returns:
        str: Sentence for the model, including anything that did not work.
    """
    found = resolve(name)
    if found is None:
        known = ", ".join(sorted(key for key in TARGETS))
        return f"Fuer '{name}' habe ich kein Licht. Ich kenne: {known}."
    _, target = found
    label = target["label"]

    notes: list[str] = []
    did_something = False

    if "hue_group" in target:
        try:
            answer = await hue.set_group(target["hue_group"], on,
                                         brightness=brightness, colour=colour)
            if answer:
                did_something = True
            else:
                notes.append("die Hue-Gruppe hat nicht geantwortet")
        except Exception as exc:  # noqa: BLE001
            notes.append(f"Hue nicht erreichbar ({exc})")

    for lamp in target.get("hue_lights", []):
        try:
            answer = await hue.set_light(lamp, on, brightness=brightness,
                                         colour=colour)
            if answer.startswith("Kein Hue-Licht") or "nicht erreichbar" in answer:
                notes.append(answer)
            else:
                did_something = True
        except Exception as exc:  # noqa: BLE001
            notes.append(f"Hue nicht erreichbar ({exc})")

    for prefix in target.get("tasmota", []):
        if _client is None or not _client.is_connected():
            notes.append("MQTT ist nicht verbunden")
            continue
        with _lock:
            online = _lwt.get(prefix)
        if online == "Offline":
            notes.append(f"{prefix} ist offline")
            continue
        failed = False
        for command, value in _tasmota_body(on, brightness, colour):
            info = _client.publish(f"cmnd/{prefix}/{command}", value)
            if info.rc != mqtt.MQTT_ERR_SUCCESS:
                failed = True
                break
        if failed:
            # Publishing on a client that is between connections fails without
            # an exception. Claiming "an" after that would be a lie the child
            # can see: the light did not change.
            notes.append(f"{prefix} nicht erreichbar")
            continue
        did_something = True

    state = "an" if on else "aus"
    detail = ""
    if on and brightness is not None:
        detail = f", auf {brightness} Prozent"
    elif on and "hue_group" in target:
        # No brightness asked for: report what the bridge actually did, so the
        # robot cannot claim a change that kept the old dimming.
        raw = await hue.group_brightness(target["hue_group"])
        if raw is not None:
            detail = f", {round(raw * 100 / 254)} Prozent"
    head = f"{label}: {state}{detail}."
    if notes:
        return head + " " + "; ".join(notes) + "."
    if not did_something:
        return f"{label}: nichts zu schalten."
    return head


def climate(room: str) -> str:
    """Returns the last reading of a room as a sentence for the model.

    Args:
        room (str): Room name as the child said it.

    Returns:
        str: Temperature and humidity with the time of the reading.
    """
    key = hue.normalise(room)
    sensor = ROOMS.get(key)
    if sensor is None:
        for spoken, candidate in ROOMS.items():
            if spoken in key or key in spoken:
                sensor = candidate
                break
    if sensor is None:
        known = ", ".join(sorted(set(ROOMS.values())))
        return f"Fuer '{room}' habe ich keinen Sensor. Ich kenne: {known}."

    with _lock:
        entry = _cache.get(sensor)
    if entry is None:
        return (f"Aus {sensor} kam noch keine Meldung. Der Sensor meldet nur "
                f"alle halbe Stunde.")

    age_min = (time.time() - entry["ts"]) / 60
    if age_min > STALE_HOURS * 60:
        return f"Aus {sensor} kam seit Stunden nichts mehr."

    data = entry["data"]
    parts = []
    if "temperature" in data:
        parts.append(f"{data['temperature']:.1f} Grad")
    if "humidity" in data:
        parts.append(f"{data['humidity']:.0f} Prozent Luftfeuchte")
    when = datetime.fromtimestamp(entry["ts"]).strftime("%H:%M")
    fresh = age_min <= FRESH_MINUTES
    suffix = (f"(gemeldet um {when})" if fresh else
              f"(letzte Meldung {when} Uhr, vor {age_min / 60:.0f} Stunden)")
    return f"{sensor}: " + ", ".join(parts) + " " + suffix

"""Readings from the home sensors.

There are no lamps or plugs in Zigbee2MQTT yet, only battery sensors and
buttons, so the first useful tool is measurement rather than switching.

Battery sensors report every half hour or when the value changes, so a short
subscription never sees anything. A background client subscribes permanently
and keeps the last reading; the answer carries its time, so the robot can say
"vor einer Stunde" instead of pretending it is live.
"""

import json
import threading
import time
from datetime import datetime

import paho.mqtt.client as mqtt

import hue

HOST = "127.0.0.1"
PORT = 1883

# What a child would call each sensor, and the Zigbee2MQTT friendly name.
ROOMS = {
    "kinderzimmer": "Kinderzimmer",
    "schlafzimmer": "Schlafzimmer",
    "bad": "Bad oben",
    "bad oben": "Bad oben",
    "bad unten": "Bad unten",
    "flur": "Flurfenster oben",
}

# The lights are Tasmota devices on MQTT (cmnd/.../POWER), not Zigbee. Homebridge
# bridges the same topics to HomeKit; talking to Homebridge would mean HAP
# pairing and encryption for the same three messages.
# The MQTT topic still says "arbeitszimmer", but the cupboard light was moved
# into the bedroom; the label is what the child hears.
LIGHTS = {
    "schlafzimmer": {"topic": "arbeitszimmer/schranklicht", "kind": "dimmable",
                     "label": "Schlafzimmer"},
    "schranklicht schlafzimmer": {"topic": "arbeitszimmer/schranklicht",
                                  "kind": "dimmable", "label": "Schlafzimmer"},
    "kinderzimmer": {"topic": "kinderzimmer/bettlicht", "kind": "rgbw",
                     "label": "Kinderzimmer"},
    "kueche schranklicht": {"topic": "kueche/schranklicht", "kind": "dimmable",
                            "label": "Kueche Schranklicht"},
}

# Older than this and the reading is history, not a measurement.
FRESH_MINUTES = 20
STALE_HOURS = 6

_lock = threading.Lock()
_cache: dict[str, dict] = {}
_lwt: dict[str, str] = {}
_client: mqtt.Client | None = None


def _on_connect(client: mqtt.Client, userdata, flags, reason_code, properties) -> None:
    """Subscribes to every device topic once the broker answers."""
    client.subscribe("zigbee2mqtt/+", qos=0)
    # Tasmota announces itself as Online/Offline; without this a child would be
    # told "Licht an" for a lamp that is unplugged.
    client.subscribe("tele/+/+/LWT", qos=0)


def _on_message(client: mqtt.Client, userdata, message: mqtt.MQTTMessage) -> None:
    """Stores the newest payload of a sensor."""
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
    """Connects in the background and fills the cache from now on."""
    global _client
    if _client is not None:
        return
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.on_connect = _on_connect
    client.on_message = _on_message
    try:
        client.connect_async(HOST, PORT)
        client.loop_start()
    except Exception as exc:  # noqa: BLE001 - the tool stays useful without it
        print(f"home: mqtt unavailable: {exc}", flush=True)
        return
    _client = client


def _sensor_for(room: str) -> str | None:
    """Maps a spoken room name to a sensor name.

    Args:
        room (str): Room name as the child said it.

    Returns:
        str | None: The Zigbee2MQTT friendly name, or None.
    """
    key = hue.normalise(room)
    if key in ROOMS:
        return ROOMS[key]
    for spoken, sensor in ROOMS.items():
        if spoken in key or key in spoken:
            return sensor
    return None


def _light_for(room: str) -> tuple[str, dict] | None:
    """Maps a spoken room name to a Tasmota light.

    Args:
        room (str): Room as the child said it.

    Returns:
        tuple[str, dict] | None: Topic prefix and description.
    """
    key = hue.normalise(room)
    if key in LIGHTS:
        return key, LIGHTS[key]
    # Longest match wins so "schranklicht schlafzimmer" beats "schlafzimmer".
    found = [(spoken, light) for spoken, light in LIGHTS.items()
             if spoken in key or key in spoken]
    if not found:
        return None
    return max(found, key=lambda item: len(item[0]))


async def switch_light(room: str, on: bool,
                       colour: tuple[int, int, int] | None = None) -> str:
    """Switches a room light, wherever it comes from.

    Order matters: a whole Hue room first (that is what a child means by "the
    light"), then a Hue lamp by name, then the Tasmota lights. The kitchen has
    both a Hue room and a Tasmota cupboard light; the room is the right answer.

    Args:
        room (str): Room or lamp as the child said it.
        on (bool): True to turn on, False to turn off.
        colour (tuple[int, int, int] | None): Optional r,g,b.

    Returns:
        str: Confirmation or an explanation why nothing happened.
    """
    try:
        answer = await hue.set_group(room, on, colour=colour)
        if answer:
            return answer
        answer = await hue.set_light(room, on, colour=colour)
        if answer and not answer.startswith("Kein Hue-Licht"):
            return answer
    except Exception as exc:  # noqa: BLE001 - a dead bridge must not break the turn
        print(f"home: hue: {exc}", flush=True)

    found = _light_for(room)
    if found is None:
        known = ", ".join(key.title() for key in LIGHTS)
        return f"Fuer '{room}' habe ich kein Licht. Ich kenne: {known}."
    spoken, light = found
    if _client is None:
        return "Ich komme gerade nicht an die Lichter heran."

    prefix = light["topic"]
    with _lock:
        online = _lwt.get(prefix)
    if online == "Offline":
        return (f"Das Licht im {spoken.title()} ist gerade nicht erreichbar, "
                f"das Geraet ist offline.")
    _client.publish(f"cmnd/{prefix}/POWER", "ON" if on else "OFF")

    name = light.get("label", spoken.title())
    if not on:
        return f"{name}: Licht aus."
    if colour and light["kind"] == "rgbw":
        red, green, blue = colour
        _client.publish(f"cmnd/{prefix}/Color", f"{red:02X}{green:02X}{blue:02X}")
        return f"{name}: Licht an, Farbe #{red:02x}{green:02x}{blue:02x}."
    return f"{name}: Licht an."


def climate(room: str) -> str:
    """Returns the last reading of a room as a sentence for the model.

    Args:
        room (str): Room name as the child said it.

    Returns:
        str: Temperature and humidity with the time of the reading.
    """
    sensor = _sensor_for(room)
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
    suffix = f"(gemeldet um {when})" if fresh else (
        f"(das ist die letzte Meldung von {when} Uhr, also vor "
        f"{age_min / 60:.0f} Stunden)"
    )
    return f"{sensor}: " + ", ".join(parts) + " " + suffix

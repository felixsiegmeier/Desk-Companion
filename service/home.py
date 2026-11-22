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

# Older than this and the reading is history, not a measurement.
FRESH_MINUTES = 20
STALE_HOURS = 6

_lock = threading.Lock()
_cache: dict[str, dict] = {}
_client: mqtt.Client | None = None


def _on_connect(client: mqtt.Client, userdata, flags, reason_code, properties) -> None:
    """Subscribes to every device topic once the broker answers."""
    client.subscribe("zigbee2mqtt/+", qos=0)


def _on_message(client: mqtt.Client, userdata, message: mqtt.MQTTMessage) -> None:
    """Stores the newest payload of a sensor."""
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
    key = " ".join(room.strip().lower().split())
    if key in ROOMS:
        return ROOMS[key]
    for spoken, sensor in ROOMS.items():
        if spoken in key or key in spoken:
            return sensor
    return None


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

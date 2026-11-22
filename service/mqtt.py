"""Commands from the service to the devices, over MQTT.

The broker runs on the same Pi (Mosquitto in Docker, port 1883, anonymous).
Messages are tiny and rare, so every publish opens its own connection instead of
keeping a client alive inside the event loop. That is one synchronous call per
command, moved off the loop with ``asyncio.to_thread``.

Topics:

    desk/<device>/light     r,g,b,level,seconds
    desk/<device>/say       reserved: spoken messages from the phone
"""

import asyncio
import os

import paho.mqtt.publish as publish

HOST = os.environ.get("MQTT_HOST", "127.0.0.1")
PORT = int(os.environ.get("MQTT_PORT", "1883"))

# Colour names the model may use. Mapping here, not in the prompts: the model
# should pick a word, the service decides what a word looks like.
COLOURS = {
    "weiss": (255, 250, 235),
    "warmweiss": (255, 214, 170),
    "rot": (255, 40, 30),
    "orange": (255, 130, 30),
    "gelb": (255, 220, 60),
    "gruen": (60, 220, 90),
    "tuerkis": (40, 220, 190),
    "blau": (40, 120, 255),
    "violett": (170, 80, 255),
    "rosa": (255, 110, 180),
}


def _publish(topic: str, payload: str) -> None:
    """Publishes one message and waits for the broker to accept it.

    Args:
        topic (str): Full topic name.
        payload (str): Message body.
    """
    publish.single(topic, payload, hostname=HOST, port=PORT, qos=1)


async def publish_async(topic: str, payload: str) -> None:
    """Publishes without blocking the event loop.

    Args:
        topic (str): Full topic name.
        payload (str): Message body.
    """
    await asyncio.to_thread(_publish, topic, payload)


async def set_light(device: str, colour: str, level: float = 0.8,
                    seconds: int = 60) -> str:
    """Sets the LED strip of a device.

    Args:
        device (str): Device id.
        colour (str): One of ``COLOURS``; unknown names fall back to white.
        level (float): Brightness 0..1.
        seconds (int): How long to hold the colour.

    Returns:
        str: A short confirmation for the model, in German.
    """
    name = (colour or "").strip().lower()
    r, g, b = COLOURS.get(name, COLOURS["weiss"])
    level = min(max(float(level), 0.0), 1.0)
    seconds = max(1, min(int(seconds), 600))
    await publish_async(f"desk/{device}/light", f"{r},{g},{b},{level:.2f},{seconds}")
    return f"Das Licht steht auf {name or 'weiss'} mit {int(level * 100)} % fuer {seconds} Sekunden."

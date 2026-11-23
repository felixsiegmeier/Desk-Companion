"""Commands from the service to the devices, over MQTT.

The broker runs on the same Pi (Mosquitto in Docker, port 1883, anonymous).
Messages are tiny and rare, so every publish opens its own connection instead of
keeping a client alive inside the event loop. That is one synchronous call per
command, moved off the loop with ``asyncio.to_thread``.

Topics:

    desk/<device>/light     level,seconds,count,r,g,b,...  (1..3 colours)
    desk/<device>/say       id of a stored message, the device fetches the WAV
"""

import asyncio
import os

import paho.mqtt.publish as publish

HOST = os.environ.get("MQTT_HOST", "127.0.0.1")
# Long enough for "leuchte hell", short enough that the strip does not hide the
# device state for minutes.
MAX_SECONDS = 120
MAX_COLOURS = 3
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


def _payload(table: list[tuple[int, int, int]], level: float,
             seconds: int) -> str:
    """Builds the wire format: level,seconds,count,r,g,b,...

    Args:
        table (list[tuple[int, int, int]]): One RGB triple per colour.
        level (float): Brightness 0..1.
        seconds (int): Duration, capped at ``MAX_SECONDS``.

    Returns:
        str: CSV payload for the device.
    """
    level = min(max(float(level), 0.0), 1.0)
    seconds = max(1, min(int(seconds), MAX_SECONDS))
    body = f"{level:.2f},{seconds},{len(table)}"
    return body + "".join(f",{r},{g},{b}" for r, g, b in table)


async def announce(device: str, ident: str) -> None:
    """Tells a device to fetch and play a stored message.

    Args:
        device (str): Device id.
        ident (str): Name of the WAV under ``media/``, fetched over HTTP.
    """
    await publish_async(f"desk/{device}/say", ident)


async def timer(device: str, seconds_left: int, total_seconds: int) -> None:
    """Tells the device how long a timer still runs.

    The device draws a ring from this; zero clears it.

    Args:
        device (str): Device id.
        seconds_left (int): Remaining time.
        total_seconds (int): Original duration, for the fraction.
    """
    await publish_async(f"desk/{device}/timer",
                        f"{max(0, int(seconds_left))},{max(1, int(total_seconds))}")


async def notice(device: str, waiting: int) -> None:
    """Tells the device how many notices are waiting.

    The device shows a dot while the count is above zero.

    Args:
        device (str): Device id.
        waiting (int): Number of waiting notices.
    """
    await publish_async(f"desk/{device}/notice", str(max(0, int(waiting))))


async def reminders_soon(device: str, count: int) -> None:
    """Tells the device how many reminders are due in the next hours.

    Args:
        device (str): Device id.
        count (int): Number of upcoming reminders.
    """
    await publish_async(f"desk/{device}/reminder", str(max(0, int(count))))


async def paused(device: str, on: bool) -> None:
    """Tells a device whether it should stay silent.

    Args:
        device (str): Device id.
        on (bool): True to pause.
    """
    await publish_async(f"desk/{device}/pause", "1" if on else "0")


async def night(device: str, on: bool) -> None:
    """Tells a device to dim down for the night.

    Args:
        device (str): Device id.
        on (bool): True to go dark.
    """
    await publish_async(f"desk/{device}/night", "1" if on else "0")


async def volume(device: str, step: int) -> None:
    """Tells a device how loud it should be.

    Args:
        device (str): Device id.
        step (int): 0 to 10.
    """
    await publish_async(f"desk/{device}/volume", str(step))


async def set_light(device: str, colours: list[str] | str, level: float = 0.8,
                    seconds: int = 60) -> str:
    """Sets the LED strip of a device.

    The model picks colour names; the split across the row is decided here, not
    by the model. One colour fills all LEDs, two split the row in half, three in
    thirds.

    Args:
        device (str): Device id.
        colours (list[str] | str): One to three names from ``COLOURS``.
            Unknown names fall back to white.
        level (float): Brightness 0..1.
        seconds (int): How long to hold the colour, at most ``MAX_SECONDS``.

    Returns:
        str: A short confirmation for the model, in German.
    """
    if isinstance(colours, str):
        colours = [colours]
    names = [(name or "").strip().lower() for name in (colours or [])][:MAX_COLOURS]
    names = [name for name in names if name] or ["weiss"]
    table = [COLOURS.get(name, COLOURS["weiss"]) for name in names]
    level = min(max(float(level), 0.0), 1.0)
    seconds = max(1, min(int(seconds), MAX_SECONDS))

    payload = _payload(table, level, seconds)
    await publish_async(f"desk/{device}/light", payload)

    spoken = " und ".join(names)
    return (f"Das Licht steht auf {spoken} mit {int(level * 100)} % fuer "
            f"{max(1, min(int(seconds), MAX_SECONDS))} Sekunden.")


async def set_light_rgb(device: str, rgb: tuple[int, int, int],
                        level: float = 0.8, seconds: int = 60) -> str:
    """Sets the strip to a free colour from the phone's colour picker.

    Args:
        device (str): Device id.
        rgb (tuple[int, int, int]): Red, green, blue 0..255.
        level (float): Brightness 0..1.
        seconds (int): Duration, capped at ``MAX_SECONDS``.

    Returns:
        str: A short confirmation.
    """
    table = [(min(max(int(rgb[0]), 0), 255), min(max(int(rgb[1]), 0), 255),
              min(max(int(rgb[2]), 0), 255))]
    await publish_async(f"desk/{device}/light", _payload(table, level, seconds))
    r, g, b = table[0]
    return f"Licht auf #{r:02x}{g:02x}{b:02x}."

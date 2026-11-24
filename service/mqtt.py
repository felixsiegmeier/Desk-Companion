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

import lights

HOST = os.environ.get("MQTT_HOST", "127.0.0.1")
# A colour is a guest, not a state: two minutes is enough for "leuchte hell".
# A night light is the exception and gets its own, much longer cap below.
MAX_SECONDS = 120
MAX_COLOURS = 3
NIGHT_MAX_SECONDS = 120 * 60
NIGHT_LEVEL = 0.15
PORT = int(os.environ.get("MQTT_PORT", "1883"))

# Colour names the model may use. Mapping here, not in the prompts: the model
# should pick a word, the service decides what a word looks like.
COLOURS = {
    "weiss": (255, 252, 240),
    "warmweiss": (255, 210, 150),
    "rot": (255, 0, 0),
    "orange": (255, 90, 0),
    "gelb": (255, 210, 0),
    "gruen": (0, 230, 40),
    "tuerkis": (0, 220, 200),
    "blau": (0, 80, 255),
    "violett": (150, 0, 255),
    "rosa": (255, 40, 140),
}


def _publish(topic: str, payload: str, retain: bool = False) -> None:
    """Publishes one message and waits for the broker to accept it.

    Args:
        topic (str): Full topic name.
        payload (str): Message body.
        retain (bool): Keep the last value for the next subscriber.
    """
    publish.single(topic, payload, hostname=HOST, port=PORT, qos=1,
                   retain=retain)


async def publish_async(topic: str, payload: str,
                        retain: bool = False) -> None:
    """Publishes without blocking the event loop.

    Args:
        topic (str): Full topic name.
        payload (str): Message body.
        retain (bool): Keep the last value for the next subscriber.
    """
    await asyncio.to_thread(_publish, topic, payload, retain)


def _payload(table: list[tuple[int, int, int]], level: float,
             seconds: int, cap: int = MAX_SECONDS) -> str:
    """Builds the wire format: level,seconds,count,r,g,b,...

    Args:
        table (list[tuple[int, int, int]]): One RGB triple per colour.
        level (float): Brightness 0..1.
        seconds (int): Duration, capped at ``cap``.
        cap (int): Maximum duration in seconds.

    Returns:
        str: CSV payload for the device.
    """
    level = min(max(float(level), 0.0), 1.0)
    seconds = max(1, min(int(seconds), cap))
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

    Retained, unlike a colour: a device that reboots at 3 a.m. must get the
    darkness back when it subscribes, without waiting for a service restart.

    Args:
        device (str): Device id.
        on (bool): True to go dark.
    """
    await publish_async(f"desk/{device}/night", "1" if on else "0",
                        retain=True)


async def volume(device: str, step: int) -> None:
    """Tells a device how loud it should be.

    Args:
        device (str): Device id.
        step (int): 0 to 10.
    """
    await publish_async(f"desk/{device}/volume", str(step))


async def set_light(device: str, colours: list[str] | str, level: float = 1.0,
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
    lights.remember(device, table, level, seconds)

    spoken = " und ".join(names)
    return (f"Das Licht steht auf {spoken} mit {int(level * 100)} % fuer "
            f"{max(1, min(int(seconds), MAX_SECONDS))} Sekunden.")


async def set_light_rgb(device: str, rgb: tuple[int, int, int],
                        level: float = 1.0, seconds: int = 60) -> str:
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
    level = min(max(float(level), 0.0), 1.0)
    seconds = max(1, min(int(seconds), MAX_SECONDS))
    await publish_async(f"desk/{device}/light", _payload(table, level, seconds))
    lights.remember(device, table, level, seconds)
    r, g, b = table[0]
    return f"Licht auf #{r:02x}{g:02x}{b:02x}."


async def night_light(device: str, minutes: int = 15) -> str:
    """Dims the current colour down for the night.

    A colour the child already picked is kept, only dimmer and for longer. With
    no active colour the strip falls back to warm white. Unlike a normal colour,
    this one has to outlast the two-minute cap: it is the light the child falls
    asleep with. Night mode is switched on by the caller, so the face goes dark
    but the strip stays visible.

    Args:
        device (str): Device id.
        minutes (int): Duration, clamped to 1..120.

    Returns:
        str: A short confirmation.
    """
    span = max(1, min(120, int(minutes)))
    current = lights.active(device)
    if current:
        table = [(int(r), int(g), int(b)) for r, g, b in current["table"]]
    else:
        table = [COLOURS["warmweiss"]]
    seconds = span * 60
    payload = _payload(table, NIGHT_LEVEL, seconds, cap=NIGHT_MAX_SECONDS)
    await publish_async(f"desk/{device}/light", payload)
    lights.remember(device, table, NIGHT_LEVEL, seconds)
    return f"Nachtlicht an, {span} Minuten."

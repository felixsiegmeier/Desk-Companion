"""Philips Hue through the bridge's local API.

Local on purpose: the Hue cloud API needs an account and an internet round trip
for something that happens in the same room.

The bridge only hands out an application key while its link button is pressed,
which is a one-time setup step. The key lives in ``.env`` as ``HUE_KEY``.
"""

import os

import httpx

# Both come from the .env, read at call time: the service loads its `.env` after
# the modules are imported, and no address of the house belongs in the code.
def bridge() -> str:
    """Returns the bridge address from ``HUE_BRIDGE``.

    Returns:
        str: Host name or IP of the bridge, empty if unset.
    """
    return os.environ.get("HUE_BRIDGE", "")


def base() -> str:
    """Returns the bridge API base URL.

    Returns:
        str: ``https://<bridge>/api``, with an empty host when unset.
    """
    return f"https://{bridge()}/api"

KEY = os.environ.get("HUE_KEY", "")
# The bridge uses a self-signed certificate; the LAN is trusted here.
VERIFY = False


UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def normalise(name: str) -> str:
    """Lowercases a name and folds umlauts.

    Speech recognition and the model write "kueche" while the bridge says
    "Küche"; without folding, a room command silently misses.

    Args:
        name (str): Room or lamp name.

    Returns:
        str: Comparable form.
    """
    return " ".join(name.strip().lower().translate(UMLAUTS).split())


def key() -> str:
    """Returns the application key, preferring the environment.

    Returns:
        str: The key, empty when the bridge was never paired.
    """
    return os.environ.get("HUE_KEY", KEY)


async def group_brightness(name: str) -> int | None:
    """Reads back the brightness of a room.

    Args:
        name (str): Group name, matched by substring.

    Returns:
        int | None: Raw ``bri`` 1..254, or None when unknown.
    """
    token = key()
    if not token:
        return None
    try:
        available = await groups()
    except RuntimeError:
        return None
    wanted = normalise(name)
    for group, info in available.items():
        if wanted in normalise(group) or normalise(group) in wanted:
            async with httpx.AsyncClient(verify=VERIFY, timeout=10.0) as client:
                response = await client.get(f"{base()}/{token}/groups/{info['id']}")
            if response.status_code != 200:
                return None
            return (response.json().get("action") or {}).get("bri")
    return None


def _spoken_state(name: str, on: bool, bri: int | None) -> str:
    """Formats what the bridge reports after a command.

    Args:
        name (str): Room or lamp.
        on (bool): Whether it should be on.
        bri (int | None): Brightness the bridge reports, 1..254.

    Returns:
        str: Sentence for the model, with the real brightness if it is known.
    """
    if not on:
        return f"{name}: aus."
    if bri is None:
        return f"{name}: an."
    return f"{name}: an, {round((bri or 0) * 100 / 254)} Prozent."


def _percent_to_bri(percent: int) -> int:
    """Maps 1..100 percent to the bridge's 1..254.

    Args:
        percent (int): Brightness in percent.

    Returns:
        int: ``bri`` value for the bridge.
    """
    return max(1, min(254, round(int(percent) * 254 / 100)))


def _rgb_to_xy(red: int, green: int, blue: int) -> list[float]:
    """Converts an sRGB colour to the CIE xy point the bridge expects.

    Args:
        red (int): 0..255.
        green (int): 0..255.
        blue (int): 0..255.

    Returns:
        list[float]: ``[x, y]`` in 0..1.
    """
    channels = []
    for value in (red, green, blue):
        v = max(0, min(255, int(value))) / 255.0
        channels.append(((v + 0.055) / 1.055) ** 2.4 if v > 0.04045
                        else v / 12.92)
    r, g, b = channels
    x = r * 0.664511 + g * 0.154324 + b * 0.162028
    y = r * 0.283881 + g * 0.668433 + b * 0.047685
    z = r * 0.000088 + g * 0.072310 + b * 0.986039
    total = x + y + z
    if total <= 0:
        return [0.3127, 0.3290]  # white
    return [round(x / total, 4), round(y / total, 4)]


async def pair() -> str:
    """Asks the bridge for an application key.

    Must be called while the link button on the bridge is pressed.

    Returns:
        str: The key.

    Raises:
        RuntimeError: If the button was not pressed or the bridge refused.
    """
    async with httpx.AsyncClient(verify=VERIFY, timeout=10.0) as client:
        response = await client.post(
            base(), json={"devicetype": "deskcompanion#robot"})
    data = response.json()
    if isinstance(data, list) and data and "success" in data[0]:
        return data[0]["success"]["username"]
    raise RuntimeError(f"hue: {data}")


async def lights() -> dict[str, dict]:
    """Lists the lights with their state.

    Returns:
        dict[str, dict]: Name to id, on, brightness and reachability.

    Raises:
        RuntimeError: If the bridge answers with an error.
    """
    token = key()
    if not token:
        raise RuntimeError("hue: kein Schluessel, Kopplung fehlt")
    async with httpx.AsyncClient(verify=VERIFY, timeout=10.0) as client:
        response = await client.get(f"{base()}/{token}/lights")
    data = response.json()
    if isinstance(data, list):
        raise RuntimeError(f"hue: {data}")
    return {
        entry["name"]: {
            "id": ident,
            "on": entry["state"].get("on"),
            "brightness": entry["state"].get("bri"),
            "reachable": entry["state"].get("reachable", True),
        }
        for ident, entry in data.items()
    }


async def groups() -> dict[str, dict]:
    """Lists rooms and zones defined in the Hue app.

    Returns:
        dict[str, dict]: Name to id, on and reachability.

    Raises:
        RuntimeError: If the bridge answers with an error.
    """
    token = key()
    if not token:
        raise RuntimeError("hue: kein Schluessel, Kopplung fehlt")
    async with httpx.AsyncClient(verify=VERIFY, timeout=10.0) as client:
        response = await client.get(f"{base()}/{token}/groups")
    data = response.json()
    if isinstance(data, list):
        raise RuntimeError(f"hue: {data}")
    return {
        entry["name"]: {
            "id": ident,
            "on": entry["state"].get("any_on"),
        }
        for ident, entry in data.items()
    }


async def set_group(name: str, on: bool, brightness: int | None = None,
                    colour: tuple[int, int, int] | None = None) -> str:
    """Switches a whole room or zone.

    Args:
        name (str): Group name, matched case-insensitively by substring.
        on (bool): True to turn on.
        brightness (int | None): 1..100 percent.
        colour (tuple[int, int, int] | None): r,g,b.

    Returns:
        str: A sentence for the model.
    """
    token = key()
    if not token:
        return "Die Hue-Bridge ist noch nicht gekoppelt."
    try:
        available = await groups()
    except RuntimeError:
        return "Ich komme gerade nicht an die Hue-Raeume heran."

    wanted = normalise(name)
    matches = [(group, info) for group, info in available.items()
               if wanted in normalise(group) or normalise(group) in wanted]
    if not matches:
        return ""
    group_name, info = matches[0]

    body: dict = {"on": bool(on)}
    if on and brightness is not None:
        body["bri"] = _percent_to_bri(brightness)
    if on and colour is not None:
        x, y = _rgb_to_xy(*colour)
        body["xy"] = [x, y]

    async with httpx.AsyncClient(verify=VERIFY, timeout=10.0) as client:
        await client.put(f"{base()}/{token}/groups/{info['id']}/action", json=body)
        # Read back: the bridge keeps the old brightness when it is not part of
        # the command, and a wrong "brighter!" would otherwise go unnoticed.
        after = await client.get(f"{base()}/{token}/groups/{info['id']}")
    state = (after.json() if after.status_code == 200 else {}).get("action", {})
    return _spoken_state(group_name, on, state.get("bri"))


async def set_light(name: str, on: bool, brightness: int | None = None,
                    colour: tuple[int, int, int] | None = None) -> str:
    """Switches a light by name.

    Args:
        name (str): Light name, matched case-insensitively by substring.
        on (bool): True to turn on.
        brightness (int | None): 1..100 percent, only used when turning on.
        colour (tuple[int, int, int] | None): r,g,b for colour lights.

    Returns:
        str: A sentence for the model.
    """
    token = key()
    if not token:
        return "Die Hue-Bridge ist noch nicht gekoppelt."
    try:
        available = await lights()
    except RuntimeError:
        return "Ich komme gerade nicht an die Hue-Lichter heran."

    wanted = normalise(name)
    matches = [(light_name, info) for light_name, info in available.items()
               if wanted in normalise(light_name)
               or normalise(light_name) in wanted]
    if not matches:
        known = ", ".join(sorted(available)) or "keine"
        return f"Kein Hue-Licht namens '{name}'. Ich kenne: {known}."

    light_name, info = matches[0]
    if not info["reachable"]:
        return f"{light_name} ist gerade nicht erreichbar."

    body: dict = {"on": bool(on)}
    if on:
        if brightness is not None:
            body["bri"] = _percent_to_bri(brightness)
        if colour is not None:
            x, y = _rgb_to_xy(*colour)
            body["xy"] = [x, y]

    async with httpx.AsyncClient(verify=VERIFY, timeout=10.0) as client:
        await client.put(f"{base()}/{token}/lights/{info['id']}/state", json=body)
        after = await client.get(f"{base()}/{token}/lights/{info['id']}")
    state = (after.json() if after.status_code == 200 else {}).get("state", {})
    return _spoken_state(light_name, on, state.get("bri"))

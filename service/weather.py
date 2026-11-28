"""Weather for the place the robot lives, or for any place in Germany.

Open-Meteo needs no key and no account, which is why it is the provider: the
device should not depend on a signup that can expire. The same service also
geocodes place names, so "Berlin" works without a local list of cities.
"""

import os

import httpx

# The home place is local configuration: a public repository should not name
# where the family lives. `WEATHER_PLACE` is enough, it is geocoded once.
# `WEATHER_LAT`/`WEATHER_LON` skip that lookup. Read at call time, the service
# loads its `.env` after the modules are imported.
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
_places: dict[str, tuple[float, float, str] | None] = {}


def home() -> tuple[str, float, float] | None:
    """Returns the configured home place, if there is one.

    Returns:
        tuple[str, float, float] | None: Name, latitude and longitude, or None
        when ``WEATHER_PLACE`` is not set. Latitude and longitude are 0 when
        only the name is configured; the caller geocodes it then.
    """
    place = os.environ.get("WEATHER_PLACE", "").strip()
    if not place:
        return None
    latitude = float(os.environ.get("WEATHER_LAT", "0") or 0)
    longitude = float(os.environ.get("WEATHER_LON", "0") or 0)
    return place, latitude, longitude

# WMO weather codes, the ones a German autumn actually produces.
WMO = {
    0: "klar",
    1: "fast klar",
    2: "leicht bewoelkt",
    3: "bedeckt",
    45: "neblig",
    48: "Reifnebel",
    51: "leichter Nieselregen",
    53: "Nieselregen",
    55: "starker Nieselregen",
    56: "gefrerender Nieselregen",
    57: "gefrerender Nieselregen",
    61: "leichter Regen",
    63: "Regen",
    65: "starker Regen",
    66: "gefrerender Regen",
    67: "gefrerender Regen",
    71: "leichter Schneefall",
    73: "Schneefall",
    75: "starker Schneefall",
    77: "Schneegriesel",
    80: "leichte Regenschauer",
    81: "Regenschauer",
    82: "starke Regenschauer",
    85: "Schneeschauer",
    86: "starke Schneeschauer",
    95: "Gewitter",
    96: "Gewitter mit Hagel",
    99: "Gewitter mit Hagel",
}


async def locate(name: str) -> tuple[float, float, str] | None:
    """Finds a place in Germany by name.

    Args:
        name (str): The place as the child says it, for example "Berlin".

    Returns:
        tuple[float, float, str] | None: Latitude, longitude and the name to
        speak, or None if nothing in Germany matches.

    Raises:
        RuntimeError: If the geocoding service answers with an error.
    """
    key = name.strip().lower()
    if key in _places:
        return _places[key]
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(GEOCODE_URL, params={
            "name": name.strip(), "count": 5, "language": "de",
            "country": "DE",
        })
    if response.status_code != 200:
        raise RuntimeError(f"geocoding {response.status_code}")
    results = response.json().get("results") or []
    found = None
    if results:
        top = results[0]
        found = (top["latitude"], top["longitude"], top["name"])
    _places[key] = found
    return found


async def report(when: str = "heute", place: str = "") -> str:
    """Fetches the forecast and returns one speakable German sentence.

    Args:
        when (str): ``heute`` or ``morgen``.
        place (str): A place in Germany; empty means the configured home place.

    Returns:
        str: What the child should hear.

    Raises:
        RuntimeError: If the service answers with an error.
    """
    configured = home()
    if place.strip():
        found = await locate(place)
        if found is None:
            return f"Den Ort {place.strip()} finde ich in Deutschland nicht."
        latitude, longitude, name = found
    elif configured is None:
        return ("Ich weiss nicht, wo du wohnst. Nenne mir eine Stadt, dann sehe "
                "ich nach dem Wetter.")
    else:
        name, latitude, longitude = configured
        if not latitude and not longitude:
            found = await locate(name)
            if found is None:
                return ("Ich weiss nicht, wo du wohnst. Nenne mir eine Stadt, "
                        "dann sehe ich nach dem Wetter.")
            latitude, longitude, name = found

    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": latitude,
                "longitude": longitude,
                "current": "temperature_2m,weather_code",
                "daily": "temperature_2m_max,temperature_2m_min,"
                         "weather_code,precipitation_probability_max",
                "timezone": "Europe/Berlin",
                "forecast_days": 2,
            },
        )
    if response.status_code != 200:
        raise RuntimeError(f"wetter {response.status_code}")
    data = response.json()

    daily = data["daily"]
    index = 1 if when.strip().lower() == "morgen" else 0
    high = daily["temperature_2m_max"][index]
    low = daily["temperature_2m_min"][index]
    code = daily["weather_code"][index]
    rain = daily["precipitation_probability_max"][index]
    sky = WMO.get(code, "wechselhaft")

    parts = [f"{'Morgen' if index else 'Heute'} in {name}: {sky}, "
             f"zwischen {round(low)} und {round(high)} Grad."]
    if not index:
        now = data["current"]
        parts.append(f"Jetzt sind es {round(now['temperature_2m'])} Grad.")
    if rain is not None and rain >= 30:
        parts.append(f"Regenwahrscheinlichkeit {rain} Prozent.")
    return " ".join(parts)

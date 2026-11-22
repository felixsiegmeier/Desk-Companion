"""Weather for the place the robot lives.

Open-Meteo needs no key and no account, which is why it is the provider: the
device should not depend on a signup that can expire.
"""

import httpx

LATITUDE = 53.75135
LONGITUDE = 12.49249
PLACE = "Gross Wokern"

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


async def report(when: str = "heute") -> str:
    """Fetches the forecast and returns one speakable German sentence.

    Args:
        when (str): ``heute`` or ``morgen``.

    Returns:
        str: What the child should hear.

    Raises:
        RuntimeError: If the service answers with an error.
    """
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": LATITUDE,
                "longitude": LONGITUDE,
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

    parts = [f"{'Morgen' if index else 'Heute'} in {PLACE}: {sky}, "
             f"zwischen {round(low)} und {round(high)} Grad."]
    if not index:
        now = data["current"]
        parts.append(f"Jetzt sind es {round(now['temperature_2m'])} Grad.")
    if rain is not None and rain >= 30:
        parts.append(f"Regenwahrscheinlichkeit {rain} Prozent.")
    return " ".join(parts)

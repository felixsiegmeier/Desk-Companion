"""Pairs the Hue bridge once and stores the key in .env.

Press the link button on the bridge, then run this within 30 seconds.
"""

import asyncio
import os
import re
from pathlib import Path

import hue
import stt


async def main() -> None:
    """Requests a key and appends it to .env."""
    env = Path(".env")
    stt.load_env(env)
    try:
        token = await hue.pair()
    except RuntimeError as exc:
        print(exc)
        print("Knopf an der Bridge druecken und sofort nochmal starten.")
        return

    text = env.read_text(encoding="utf-8") if env.exists() else ""
    if re.search(r"^HUE_KEY=", text, re.MULTILINE):
        text = re.sub(r"^HUE_KEY=.*$", f"HUE_KEY={token}", text,
                      flags=re.MULTILINE)
    else:
        text += f"\nHUE_KEY={token}\n"
    env.write_text(text, encoding="utf-8")
    os.environ["HUE_KEY"] = token
    print(f"gekoppelt, Schluessel gespeichert ({len(token)} Zeichen)")

    lights = await hue.lights()
    for name, info in sorted(lights.items()):
        print(f"  {name}: {'an' if info['on'] else 'aus'}, "
              f"erreichbar={info['reachable']}")


if __name__ == "__main__":
    asyncio.run(main())

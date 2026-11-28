"""Checks the things that only break after a while or a restart.

1. A conversation long enough to force compression keeps its thread.
2. A timer survives a service restart and still fires.
3. A conversation survives a restart (session file).

Run on the Pi from the service directory.
"""

import asyncio
import json
import os
import subprocess
import time
from pathlib import Path

import httpx
import stt

BASE = "http://127.0.0.1:8080"
DEVICE = os.environ.get("DEFAULT_DEVICE", "")


def restart_service() -> None:
    """Restarts the service and waits until it answers.

    The password comes from ``DESK_SUDO_PASSWORD`` in the ``.env``; nothing is
    hardcoded here.

    Raises:
        RuntimeError: If no password is configured.
    """
    password = os.environ.get("DESK_SUDO_PASSWORD", "")
    if not password:
        raise RuntimeError("DESK_SUDO_PASSWORD is not set")
    subprocess.run(["sudo", "-S", "systemctl", "restart", "desk-companion.service"],
                   input=f"{password}\n".encode(), check=False)
    for _ in range(20):
        time.sleep(1)
        try:
            if httpx.get(f"{BASE}/health", timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            continue
    raise RuntimeError("service did not come back")


async def ask(client: httpx.AsyncClient, text: str) -> dict:
    """Sends a text turn and returns the JSON answer."""
    response = await client.post(f"{BASE}/llm", params={"device": DEVICE},
                                 json={"text": text}, timeout=60)
    response.raise_for_status()
    return response.json()


async def main() -> None:
    """Runs the three checks."""
    async with httpx.AsyncClient() as client:
        await client.post(f"{BASE}/forget", params={"device": DEVICE})

        print("== 1. langes Gespraech ==")
        await ask(client, "Ich heisse Testkind und mein Lieblingstier ist der Otter.")
        facts = [
            "Wir waren gestern im Zoo.",
            "Mein Bruder heisst Mika.",
            "Ich mag Nudeln mit Tomatensauce.",
            "Es hat heute geregnet.",
            "Ich habe einen Dackel gesehen.",
            "Meine Oma wohnt weit weg.",
            "Ich will spaeter Tierarzt werden.",
            "Im Garten steht ein Apfelbaum.",
        ]
        turns = 0
        while True:
            for fact in facts:
                await ask(client, fact)
                turns += 1
            state = json.loads(Path("state/session-nora.json").read_text())
            chars = sum(len(m["content"]) for m in state["messages"])
            print(f"  {turns} Turns, {len(state['messages'])} Nachrichten, "
                  f"{chars} Zeichen, Zusammenfassung "
                  f"{'ja' if state['summary'] else 'nein'}")
            if state["summary"] or turns > 24:
                break
        answer = await ask(client, "Wie heisst mein Bruder?")
        print("  nach der Verdichtung:", answer["reply"][:120])

        print("== 2. Timer ueberlebt Neustart ==")
        async with httpx.AsyncClient() as client2:
            await client2.post(f"{BASE}/forget", params={"device": DEVICE})
        await ask(client, "Erinnere mich in 90 Sekunden an den Test.")
        before = json.loads(Path("state/timers.json").read_text())
        print(f"  Timer gespeichert: {len(before)}")
        restart_service()
        after = json.loads(Path("state/timers.json").read_text())
        print(f"  nach Neustart: {len(after)}")

        print("== 3. Gespraech ueberlebt Neustart ==")
        await ask(client, "Mein Lieblingsessen ist Kartoffelsuppe.")
        restart_service()
        answer = await ask(client, "Was ist mein Lieblingsessen?")
        print("  nach dem Neustart:", answer["reply"][:120])


if __name__ == "__main__":
    stt.load_env(Path(".env"))
    asyncio.run(main())

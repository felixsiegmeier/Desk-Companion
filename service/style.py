"""Weekly tone notes, one file per child.

Reads the last week of real conversations and rewrites ``style/<device>.md``:
how to talk to this child, not what is true about her. The block is capped,
dated, and dropped line by line when it stops being confirmed, so a phase does
not harden into a trait.

Run: python style.py [--days 7] [--dry-run] [--device nora]
"""

import argparse
import asyncio
import json
import time
from pathlib import Path

import llm
import prompting

SERVICE_DIR = Path(__file__).parent
LOGS = SERVICE_DIR / "logs"
STYLE = SERVICE_DIR / "style"
PROMPTS = SERVICE_DIR / "prompts"

MAX_LINES = 8
MAX_TURNS = 80
# Fourteen turns from one afternoon are not a personality. Below these marks
# the job says so and leaves the file alone; inventing a trait from one
# conversation is worse than an empty block.
MIN_TURNS = 40
MIN_DAYS = 3

STYLE_RULES = """Du pflegst den Ton eines Familienroboters.

Du bekommst den bisherigen Ton-Block und die Gespraeche der letzten Wochen mit
einem Kind. Schreibe den Block neu.

Es geht nur darum, WIE der Roboter mit diesem Kind spricht.

Regeln:
- Schreibe in der Du-Form, als Anweisung an den Roboter: "Bei Uebertreibungen
  steigst du mit groesseren Uebertreibungen ein."
- Nur Sprache und Humor: was das Kind lustig findet, welche Art Spruch zieht,
  wie viel es am Stueck zuhoert, wann es abspringt.
- Keine Regeln, keine Grenzen, keine Sicherheitshinweise. Die stehen fest.
- Nichts ueber Technik, Geraet, Aussehen, Gedaechtnis oder Grenzen des Roboters.
- Keine Bewertung des Kindes. Nicht "sie ist frech", sondern "auf freche
  Antworten steigst du gern mit groesseren Uebertreibungen ein".
- Nichts darueber, dass du etwas nicht mehr weisst, dich erinnerst, den Faden
  verlierst oder etwas vergessen hast. Das ist Technik, kein Ton.
- Eine Zeile beschreibt ein Muster, das mehrfach vorkam, nicht einen einzelnen
  Satz aus einem Gespraech.
- Keine Fakten ueber Personen, Schule, Familie, Haustiere. Die gehoeren ins
  Gedaechtnis, nicht hierher.
- Keine Nachahmung von Dialekt, Aussprache oder Fehlern. Uebernimm den Humor,
  nicht die Worte des Kindes.
- Was in den festen Vorgaben steht, bleibt unberuehrt:
{locked}
- Jede Zeile endet mit dem Datum des letzten Gespraechs, in dem sie bestaetigt
  wurde, in Klammern, zum Beispiel (2026-11-22).
- Eine Zeile, die in den letzten 14 Tagen nicht bestaetigt wurde, faellt weg.
- Hoechstens {limit} Zeilen, kurz, eine Beobachtung pro Zeile.
- Ausgabe: nur die Liste, keine Ueberschrift, keine Erklaerung.
- Wenn das Material nicht reicht, um etwas Neues zu sagen: schreibe den
  bisherigen Block unveraendert zurueck. Wenn auch der leer ist: leere Antwort."""


def read_jsonl(path: Path) -> list[dict]:
    """Reads a JSONL file, skipping unparsable lines.

    Args:
        path (Path): File to read.

    Returns:
        list[dict]: Parsed records, empty if the file is missing.
    """
    if not path.exists():
        return []
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return records


def recent(device: str, days: int) -> list[dict]:
    """Collects a device's real conversations from the last days.

    Args:
        device (str): Device id.
        days (int): How many days back to read.

    Returns:
        list[dict]: Turn records, oldest first, without probe files.
    """
    records = []
    now = time.time()
    for offset in range(days - 1, -1, -1):
        day = time.strftime("%Y-%m-%d", time.localtime(now - offset * 86400))
        records.extend(read_jsonl(LOGS / f"turns-{day}.jsonl"))
    return [r for r in records
            if r.get("device") == device and r.get("transcript")]


def transcript_of(records: list[dict]) -> str:
    """Formats turn records as a plain dialogue, keeping the most recent ones.

    Args:
        records (list[dict]): Turn records.

    Returns:
        str: One pair of lines per exchange.
    """
    lines = []
    for rec in records[-MAX_TURNS:]:
        lines.append(f"Kind: {rec.get('transcript', '')}")
        lines.append(f"Roboter: {rec.get('reply', '')}")
    return "\n".join(lines)


def current_block(device: str) -> str:
    """Returns the style file body without its heading."""
    try:
        text = (STYLE / f"{device}.md").read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""
    return "\n".join(line for line in text.splitlines()
                     if not line.startswith("#")).strip()


async def update(device: str, records: list[dict], locked: str,
                 dry_run: bool) -> str:
    """Rewrites the tone block of one device.

    Args:
        device (str): Device id.
        records (list[dict]): That device's recent turns.
        locked (str): Fixed constraints the block must respect.
        dry_run (bool): When true, nothing is written.

    Returns:
        str: A short status line.
    """
    prompt = STYLE_RULES.format(limit=MAX_LINES, locked=locked)
    payload = (
        f"Bisheriger Ton-Block:\n{current_block(device) or '(leer)'}\n\n"
        f"Gespraeche:\n{transcript_of(records)}"
    )
    result = await llm.complete(prompt, payload, max_tokens=500, temperature=0.1)
    lines = [line.rstrip() for line in result.splitlines() if line.strip()]
    lines = lines[:MAX_LINES]

    if not lines:
        return f"{device}: nichts bestaetigt, Datei bleibt"

    body = "\n".join(f"- {line.lstrip('- ').strip()}" for line in lines)
    text = f"# Ton\n\n{body}\n"
    if dry_run:
        print(f"--- {device} ---\n{text}", flush=True)
        return f"{device}: {len(lines)} Zeilen (dry run)"
    STYLE.mkdir(exist_ok=True)
    tmp = STYLE / f"{device}.md.tmp"
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(STYLE / f"{device}.md")
    return f"{device}: {len(lines)} Zeilen"


async def main() -> None:
    """Rewrites the tone blocks for every known device."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--device", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    locked = (PROMPTS / "persona_locked.md")
    locked_text = locked.read_text(encoding="utf-8") if locked.exists() else ""

    devices = [args.device] if args.device else prompting.devices()
    for device in devices:
        records = recent(device, args.days)
        if not records:
            print(f"{device}: keine Gespraeche in {args.days} Tagen", flush=True)
            continue
        days = {rec.get("ts", "")[:10] for rec in records}
        if len(records) < MIN_TURNS or len(days) < MIN_DAYS:
            print(f"{device}: {len(records)} Turns an {len(days)} Tagen, "
                  f"zu wenig fuer ein Muster (braucht {MIN_TURNS} und "
                  f"{MIN_DAYS})", flush=True)
            continue
        print(await update(device, records, locked_text, args.dry_run), flush=True)


if __name__ == "__main__":
    import stt
    stt.load_env(Path(__file__).with_name(".env"))
    asyncio.run(main())

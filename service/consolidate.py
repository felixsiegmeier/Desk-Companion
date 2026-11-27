"""Nightly memory consolidation.

Reads yesterday's turn logs and rewrites the memory files: one per child and one
shared family memory. The model is allowed to drop contradicting or outdated
entries, which is how a trip that ended or a pet that died disappears.

Run: python consolidate.py [--date YYYY-MM-DD] [--dry-run]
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
MEMORY = SERVICE_DIR / "memory"

CHILD_RULES = """Du pflegst das Gedaechtnis eines Familienroboters.

Du bekommst das bisherige Gedaechtnis und die Gespraeche eines Tages.
Schreibe das Gedaechtnis neu.

Regeln:
- Nur dauerhafte Fakten: Personen, Vorlieben, Abneigungen, Ereignisse mit Datum,
  Veraenderungen in der Familie.
- Nichts ueber den Roboter selbst (Name, Aussehen, Regeln, Charakter). Das steht
  in der Persona und ist keine Erinnerung.
- Nichts, was der Roboter selbst gesagt, erklaert oder erzaehlt hat, und kein
  Weltwissen, das das Kind nur wiederholt hat (Tiere, Weltall, Geschichte) -
  auch nicht als "glaubt" oder "weiss". Beides laesst den Roboter denselben Fakt
  beim naechsten Mal wiederholen. Ein Interesse des Kindes darf bleiben
  ("interessiert sich fuer Tiere"), aber ohne die Beispiele des Roboters.
- Achte darauf, wer spricht. Sagt jemand "hier spricht Mika" oder "hier ist
  Papa/Mama", dann gehoert das Gesagte dieser Person, nicht dem Kind. Schreibe
  nur Fakten ueber das Kind, die das Kind selbst gesagt hat.
- Nichts wiederholen, was schon in der festen Familienbeschreibung steht.
- Weglassen, was nicht mehr gilt oder widersprochen wurde (Reise vorbei,
  Hund gestorben, Vorliebe geaendert).
- Kein Small Talk, keine Wiederholungen, keine Vermutungen.
- Jeder Punkt endet mit dem Datum in Klammern. Wenn im Gespraech kein Datum
  genannt wurde, nutze das Datum des Gespraechs.
- Hoechstens {limit} Punkte, kurze Zeilen.
- Ausgabe: nur die Liste, keine Erklaerung, keine Ueberschrift."""

FAMILY_RULES = """Du pflegst das gemeinsame Gedaechtnis einer Familie fuer zwei Kinderroboter.

Du bekommst das bisherige Familien-Gedaechtnis und die Gespraeche beider Kinder.
Schreibe es neu.

Regeln:
- Nur Fakten, die fuer die ganze Familie gelten: Reisen, Ereignisse, Anschaffungen,
  Veraenderungen (Umzug, neues Haustier, Tod eines Tieres), feste Termine.
- Nichts, was nur ein Kind betrifft. Das gehoert in dessen eigenes Gedaechtnis.
- Nichts ueber den Roboter selbst und nichts, was schon in der festen
  Familienbeschreibung steht.
- Nichts, was ein Roboter erklaert oder erzaehlt hat. Nur was die Familie selbst
  gesagt, getan oder vorhat.
- Veraltetes oder Widersprochenes weglassen.
- Jeder Punkt endet mit dem Datum in Klammern.
- Hoechstens {limit} Punkte.
- Ausgabe: nur die Liste, keine Uebersicht, keine Erklaerung."""

NOTE_RULES = """Du pflegst das Gedaechtnis eines Familienroboters.

Ein Elternteil hat eine Notiz geschrieben. Pruefe sie und pflege sie ins
Gedaechtnis ein.

Regeln:
- Nur dauerhafte Fakten aufnehmen: Personen, Vorlieben, Abneigungen, feste
  Termine, Ereignisse mit Datum, Veraenderungen in der Familie.
- Ist die Notiz dauerhaft, formuliere sie als kurze Zeile in der Art der
  bestehenden Liste, mit Datum in Klammern. Nennt die Notiz kein Datum, nutze
  {today}.
- Nichts ueber den Roboter selbst (Name, Aussehen, Regeln, Charakter).
- Widerspricht die Notiz einem alten Punkt, ersetze den alten Punkt.
- Eine einmalige Sache (eine Erinnerung, ein Termin in dieser Woche) gehoert
  nicht ins Gedaechtnis: lass sie weg.
- Alle uebrigen bestehenden Punkte bleiben erhalten.
- Hoechstens {limit} Punkte, kurze Zeilen.
- Ausgabe: nur die Liste, keine Erklaerung, keine Ueberschrift."""


def read_jsonl(path: Path) -> list[dict]:
    """Reads a JSONL file and returns the records.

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


def transcript_of(records: list[dict]) -> str:
    """Formats turn records as a plain dialogue transcript.

    Args:
        records (list[dict]): Turn records for one device.

    Returns:
        str: One line per exchange.
    """
    lines = []
    for rec in records:
        lines.append(f"Kind: {rec.get('transcript', '')}")
        lines.append(f"Roboter: {rec.get('reply', '')}")
    return "\n".join(lines)


def write_memory(path: Path, header: str, body: str) -> None:
    """Writes a memory file atomically.

    The model is told not to emit a heading, but it sometimes does; leading
    markdown headings are stripped so ``write_memory`` stays the only source of
    the file's heading and a doubled one cannot accumulate night over night.

    Args:
        path (Path): Destination file.
        header (str): Markdown heading.
        body (str): Bullet list produced by the model.
    """
    lines = [line for line in body.strip().splitlines()
             if not line.lstrip().startswith("#")]
    text = f"{header}\n\n" + "\n".join(lines).strip() + "\n"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


async def update_child(device: str, records: list[dict], dry_run: bool,
                       day: str = "") -> str:
    """Rewrites the memory file of one child.

    Args:
        device (str): Device id.
        records (list[dict]): That device's turns.
        dry_run (bool): When true, nothing is written.
        day (str): Date of the conversations, used as the default date.

    Returns:
        str: A short status line.
    """
    current = prompting.memory_for(device)
    prompt = CHILD_RULES.format(limit=30)
    fixed = (SERVICE_DIR / "prompts" / "family.md").read_text(encoding="utf-8")
    payload = (
        f"Datum der Gespraeche: {day}\n\n"
        f"Feste Familienbeschreibung (nicht wiederholen):\n{fixed}\n\n"
        f"Bisheriges Gedaechtnis:\n{current}\n\n"
        f"Gespraeche:\n{transcript_of(records)}"
    )
    result = await llm.complete(prompt, payload, max_tokens=900, temperature=0.2)
    if not dry_run:
        write_memory(MEMORY / f"{device}.md", f"# Erinnertes ueber {device.title()}", result)
    return f"{device}: {len(result.splitlines())} Zeilen, {len(records)} Turns"


async def update_family(all_records: list[dict], dry_run: bool,
                        day: str = "") -> str:
    """Rewrites the shared family memory.

    Args:
        all_records (list[dict]): Turns from every device.
        dry_run (bool): When true, nothing is written.
        day (str): Date of the conversations, used as the default date.

    Returns:
        str: A short status line.
    """
    current = prompting.family_memory()
    prompt = FAMILY_RULES.format(limit=25)
    fixed = (SERVICE_DIR / "prompts" / "family.md").read_text(encoding="utf-8")
    payload = (
        f"Datum der Gespraeche: {day}\n\n"
        f"Feste Familienbeschreibung (nicht wiederholen):\n{fixed}\n\n"
        f"Bisheriges Familien-Gedaechtnis:\n{current}\n\n"
        f"Gespraeche:\n{transcript_of(all_records)}"
    )
    result = await llm.complete(prompt, payload, max_tokens=800, temperature=0.2)
    if not dry_run:
        write_memory(MEMORY / "family.md", "# Erinnertes ueber die Familie", result)
    return f"family: {len(result.splitlines())} Zeilen, {len(all_records)} Turns"


async def update_from_note(device: str, note: str, scope: str = "child",
                           dry_run: bool = False) -> str:
    """Merges a parent's note into a memory file.

    The parent writes in plain words; the model decides whether the note is a
    lasting fact, puts it in the style of the list, and drops it when it is only
    a one-off.

    Args:
        device (str): Device id, also the child profile name.
        note (str): The note the parent wrote.
        scope (str): ``child`` for ``memory/<device>.md``, ``family`` for the
            shared ``memory/family.md``.
        dry_run (bool): When true, nothing is written.

    Returns:
        str: The rewritten bullet list from the model.
    """
    family = scope == "family"
    target = MEMORY / ("family.md" if family else f"{device}.md")
    header = ("# Erinnertes ueber die Familie" if family
              else f"# Erinnertes ueber {device.title()}")
    label = "Familien-Gedaechtnis" if family else "Gedaechtnis"
    current = prompting.family_memory() if family else prompting.memory_for(device)
    fixed = (SERVICE_DIR / "prompts" / "family.md").read_text(encoding="utf-8")
    prompt = NOTE_RULES.format(limit=25 if family else 30,
                               today=time.strftime("%Y-%m-%d"))
    payload = (
        f"Feste Familienbeschreibung (nicht wiederholen):\n{fixed}\n\n"
        f"Bisheriges {label}:\n{current}\n\n"
        f"Neue Notiz eines Elternteils:\n{note.strip()}"
    )
    result = await llm.complete(prompt, payload, max_tokens=900, temperature=0.2)
    if not dry_run:
        write_memory(target, header, result)
    return result


async def main() -> None:
    """Runs the consolidation for one day."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    day = args.date or time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
    records = read_jsonl(LOGS / f"turns-{day}.jsonl")
    # Test questions live in probes-<date>.jsonl, but a probe that slipped into
    # a turn log once ended up in memory as fact. Skip the flag as well.
    records = [r for r in records if not r.get("probe")]
    if not records:
        print(f"{day}: keine Turns, nichts zu tun", flush=True)
        return

    status = []
    for device in prompting.devices():
        own = [r for r in records if r.get("device") == device and r.get("transcript")]
        if own:
            status.append(await update_child(device, own, args.dry_run, day))

    status.append(await update_family(records, args.dry_run, day))

    line = f"{time.strftime('%Y-%m-%d %H:%M')} {day} | " + " | ".join(status)
    print(line, flush=True)
    if not args.dry_run:
        with (LOGS / "consolidate.log").open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


if __name__ == "__main__":
    stt_env = Path(__file__).with_name(".env")
    import stt
    stt.load_env(stt_env)
    asyncio.run(main())

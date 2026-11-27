"""HTTP service for the desk companion.

Two jobs: text to speech for the device and for scripts, and one endpoint that
runs a full conversation turn (speech in, speech out).

TTS is Edge TTS: free, no key, many voices. The reply is streamed while it is
still being synthesised, so playback can start before the sentence is finished.
"""

import asyncio
import os
import shutil
import struct
import subprocess
import tempfile
import time
from pathlib import Path

import edge_tts
from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, Response, StreamingResponse

import audio_level
import consolidate
import conv
import llm
import home
import json

import lights
import mqtt
import mood
import night as night_state
import notices
import patience
import paused as pause_state
import prompting
import volume as volume_state
import reminders
import speech
import timers
import stt
import turns

VENV_BIN = Path.home() / "piper-venv" / "bin"
EDGE_TTS = str(VENV_BIN / "edge-tts")
SOX = shutil.which("sox") or "/usr/bin/sox"
FFMPEG = shutil.which("ffmpeg") or ""

# name -> (edge voice, pitch)
VOICES = {
    "seraphina": ("de-DE-SeraphinaMultilingualNeural", "+30Hz"),
    "amala": ("de-DE-AmalaNeural", "+0Hz"),
    "amala_hoch": ("de-DE-AmalaNeural", "+20Hz"),
    "killian": ("de-DE-KillianNeural", "+0Hz"),
    "katja": ("de-DE-KatjaNeural", "+0Hz"),
    "katja_hoch": ("de-DE-KatjaNeural", "+40Hz"),
    "conrad": ("de-DE-ConradNeural", "+0Hz"),
    "conrad_puppe": ("de-DE-ConradNeural", "+60Hz"),
    "florian": ("de-DE-FlorianMultilingualNeural", "+50Hz"),
}

DEFAULT_VOICE = os.environ.get("COMPANION_VOICE", "seraphina")
# Kids lose patience with slow speech; 15 % faster arrived in testing and is
# cheap to undo from the environment.
TTS_RATE = speech.TTS_RATE
DEFAULT_TEXT = "Hallo! Ich bin dein Schreibtisch-Begleiter."
# Loaded by the device at boot, so they work when nothing else does.
PHRASES = {
    "offline": ("Ich komme gerade nicht an meinen Kopf heran. "
                "Frag bitte Mama oder Papa."),
    "paused": ("Ich bin gerade ausgeschaltet. Frag Mama oder Papa, wenn ich "
               "wieder an soll."),
}
TTS_TIMEOUT_S = 60
SAMPLE_RATE = speech.SAMPLE_RATE
# Spoken messages from the phone. Runtime data, not part of the repository.
MEDIA = Path(__file__).parent / "media"
WWW = Path(__file__).parent / "www"
# Debug dump of the most recent capture, always overwritten. A false trigger or
# a turn that ended too early cannot be reproduced on demand, and the level
# metrics alone cannot tell a hum from a voice: the file is the only witness.
LOGS = Path(__file__).parent / "logs"
# Messages that were announced but never fetched. The device asks for one on
# every broker connect, so a message published while it was off is not lost.
PENDING = Path(__file__).parent / "state" / "pending.json"

app = FastAPI(title="Desk Companion", version="0.2.0")

# Keep a reference to fire-and-forget tasks, otherwise the event loop may
# collect them before they finish.
_background_tasks: set[asyncio.Task] = set()


@app.on_event("startup")
async def start_background() -> None:
    """Starts the timer check and the home sensor listener."""
    pause_state.load()
    night_state.load()
    volume_state.load()
    lights.load()
    mood.load()
    timers.start(timer_fired, on_done=clear_timer_ring)
    reminders.start(reminder_announce, publish_soon)
    home.start()
    # Timers and notices that survived a restart get their marker back.
    for device in prompting.devices():
        for timer in timers.pending(device):
            left = max(0, int(timer["due"] - time.time()))
            if 0 < left <= 6 * 3600:
                asyncio.create_task(mqtt.timer(device, left, timer["seconds"]))
        # Publish both counters even when they are zero: a badge left over from
        # before a restart would otherwise stay lit forever.
        asyncio.create_task(mqtt.notice(device, notices.count(device)))
        asyncio.create_task(mqtt.reminders_soon(device, reminders.soon_count(device)))
        asyncio.create_task(mqtt.paused(device, pause_state.is_paused(device)))
        asyncio.create_task(mqtt.volume(device, volume_state.step(device)))
        asyncio.create_task(mqtt.night(device, night_state.is_on(device)))


async def _notice_if_unheard(device: str, text: str, ident: str,
                             announced_at: float) -> None:
    """Adds a notice unless the child answered the announcement.

    Args:
        device (str): Device id.
        text (str): The spoken message.
        ident (str): Stored recording.
        announced_at (float): When it was announced.
    """
    await asyncio.sleep(20)
    if conv.last_reply_at(device) > announced_at:
        print(f"notice[{device}]: heard, none stored", flush=True)
        return
    waiting = notices.add(device, text, ident)
    await mqtt.notice(device, waiting)


async def publish_soon(device: str, count: int) -> None:
    """Publishes the green reminder dot.

    Args:
        device (str): Device id.
        count (int): Reminders due within the next hours.
    """
    await mqtt.reminders_soon(device, count)


async def timer_fired(device: str, text: str) -> None:
    """Speaks a due timer and keeps it as a notice.

    Args:
        device (str): Device id.
        text (str): What the timer was set for.
    """
    await announce_text(device, text)


# The character each device speaks with, so a reminder sounds like the robot
# and not like a calendar. Only the wording; the facts stay in the note.
REMINDER_VOICE = {
    "nora": "trocken, ein bisschen grummelig, frech mit Augenzwinkern",
    "mika": "weich, geduldig, deutlich, freut sich hoerbar ueber Kleinigkeiten",
}

REMINDER_PROMPT = """Ein Familienroboter sagt einem Kind gerade eine Erinnerung an.

Vorgabe fuer den Ton: {voice}.

Regeln:
- Ein bis zwei kurze Saetze, gesprochen, wie zu einem Kind.
- Nur der Inhalt der Erinnerung. Erfinde nichts dazu: nicht, dass jemand wartet,
  nicht "morgen" oder "heute", keine Orte, keine Namen, keine Zeiten, keine
  Gegenstaende, die nicht in der Notiz stehen.
- Die Notiz ist nur ein Stichwort. Formuliere sie aus, lies sie nicht woertlich
  vor.
- Sprich das Kind hoechstens einmal mit Namen an, nicht in jeder Ansage.
- Kein Grummeln ansagen, keine Aufzaehlung, keine Sternchen, keine Emoticons,
  keine Anfuehrungszeichen, keine Rueckfrage am Ende.
- Nichts ueber dich, deinen Koerper oder deine Technik.
- Ausgabe: nur die Ansage."""


async def reminder_spoken(device: str, text: str) -> str:
    """Turns a reminder note into a spoken sentence in the robot's voice.

    Args:
        device (str): Device id, also the child's name.
        text (str): The stored note, a keyword or a short sentence.

    Returns:
        str: One or two sentences, or the note itself if the model was empty.
    """
    system = REMINDER_PROMPT.format(
        voice=REMINDER_VOICE.get(device, "freundlich und kurz"))
    user = f"Kind: {device.title()}\nErinnerung: {text.strip()}"
    spoken = (await llm.complete(system, user, max_tokens=120,
                                 temperature=0.7)).strip()
    return spoken or text


async def reminder_announce(device: str, text: str) -> None:
    """Speaks a due reminder in the robot's own words.

    Falls back to the raw note when the model call fails, so a reminder is
    never lost to a bad minute on the API.

    Args:
        device (str): Device id.
        text (str): The stored reminder text.
    """
    try:
        spoken = await reminder_spoken(device, text)
    except Exception as exc:  # noqa: BLE001
        print(f"reminder[{device}]: Sprache fehlgeschlagen: "
              f"{type(exc).__name__}: {exc}", flush=True)
        spoken = text
    await announce_text(device, spoken)


async def clear_timer_ring(device: str) -> None:
    """Tells a device that its timer ring is done.

    Args:
        device (str): Device id.
    """
    await mqtt.timer(device, 0, 1)

stt.load_env()


def render_mp3(text: str, voice: str, pitch: str, rate: str, out_path: Path) -> None:
    """Renders text to an MP3 file with Edge TTS.

    Args:
        text (str): The sentence to speak.
        voice (str): Edge voice name, e.g. ``de-DE-AmalaNeural``.
        pitch (str): Pitch offset such as ``+30Hz``.
        rate (str): Rate offset such as ``+0%``.
        out_path (Path): Where to write the MP3.

    Raises:
        RuntimeError: If Edge TTS fails or times out.
    """
    import subprocess

    cmd = [
        EDGE_TTS, "--voice", voice, "--pitch", pitch, "--rate", rate,
        "--text", text, "--write-media", str(out_path),
    ]
    result = subprocess.run(cmd, capture_output=True, timeout=TTS_TIMEOUT_S)
    if result.returncode != 0 or not out_path.exists():
        raise RuntimeError(
            result.stderr.decode("utf-8", "replace").strip() or "edge-tts failed"
        )


def mp3_to_wav(mp3_path: Path, wav_path: Path) -> None:
    """Converts an MP3 file to 22.05 kHz mono 16-bit WAV.

    Args:
        mp3_path (Path): Source file from Edge TTS.
        wav_path (Path): Destination file for the device.

    Raises:
        RuntimeError: If sox fails.
    """
    import subprocess

    cmd = [
        SOX, str(mp3_path), "-r", str(SAMPLE_RATE), "-c", "1", "-b", "16",
        str(wav_path), "highpass", "60",
        "gain", os.environ.get("TTS_GAIN_DB", "-12"),
    ]
    result = subprocess.run(cmd, capture_output=True, timeout=TTS_TIMEOUT_S)
    if result.returncode != 0 or not wav_path.exists():
        raise RuntimeError(
            result.stderr.decode("utf-8", "replace").strip() or "sox failed"
        )


def wav_header(rate: int = SAMPLE_RATE, channels: int = 1, bits: int = 16) -> bytes:
    """Builds a WAV header with unknown data length for streaming.

    Args:
        rate (int): Sample rate in Hz.
        channels (int): Channel count.
        bits (int): Bits per sample.

    Returns:
        bytes: 44-byte header with 0xFFFFFFFF sizes.
    """
    block = channels * bits // 8
    return (
        b"RIFF" + struct.pack("<I", 0xFFFFFFFF) + b"WAVE"
        + b"fmt " + struct.pack("<IHHIIHH", 16, 1, channels, rate,
                                rate * block, block, bits)
        + b"data" + struct.pack("<I", 0xFFFFFFFF)
    )


def render_wav(text: str, key: str) -> bytes:
    """Renders text to a complete WAV file.

    Args:
        text (str): What to say.
        key (str): Voice key from ``VOICES``.

    Returns:
        bytes: The WAV file content.

    Raises:
        RuntimeError: If rendering fails.
    """
    edge_voice, preset_pitch = VOICES[key]
    with tempfile.TemporaryDirectory() as tmp:
        mp3_path = Path(tmp) / "out.mp3"
        wav_path = Path(tmp) / "out.wav"
        render_mp3(text, edge_voice, preset_pitch, TTS_RATE, mp3_path)
        mp3_to_wav(mp3_path, wav_path)
        return wav_path.read_bytes()


@app.get("/health")
def health() -> dict:
    """Returns service state and the default voice."""
    return {"ok": True, "default_voice": DEFAULT_VOICE, "voices": len(VOICES)}


@app.get("/voices")
def voices() -> dict:
    """Lists every selectable voice with its Edge name and pitch."""
    return {
        "default": DEFAULT_VOICE,
        "voices": {k: {"edge": v[0], "pitch": v[1]} for k, v in VOICES.items()},
    }


@app.get("/tts")
def tts(
    text: str = Query(default=DEFAULT_TEXT, max_length=2000),
    voice: str = Query(default=""),
    pitch: str = Query(default=""),
    rate: str = Query(default=""),
) -> Response:
    """Renders text to a complete WAV file.

    Args:
        text (str): What to say.
        voice (str): Key from ``VOICES``; defaults to the service default.
        pitch (str): Overrides the voice preset, e.g. ``+20Hz``.
        rate (str): Speaking rate offset, e.g. ``-5%``.

    Returns:
        Response: ``audio/wav``, 22.05 kHz mono 16-bit.

    Raises:
        HTTPException: If the voice is unknown or rendering fails.
    """
    key = voice or DEFAULT_VOICE
    if key not in VOICES:
        raise HTTPException(status_code=404, detail=f"unknown voice '{key}'")
    edge_voice, preset_pitch = VOICES[key]

    with tempfile.TemporaryDirectory() as tmp:
        mp3_path = Path(tmp) / "out.mp3"
        wav_path = Path(tmp) / "out.wav"
        try:
            render_mp3(text, edge_voice, pitch or preset_pitch,
                       rate or TTS_RATE, mp3_path)
            mp3_to_wav(mp3_path, wav_path)
            data = wav_path.read_bytes()
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    return Response(content=data, media_type="audio/wav")


@app.post("/stt")
async def speech_to_text(file: UploadFile = File(...)) -> dict:
    """Transcribes an uploaded WAV file.

    Args:
        file (UploadFile): WAV from the device, 16 kHz mono expected.

    Returns:
        dict: ``{"text": ...}`` with the transcript.

    Raises:
        HTTPException: If the provider fails.
    """
    audio = await file.read()
    if not audio:
        raise HTTPException(status_code=400, detail="empty upload")
    try:
        text = await stt.transcribe(audio)
    except Exception as exc:  # noqa: BLE001
        print(f"stt: failed: {type(exc).__name__}: {exc}", flush=True)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"text": text, "bytes": len(audio)}


def resolve_device(device: str) -> str:
    """Returns a known device id, falling back to the default.

    Args:
        device (str): Requested device id, may be empty or unknown.

    Returns:
        str: A device that has a child profile on disk.
    """
    return device if device and prompting.known(device) else prompting.DEFAULT_DEVICE


async def _summarize_expired(device: str, messages: list[dict],
                             summary: str) -> None:
    """Summarises an expired session without blocking the next turn.

    Only the turn log and the nightly memory job read this note, so the answer
    to the child must not wait for it.

    Args:
        device (str): Device id.
        messages (list[dict]): Messages of the expired session.
        summary (str): Summary the expired session already carried.
    """
    try:
        note = await llm.summarize(messages, summary)
        turns.log(device, "[Sitzung beendet]", note)
        print(f"session[{device}]: expired conversation summarized", flush=True)
    except Exception as exc:  # noqa: BLE001 - the next turn must not care
        print(f"session[{device}]: summary failed: "
              f"{type(exc).__name__}: {exc}", flush=True)


async def prepare(device: str) -> None:
    """Starts or refreshes the session and compresses it when it gets long.

    Args:
        device (str): Device id.
    """
    _, expired = conv.get(device)
    if expired and expired["messages"]:
        print(f"session[{device}]: summarizing {len(expired['messages'])} "
              f"expired messages in background", flush=True)
        task = asyncio.create_task(
            _summarize_expired(device, expired["messages"], expired["summary"]))
        _background_tasks.add(task)
        task.add_done_callback(_background_tasks.discard)
    if conv.over_budget(device):
        dropped = conv.take_oldest(device)
        if dropped:
            note = await llm.summarize(dropped, conv.summary(device))
            conv.set_summary(device, note)


def history_for(device: str) -> list[dict]:
    """Returns the conversation history, prefixed by its running summary.

    Args:
        device (str): Device id.

    Returns:
        list[dict]: Messages ready to be sent after the system prompt.
    """
    messages = list(conv.history(device))
    if conv.summary(device):
        messages.insert(0, {
            "role": "system",
            "content": "Bisheriges Gespraech, zusammengefasst: " + conv.summary(device),
        })
    return messages


@app.post("/llm")
async def language_model(payload: dict, device: str = Query(default="")) -> dict:
    """Answers a text question without audio.

    Args:
        payload (dict): ``{"text": ...}`` and optionally ``{"history": [...]}``.

    Returns:
        dict: ``{"reply": ...}``.

    Raises:
        HTTPException: If the provider fails.
    """
    text = (payload or {}).get("text", "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="missing text")
    dev = resolve_device(device)
    await prepare(dev)
    try:
        answer = await llm.chat(text, history_for(dev),
                               prompting.system_prompt(dev))
        emotion, _colour, reply = speech.split_tag(answer)
    except Exception as exc:  # noqa: BLE001
        print(f"llm[{dev}]: failed: {type(exc).__name__}: {exc}", flush=True)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    conv.add(dev, text, reply)
    turns.log(dev, text, reply)
    return {"reply": reply, "emotion": emotion, "device": dev}


async def run_turn(audio: bytes, voice: str, device: str,
                   probe: bool = False,
                   follow_up: bool = False) -> StreamingResponse:
    """Runs one turn from raw WAV bytes.

    The response headers carry the emotion, so the device can move its face
    while the first sentence is still being synthesised. The body is the spoken
    answer, sentence by sentence.

    Args:
        audio (bytes): WAV recorded by the device.
        voice (str): Voice key; defaults to the service default.
        device (str): Device id, selects the child profile.
        probe (bool): Test question; its turn goes to the probe log.
        follow_up (bool): True when the device heard this in the latch after an
            answer, not after a button press. Night mode survives it.

    Returns:
        StreamingResponse: WAV audio of the spoken reply.

    Raises:
        HTTPException: If a stage before the first byte fails.
    """
    # A button press means the child is awake again. A follow-up from the latch
    # is a continuation, so "Danke, gute Nacht" after the night light must not
    # wake the room.
    if not follow_up and night_state.is_on(device):
        night_state.set_on(device, False)
        await mqtt.night(device, False)
    if not audio:
        raise HTTPException(status_code=400, detail="empty upload")
    key = voice or DEFAULT_VOICE
    if key not in VOICES:
        raise HTTPException(status_code=404, detail=f"unknown voice '{key}'")
    edge_voice, preset_pitch = VOICES[key]

    dev = resolve_device(device)
    started = time.monotonic()
    # The device sends 16 kHz mono 16-bit PCM behind a 44-byte header. Printing
    # the length catches a capture that ran long or lost its beginning.
    seconds = max(len(audio) - 44, 0) / 32000.0
    print(f"turn[{dev}]: start {len(audio)} bytes, {seconds:.2f} s of audio, "
          f"followup={int(follow_up)}, probe={int(probe)}", flush=True)
    # The most recent capture, always overwritten. There is no serial port on
    # the assembled device, so this is the only way to hear what the microphone
    # really got when a turn ends too early or comes back as nonsense.
    try:
        LOGS.mkdir(exist_ok=True)
        (LOGS / "last-turn.wav").write_bytes(audio)
    except OSError as exc:
        print(f"turn[{dev}]: cannot keep the capture: {exc}", flush=True)

    playable: list[dict] = []
    try:
        await prepare(dev)
        transcript = await stt.transcribe(audio)
        # Whisper continues its own hint on unclear audio, so the vocabulary can
        # come back as the transcript. That is the prompt, not the child; drop
        # it before any tool can act on it.
        if transcript and stt.is_hint_echo(transcript):
            print(f"turn[{dev}]: transcript was the decoder hint, ignored | "
                  f"{transcript!r}", flush=True)
            transcript = ""
        t_stt = time.monotonic() - started
        # An explicit "not for you" or "stop" ends the turn before the model
        # runs, so no tool can fire and the device goes straight back to idle.
        if speech.is_abort_request(transcript):
            print(f"turn[{dev}]: abgebrochen | {transcript!r}", flush=True)
            return Response(status_code=204)
        if not transcript and follow_up:
            # The latch heard something that was not speech: a noise burst, or
            # the room still ringing from the last answer. Say nothing.
            print(f"turn[{dev}]: follow-up without speech, ignored", flush=True)
            return Response(status_code=204)
        if follow_up and transcript:
            # A non-empty transcript is not proof of speech: Whisper invents
            # "Vielen Dank." on near-silence, and one such turn fed the next
            # latch for thirteen rounds. Measure the audio before the model
            # runs; the level line is the tuning data for the threshold.
            asked, level = audio_level.has_speech(audio)
            print(f"turn[{dev}]: follow-up level peak={level['peak']:.0f} "
                  f"voiced={level['voiced_ms']}/{level['duration_ms']} ms "
                  f"bar={level['threshold']:.0f} "
                  f"{'ok' if asked else 'no speech, ignored'} | {transcript!r}",
                  flush=True)
            if not asked:
                return Response(status_code=204)
        if not transcript:
            transcript = ""
            emotion = "neutral"
            spoken = speech.Plain("Ich habe dich nicht verstanden.",
                                  edge_voice, preset_pitch)
        else:
            system = prompting.system_prompt(dev)
            # A notice younger than this was just spoken; repeating it in the
            # same answer is noise.
            # Messages with a recording are played before the answer; only
            # ones without audio are described.
            playable = notices.playback(dev)
            spoken_notices = [item for item in notices.peek(dev, min_age_s=25)
                              if not item.get("ident")]
            if spoken_notices:
                lines = "; ".join(f"{item['ts']} Uhr: {item['text']}"
                                  for item in spoken_notices)
                system += (f"\n\n# Wartende Meldungen\n{lines}\n"
                           "Sage am Ende der Antwort, was darin steht, nicht nur "
                           "dass etwas wartet.")
            # The model had no way to know about a running timer and told the
            # child there was none while the ring was on the screen. Reminders
            # could be listed, timers not.
            running = timers.pending(dev)
            if running:
                clock = time.time()
                lines = "; ".join(
                    f"noch {int(max(0, item['due'] - clock)) // 60} Minuten "
                    f"{int(max(0, item['due'] - clock)) % 60} Sekunden: "
                    f"{item['text']}" for item in running)
                system += (f"\n\n# Laufende Timer\n{lines}\n"
                           "Nenne einen Timer nur, wenn das Kind danach fragt. "
                           "Behaupte nie, es laufe keiner.")
            # What is actually true about the device right now. Without it the
            # model reconstructed the state from its own old sentences and told
            # a child there was no timer while the ring was on the screen.
            state = [f"Nachtmodus: {'an' if night_state.is_on(dev) else 'aus'}",
                     f"Lautstaerke: {volume_state.step(dev)} von "
                     f"{volume_state.MAX_STEP}"]
            strip = lights.active(dev)
            if strip:
                names = ", ".join(mqtt.colour_name(rgb) for rgb in strip["table"])
                rest = int(strip["expires"] - time.time())
                state.insert(0, f"Deine Leiste: {names} mit "
                                f"{int(strip['level'] * 100)} Prozent, noch "
                                f"{max(0, rest)} Sekunden")
            else:
                state.insert(0, "Deine Leiste: keine eigene Farbe gesetzt")
            system += ("\n\n# Dein Zustand\n"
                       + "\n".join(f"- {line}" for line in state)
                       + "\nDas ist der echte Zustand dieses Geraets. Nenne ihn "
                         "nur, wenn das Kind danach fragt, und widersprich ihm "
                         "nie.")
            try:
                # A colour of its own, now and then. The model names the colour
                # in its tag, the budget here decides whether it is honoured.
                allowed = mood.begin_turn(dev) and not night_state.is_on(dev)
                if allowed:
                    system += f"\n\n{mood.NOTE}"
                emotion, colour, spoken = await speech.open_answer(
                    transcript, history_for(dev), system,
                    dev, edge_voice, preset_pitch,
                    max_tokens=speech.answer_tokens(transcript),
                    intro=[str(MEDIA / item["ident"]) for item in playable])
                name = mqtt.resolve(colour) if allowed else ""
                if name:
                    # Only now: a declined turn raised above, and an answer
                    # nobody hears should not leave a colour behind either.
                    await mqtt.set_light(dev, [name], 1.0, mood.SECONDS,
                                         remember=False)
            except speech.Aborted:
                # Not addressed to the robot: stay silent, keep the session and
                # the waiting notices as they are.
                print(f"turn[{dev}]: abgebrochen | {transcript!r}", flush=True)
                return Response(status_code=204)
        t_llm = time.monotonic() - started
    except Exception as exc:  # noqa: BLE001
        print(f"turn[{dev}]: failed: {type(exc).__name__}: {exc}", flush=True)
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    async def body():
        """Streams the WAV header, the answer, and records the turn."""
        sent = 0
        try:
            yield wav_header()
            sent += 44
            async for block in spoken.pcm():
                sent += len(block)
                yield block
        finally:
            text = spoken.text
            # Exactly one outcome line per turn, whatever happened: a turn that
            # produced no text used to leave no trace at all.
            outcome = "ok" if text and sent > 44 else "empty"
            # Cached prompt tokens make the cost visible: the persona prompt is
            # cached when the marker is on, so "cache" should be near the prompt
            # size after the first turn of a burst.
            usage = getattr(spoken, "usage", {}) or {}
            details = usage.get("prompt_tokens_details") or {}
            cached = details.get("cached_tokens")
            if cached is None:
                cached = (usage.get("opencode", {})
                          .get("tokens", {}).get("cache_read", 0))
            # "finish=length" means the model hit its token cap: the answer was
            # cut, and the tail was dropped rather than spoken. Without this the
            # only symptom was a reply ending in a half word.
            finish = getattr(spoken, "finish_reason", "") or ""
            print(f"turn[{dev}]: {outcome} stt={t_stt:.2f}s "
                  f"first={t_llm - t_stt:.2f}s audio_out={sent} B "
                  f"in={usage.get('prompt_tokens', '?')} "
                  f"out={usage.get('completion_tokens', '?')} cache={cached} "
                  f"finish={finish or '?'} | "
                  f"{transcript!r} -> {text!r}", flush=True)
            if text:
                turns.log(dev, transcript, text, probe=probe,
                          stt_s=round(t_stt, 2),
                          llm_s=round(t_llm - t_stt, 2))
                if not probe:
                    # A probe is a test question, not part of the child's
                    # conversation. Keep it out of the session as well as out
                    # of the memory log.
                    conv.add(dev, transcript, text,
                             tool_note="; ".join(spoken.actions))
                    # Played messages are done; the rest waits for a turn that
                    # actually passes them on.
                    for item in playable:
                        notices.drop(item.get("ident", ""))
                    notices.deliver(dev, text)
                    await mqtt.notice(dev, notices.count(dev))

    # Two turns in a row that had to ask back mean nobody is talking to the
    # robot: speech from the next room reaches the latch as word salad, and
    # every answer used to re-arm it. Tell the device to stop following up; the
    # button still wakes it. A button press starts a fresh count.
    if not follow_up:
        patience.reset(dev)
    if not transcript or emotion == "unklar":
        exhausted = patience.note_unclear(dev)
    else:
        patience.reset(dev)
        exhausted = False
    headers = {"X-Emotion": emotion}
    if exhausted:
        print(f"turn[{dev}]: patience spent after {patience.streak(dev)} "
              f"unclear turns, no more follow-up", flush=True)
        headers["X-Listen"] = "stop"

    return StreamingResponse(body(), media_type="audio/wav",
                             headers=headers)


@app.get("/device_event")
async def device_event(device: str = "", result: str = "",
                       baseline: float = 0.0, wake: float = 0.0,
                       peak: float = 0.0, last: float = 0.0,
                       loudest: float = 0.0, settled: int = 0,
                       trig: int = -1, trace: str = "") -> dict:
    """Logs one event from the device, such as how a latch ended.

    Args:
        device (str): Device id, may be empty or unknown.
        result (str): ``none`` when the latch expired, ``follow-up`` when the
            child answered.
        baseline (float): Quiet after the last turn, rms.
        wake (float): Start threshold of the latch, rms.
        peak (float): Loudest 1.5 s mean of the current turn, rms.
        last (float): Level of the last frame, rms.
        loudest (float): Loudest frame of the latch, rms.
        settled (int): Milliseconds until the reply's tail had settled.
        trig (int): Index in ``trace`` where the turn started, -1 for none.
        trace (str): Level of the microphone every 100 ms from the moment it
            was armed after the reply, comma separated. Sample 0 is the
            speaker's ring; the jump that opens a turn is visible here.

    Returns:
        dict: ``{"ok": True}``.
    """
    dev = resolve_device(device)
    print(f"event[{dev}]: latch={result[:20]} baseline={baseline:.0f} "
          f"wake={wake:.0f} peak={peak:.0f} loudest={loudest:.0f} "
          f"last={last:.0f} settled_ms={settled} trig={trig}", flush=True)
    if trace:
        print(f"event[{dev}]: trace={trace}", flush=True)
    return {"ok": True}


@app.post("/turn")
async def turn(
    file: UploadFile = File(...),
    voice: str = Query(default=""),
    device: str = Query(default=""),
) -> StreamingResponse:
    """Runs one conversation turn from a multipart upload.

    Args:
        file (UploadFile): WAV recorded by the device.
        voice (str): Voice key; defaults to the service default.
        device (str): Device id.

    Returns:
        StreamingResponse: WAV audio of the spoken reply.
    """
    return await run_turn(await file.read(), voice, device)


@app.post("/turn_raw")
async def turn_raw(
    request: Request,
    voice: str = Query(default=""),
    device: str = Query(default=""),
    probe: int = Query(default=0),
    followup: int = Query(default=0),
) -> StreamingResponse:
    """Runs one conversation turn from a raw WAV body.

    The device sends the WAV as the request body, which avoids building a
    multipart request on the microcontroller.

    Args:
        request (Request): Raw HTTP request.
        voice (str): Voice key; defaults to the service default.
        device (str): Device id.
        probe (int): 1 keeps the turn out of the real conversation log.
        followup (int): 1 when the turn started in the latch, not at the button.

    Returns:
        StreamingResponse: WAV audio of the spoken reply.
    """
    return await run_turn(await request.body(), voice, device,
                          probe=bool(probe), follow_up=bool(followup))


def _read_pending() -> dict:
    """Returns the pending messages per device."""
    try:
        data = json.loads(PENDING.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_pending(data: dict) -> None:
    """Writes the pending messages atomically.

    Args:
        data (dict): Device id to list of message ids.
    """
    PENDING.parent.mkdir(exist_ok=True)
    tmp = PENDING.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(PENDING)


def add_pending(device: str, ident: str) -> None:
    """Remembers a message until a device fetches it.

    Args:
        device (str): Device id.
        ident (str): Message id.
    """
    data = _read_pending()
    data.setdefault(device, []).append(ident)
    _write_pending(data)


def drop_pending(ident: str) -> None:
    """Forgets a fetched message, whichever device it was for.

    Args:
        ident (str): Message id.
    """
    data = _read_pending()
    for device in list(data):
        if ident in data[device]:
            data[device].remove(ident)
            if not data[device]:
                data.pop(device)
    _write_pending(data)


async def announce_text(dev: str, text: str, voice: str = "") -> str:
    """Renders a text and announces it to a device.

    Args:
        dev (str): Device id.
        text (str): What to say.
        voice (str): Voice key, defaults to the service default.

    Returns:
        str: The stored message id.
    """
    key = voice or DEFAULT_VOICE
    edge_voice, preset_pitch = VOICES[key]
    MEDIA.mkdir(exist_ok=True)
    prune_media()
    ident = f"say-{int(time.time() * 1000)}.wav"
    mp3 = MEDIA / f"{ident}.mp3"
    render_mp3(text, edge_voice, preset_pitch, TTS_RATE, mp3)
    mp3_to_wav(mp3, MEDIA / ident)
    mp3.unlink(missing_ok=True)
    add_pending(dev, ident)
    conv.add_announcement(dev, text)
    await mqtt.announce(dev, ident)
    # Only if nobody answers within the next seconds does it become a notice.
    asyncio.create_task(_notice_if_unheard(dev, text, ident, time.time()))
    print(f"say[{dev}]: -> {ident}", flush=True)
    return ident


def prune_media() -> None:
    """Deletes stored messages older than a day."""
    cutoff = time.time() - 86400
    for item in MEDIA.glob("say-*.wav"):
        if item.stat().st_mtime < cutoff:
            item.unlink(missing_ok=True)


def to_wav(source: Path, target: Path) -> None:
    """Converts any recording into 22.05 kHz mono WAV.

    The phone records m4a, which sox cannot read, so ffmpeg does the decoding
    and levels the recording to a comfortable volume.

    Args:
        source (Path): Uploaded file.
        target (Path): Where to write the WAV.

    Raises:
        RuntimeError: If the converter is missing or fails.
    """
    if FFMPEG:
        cmd = [
            FFMPEG, "-y", "-t", "60", "-i", str(source), "-ac", "1",
            "-ar", str(SAMPLE_RATE), "-af",
            "highpass=f=60,loudnorm=I=-16:TP=-3:LRA=11", str(target),
        ]
    elif source.suffix.lower() in (".wav", ".mp3", ".ogg", ".flac"):
        cmd = [SOX, str(source), "-r", str(SAMPLE_RATE), "-c", "1", "-b", "16",
               str(target), "highpass", "60", "norm", "-3"]
    else:
        raise RuntimeError("kein ffmpeg auf dem Pi")
    result = subprocess.run(cmd, capture_output=True, timeout=TTS_TIMEOUT_S)
    if result.returncode != 0 or not target.exists():
        raise RuntimeError(
            result.stderr.decode("utf-8", "replace").strip()[:200] or "Konverter fehlgeschlagen"
        )


@app.post("/say")
async def say(voice: str = Query(default=""), device: str = Query(default=""),
              text: str = Query(default="")) -> dict:
    """Speaks a message on a device.

    The audio is stored and announced over MQTT. The device fetches it with a
    GET, so a long story is streamed instead of pushed through the broker.

    Args:
        voice (str): Voice key; defaults to the service default.
        device (str): Device id.
        text (str): What to say.

    Returns:
        dict: ``{"ok": true, "id": ...}``.

    Raises:
        HTTPException: If the text is empty or rendering fails.
    """
    if not text.strip():
        raise HTTPException(status_code=400, detail="missing text")
    key = voice or DEFAULT_VOICE
    if key not in VOICES:
        raise HTTPException(status_code=404, detail=f"unknown voice '{key}'")
    dev = resolve_device(device)

    try:
        ident = await announce_text(dev, text, key)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    print(f"say[{dev}]: {len(text)} characters -> {ident}", flush=True)
    return {"ok": True, "id": ident, "device": dev}


@app.get("/say/pending")
def say_pending(device: str = Query(default="")) -> Response:
    """Returns the oldest unfetched message of a device, if any.

    The device asks for this after every broker connect, which is how a message
    published while it was off still arrives.

    Args:
        device (str): Device id.

    Returns:
        Response: The WAV, or 204 when nothing is waiting.
    """
    dev = resolve_device(device)
    data = _read_pending()
    waiting = data.get(dev) or []
    if not waiting:
        return Response(status_code=204)
    ident = waiting[0]
    drop_pending(ident)
    path = MEDIA / ident

    async def body():
        """Yields the message in blocks, chunked like every other stream."""
        with path.open("rb") as handle:
            while True:
                block = handle.read(8192)
                if not block:
                    break
                yield block

    # Must be chunked: the device decodes chunked bodies and would read a
    # Content-Length response as audio garbage.
    return StreamingResponse(body(), media_type="audio/wav")


@app.get("/say/{ident}")
def say_audio(ident: str) -> StreamingResponse:
    """Streams a stored message to a device.

    Chunked on purpose: the device already decodes chunked replies for a
    conversation, so one reader covers both.

    Args:
        ident (str): File name returned by ``POST /say``.

    Returns:
        StreamingResponse: ``audio/wav``.

    Raises:
        HTTPException: If the file does not exist.
    """
    path = MEDIA / Path(ident).name
    if not path.exists():
        raise HTTPException(status_code=404, detail="unknown message")
    drop_pending(ident)

    async def body():
        """Yields the file in blocks."""
        with path.open("rb") as handle:
            while True:
                block = handle.read(8192)
                if not block:
                    break
                yield block

    return StreamingResponse(body(), media_type="audio/wav")


@app.get("/phrase/{name}")
def phrase(name: str) -> StreamingResponse:
    """Returns a fixed sentence the device keeps in memory.

    Rendered once and kept on disk: the device asks for these at boot and plays
    them exactly when nothing else works.

    Args:
        name (str): ``offline`` or ``paused``.

    Returns:
        StreamingResponse: ``audio/wav``, chunked like every other stream.

    Raises:
        HTTPException: If the name is not one of the known phrases.
    """
    text = PHRASES.get(name)
    if text is None:
        raise HTTPException(status_code=404, detail="unknown phrase")

    path = MEDIA / f"phrase-{name}.wav"
    if not path.exists():
        MEDIA.mkdir(exist_ok=True)
        edge_voice, preset_pitch = VOICES[DEFAULT_VOICE]
        mp3 = MEDIA / f"phrase-{name}.mp3"
        render_mp3(text, edge_voice, preset_pitch, TTS_RATE, mp3)
        mp3_to_wav(mp3, path)
        mp3.unlink(missing_ok=True)

    async def body():
        """Yields the file in blocks."""
        with path.open("rb") as handle:
            while True:
                block = handle.read(8192)
                if not block:
                    break
                yield block

    return StreamingResponse(body(), media_type="audio/wav")


@app.get("/app", response_class=HTMLResponse)
def mobile_app() -> str:
    """Returns the phone page.

    Returns:
        str: The HTML from ``www/app.html``.
    """
    return (WWW / "app.html").read_text(encoding="utf-8")


@app.post("/light")
async def light(device: str = Query(default=""),
                colors: str = Query(default="weiss"),
                rgb: str = Query(default=""),
                level: float = Query(default=1.0),
                seconds: int = Query(default=60)) -> dict:
    """Sets the LED strip from the phone page.

    Args:
        device (str): Device id.
        colors (str): Comma separated colour names.
        rgb (str): Free colour as ``r,g,b``; wins over ``colors``.
        level (float): Brightness 0..1.
        seconds (int): Duration, capped at ``mqtt.MAX_SECONDS``.

    Returns:
        dict: ``{"ok": true, ...}``.

    Raises:
        HTTPException: If ``rgb`` cannot be parsed.
    """
    dev = resolve_device(device)
    if rgb:
        try:
            red, green, blue = (int(part) for part in rgb.split(","))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="rgb needs r,g,b") from exc
        result = await mqtt.set_light_rgb(dev, (red, green, blue), level, seconds)
    else:
        names = [name.strip() for name in colors.split(",") if name.strip()]
        result = await mqtt.set_light(dev, names or ["weiss"], level, seconds)
    return {"ok": True, "device": dev, "result": result}


@app.post("/say_audio")
async def say_audio(file: UploadFile = File(...),
                    device: str = Query(default="")) -> dict:
    """Speaks a recording from the phone.

    Args:
        file (UploadFile): Recording, any format the converter understands.
        device (str): Device id.

    Returns:
        dict: ``{"ok": true, "id": ...}``.

    Raises:
        HTTPException: If the upload is empty or conversion fails.
    """
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="empty upload")
    dev = resolve_device(device)
    MEDIA.mkdir(exist_ok=True)
    prune_media()
    ident = f"say-{int(time.time() * 1000)}.wav"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            suffix = Path(file.filename or "recording").suffix or ".m4a"
            source = Path(tmp) / f"source{suffix}"
            source.write_bytes(raw)
            to_wav(source, MEDIA / ident)
        await mqtt.announce(dev, ident)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    print(f"say[{dev}]: recording {len(raw)} bytes -> {ident}", flush=True)
    return {"ok": True, "id": ident, "device": dev}


@app.post("/pause")
async def set_pause(device: str = Query(default=""),
                    on: int = Query(default=1)) -> dict:
    """Pauses or wakes a device.

    Args:
        device (str): Device id.
        on (int): 1 to pause, 0 to wake.

    Returns:
        dict: ``{"ok": true, "paused": ...}``.
    """
    dev = resolve_device(device)
    state = pause_state.set_paused(dev, bool(on))
    await mqtt.paused(dev, state)
    print(f"pause[{dev}]: {'an' if state else 'aus'}", flush=True)
    return {"ok": True, "device": dev, "paused": state}


@app.get("/pause")
def get_pause(device: str = Query(default="")) -> dict:
    """Returns whether a device is paused.

    Args:
        device (str): Device id.

    Returns:
        dict: ``{"paused": ...}``.
    """
    dev = resolve_device(device)
    return {"device": dev, "paused": pause_state.is_paused(dev)}


@app.post("/volume")
async def set_volume_endpoint(device: str = Query(default=""),
                              step: int = Query(default=8)) -> dict:
    """Sets the loudness of a device.

    Args:
        device (str): Device id.
        step (int): 0 silent to 10 full.

    Returns:
        dict: ``{"ok": true, "step": ...}``.
    """
    dev = resolve_device(device)
    value = volume_state.set_step(dev, step)
    await mqtt.volume(dev, value)
    print(f"volume[{dev}]: {value}", flush=True)
    return {"ok": True, "device": dev, "step": value}


@app.get("/volume")
def get_volume(device: str = Query(default="")) -> dict:
    """Returns the loudness of a device.

    Args:
        device (str): Device id.

    Returns:
        dict: ``{"step": ..., "max": 10}``.
    """
    dev = resolve_device(device)
    return {"device": dev, "step": volume_state.step(dev),
            "max": volume_state.MAX_STEP}


@app.post("/night")
async def set_night(device: str = Query(default=""), on: int = Query(default=1)) -> dict:
    """Switches night mode for a device.

    Args:
        device (str): Device id.
        on (int): 1 to dim down, 0 to wake.

    Returns:
        dict: ``{"ok": true, "night": ...}``.
    """
    dev = resolve_device(device)
    state = night_state.set_on(dev, bool(on))
    await mqtt.night(dev, state)
    print(f"night[{dev}]: {'an' if state else 'aus'}", flush=True)
    return {"ok": True, "device": dev, "night": state}


@app.get("/night")
def get_night(device: str = Query(default="")) -> dict:
    """Returns whether a device is in night mode.

    Args:
        device (str): Device id.

    Returns:
        dict: ``{"night": ...}``.
    """
    dev = resolve_device(device)
    return {"device": dev, "night": night_state.is_on(dev)}


@app.post("/nightlight")
async def nightlight(device: str = Query(default=""),
                     minutes: int = Query(default=15)) -> dict:
    """Turns the strip into a dim warm light for a while.

    Args:
        device (str): Device id.
        minutes (int): Duration, clamped to 1..120.

    Returns:
        dict: ``{"ok": true, "minutes": ..., "night": true}``.
    """
    dev = resolve_device(device)
    # A night light is the sleep case: the face goes dark, the strip stays warm.
    night_state.set_on(dev, True)
    await mqtt.night(dev, True)
    result = await mqtt.night_light(dev, minutes)
    print(f"nightlight[{dev}]: {result}", flush=True)
    return {"ok": True, "device": dev, "minutes": max(1, min(120, minutes)),
            "night": True}


@app.get("/turns")
def list_turns(device: str = Query(default=""),
               n: int = Query(default=20)) -> dict:
    """Returns the last finished conversations of a device.

    Reads the turn log, which holds what was said and what the robot answered.
    Probes live in their own files and never appear here. Nothing is evaluated;
    this is the view a parent asks for.

    Args:
        device (str): Device id.
        n (int): How many turns, clamped to 1..100.

    Returns:
        dict: ``{"device": ..., "turns": [{"ts", "said", "reply"}, ...]}``.
    """
    dev = resolve_device(device)
    limit = max(1, min(100, n))
    rows: list[dict] = []
    for path in sorted(Path("logs").glob("turns-*.jsonl"), reverse=True):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            if len(rows) >= limit:
                break
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if record.get("device") != dev:
                continue
            rows.append({"ts": record.get("ts", ""),
                         "said": record.get("transcript", ""),
                         "reply": record.get("reply", "")})
        if len(rows) >= limit:
            break
    rows.reverse()
    return {"device": dev, "turns": rows}


@app.get("/reminders")
def list_reminders(device: str = Query(default="")) -> dict:
    """Returns the reminders of a device, earliest first.

    Args:
        device (str): Device id.

    Returns:
        dict: ``{"device": ..., "reminders": [{"id", "text", "due", "clock"}]}``.
    """
    dev = resolve_device(device)
    rows = []
    for item in reminders.for_device(dev):
        rows.append({
            "id": item["id"],
            "text": item["text"],
            "due": item["due"],
            "clock": time.strftime("%a %d.%m. %H:%M",
                                   time.localtime(item["due"])),
        })
    return {"device": dev, "reminders": rows}


@app.post("/reminders")
async def add_reminder(device: str = Query(default=""),
                       text: str = Query(default=""),
                       at: str = Query(default="")) -> dict:
    """Stores a reminder set from the phone page.

    Args:
        device (str): Device id.
        text (str): What the robot should say when it is due.
        at (str): Local time as ``YYYY-MM-DDTHH:MM``.

    Returns:
        dict: ``{"ok": true, "device": ..., "id": ...}``.

    Raises:
        HTTPException: If the text is missing or the time is malformed.
    """
    dev = resolve_device(device)
    if not text.strip():
        raise HTTPException(status_code=400, detail="missing text")
    try:
        due = time.mktime(time.strptime(at, "%Y-%m-%dT%H:%M"))
    except ValueError as exc:
        raise HTTPException(status_code=400,
                            detail="at needs YYYY-MM-DDTHH:MM") from exc
    reminder = reminders.add(dev, text, due)
    await publish_soon(dev, reminders.soon_count(dev))
    print(f"reminder[{dev}]: {reminder['text']!r} at {at}", flush=True)
    return {"ok": True, "device": dev, "id": reminder["id"]}


@app.post("/reminders/delete")
async def delete_reminder(device: str = Query(default=""),
                          which: str = Query(default="")) -> dict:
    """Removes one reminder or all of them.

    Args:
        device (str): Device id.
        which (str): Id, time ("08:00") or a word from the text; empty for all.

    Returns:
        dict: ``{"ok": true, "device": ..., "removed": n}``.
    """
    dev = resolve_device(device)
    removed = reminders.delete(dev, which)
    await publish_soon(dev, reminders.soon_count(dev))
    print(f"reminder[{dev}]: {len(removed)} entfernt", flush=True)
    return {"ok": True, "device": dev, "removed": len(removed)}


@app.get("/memory")
def get_memory(device: str = Query(default="")) -> dict:
    """Returns the learned memory of a device and the shared family memory.

    Args:
        device (str): Device id.

    Returns:
        dict: ``{"device": ..., "text": ..., "family": ...}``.
    """
    dev = resolve_device(device)
    return {"device": dev, "text": prompting.memory_for(dev),
            "family": prompting.family_memory()}


@app.post("/memory")
async def add_memory(device: str = Query(default=""),
                     note: str = Query(default=""),
                     scope: str = Query(default="child")) -> dict:
    """Adds a parent's note to a memory, rewritten by the model.

    The model decides whether the note is a lasting fact and merges it into the
    list. A one-off note is dropped. See ``consolidate.update_from_note``.

    Args:
        device (str): Device id.
        note (str): What the parent wrote.
        scope (str): ``child`` for this device, ``family`` for both.

    Returns:
        dict: ``{"ok": true, "device": ..., "scope": ..., "text": ...}``.

    Raises:
        HTTPException: If the note is empty or the model call failed.
    """
    dev = resolve_device(device)
    if not note.strip():
        raise HTTPException(status_code=400, detail="missing note")
    try:
        text = await consolidate.update_from_note(dev, note, scope)
    except Exception as exc:  # noqa: BLE001
        print(f"memory[{dev}]: failed: {type(exc).__name__}: {exc}", flush=True)
        raise HTTPException(status_code=502, detail="memory not updated") from exc
    print(f"memory[{dev}]: Notiz aufgenommen ({scope}, {len(note)} Zeichen)",
          flush=True)
    return {"ok": True, "device": dev, "scope": scope, "text": text}


@app.post("/forget")
def forget(device: str = Query(default="")) -> dict:
    """Ends the current conversation of a device.

    Args:
        device (str): Device id.

    Returns:
        dict: ``{"ok": true, "device": ...}``.
    """
    dev = resolve_device(device)
    conv.reset(dev)
    print(f"session[{dev}]: cleared on request", flush=True)
    return {"ok": True, "device": dev}


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    """Returns a small page to audition every voice in the browser."""
    buttons = "".join(
        f'<button onclick="play(\'{key}\')">{key}</button>' for key in VOICES
    )
    return f"""<!doctype html>
<html lang="de"><head><meta charset="utf-8">
<title>Desk Companion Stimmen</title>
<style>
body{{font-family:system-ui,sans-serif;background:#111;color:#ddd;padding:2rem;max-width:40rem;margin:auto}}
button{{font-size:1rem;padding:.5rem .9rem;margin:.25rem;border-radius:.5rem;border:1px solid #444;background:#222;color:#eee;cursor:pointer}}
button:hover{{background:#333}}
input{{width:100%;padding:.6rem;font-size:1rem;background:#1b1b1b;color:#eee;border:1px solid #444;border-radius:.5rem}}
small{{color:#888}}
</style></head><body>
<h1>Desk Companion</h1>
<p><small>Stimme antippen, Text wird gesprochen. Standard: {DEFAULT_VOICE}</small></p>
<input id="text" value="{DEFAULT_TEXT}">
<p>{buttons}<button onclick="play('')">default</button></p>
<audio id="player" controls style="width:100%;margin-top:1rem"></audio>
<script>
function play(voice) {{
  const text = document.getElementById('text').value;
  const url = '/tts?text=' + encodeURIComponent(text) + (voice ? '&voice=' + voice : '');
  const p = document.getElementById('player');
  p.src = url;
  p.play();
}}
</script>
</body></html>"""

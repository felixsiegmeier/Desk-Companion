"""Turns a streamed model answer into sentences and audio.

The model answers in plain text and starts with an emotion tag on its own line::

    [freude]
    Na gut, wenn's sein muss. Ich mag Regen eigentlich.

The tag is read before the first byte of the response is sent, so the device can
set its face from the ``X-Emotion`` header while the audio is still being made.
The text itself stays plain: no JSON to parse, nothing that can break the turn.

One Edge TTS request per sentence, fed through sox. A single request for the
whole reply would delay the first sound until the last sentence exists;
per sentence the first sound arrives as soon as the first sentence is written.
Small sentences are joined with the next one because each request costs about a
second of startup, which would otherwise leave a hole.
"""

import asyncio
import os
from typing import AsyncIterator

import edge_tts

SAMPLE_RATE = 22050
TTS_RATE = os.environ.get("TTS_RATE", "+10%")
SOX = "/usr/bin/sox"

# Must match ui::Emotion in the firmware. Unknown tags fall back to neutral.
EMOTIONS = (
    "neutral",
    "freude",
    "neugierig",
    "ueberrascht",
    "nachdenklich",
    "traurig",
    "frech",
)

SENTENCE_END = ".!?…"
MIN_SENTENCE = 28   # below this, merge with the next sentence
MAX_SENTENCE = 220  # no punctuation for this long: cut at a comma or space
MAX_TAG = 24        # a tag longer than this is not a tag

_PAUSE_MS = {".": 300, "!": 380, "?": 520, "…": 450, ",": 120}
_DEFAULT_PAUSE_MS = 300


def pause_ms(text: str) -> int:
    """Returns the pause after a sentence, from its last character.

    Args:
        text (str): The spoken sentence.

    Returns:
        int: Silence in milliseconds.
    """
    stripped = text.rstrip().rstrip('"»“')
    return _PAUSE_MS.get(stripped[-1:], _DEFAULT_PAUSE_MS)


def silence(ms: int) -> bytes:
    """Returns silence as 16-bit mono PCM.

    Args:
        ms (int): Length in milliseconds.

    Returns:
        bytes: Zeroed PCM at ``SAMPLE_RATE``.
    """
    return bytes(int(SAMPLE_RATE * ms / 1000) * 2)


def sentence_end(buffer: str) -> int:
    """Finds the first place where the buffer holds a complete sentence.

    Args:
        buffer (str): Text read so far.

    Returns:
        int: Index just past the sentence end, or 0 if the buffer must grow.
    """
    for index, char in enumerate(buffer):
        if char in SENTENCE_END and index + 1 >= MIN_SENTENCE:
            return index + 1
    if len(buffer) >= MAX_SENTENCE:
        for mark in (", ", " "):
            cut = buffer.rfind(mark, 0, MAX_SENTENCE)
            if cut > 0:
                return cut + 1
    return 0


class Spoken:
    """Streams one answer as PCM, sentence by sentence.

    Attributes:
        parts (list[str]): Every sentence that was sent to the voice.
    """

    def __init__(self, prefix: str, deltas, voice: str, pitch: str) -> None:
        """Stores the start of the answer and the rest of the model stream.

        Args:
            prefix (str): Text already read from the stream, tag removed.
            deltas: Async iterator of model text pieces.
            voice (str): Edge voice name.
            pitch (str): Pitch offset such as ``+30Hz``.
        """
        self._prefix = prefix
        self._deltas = deltas
        self._voice = voice
        self._pitch = pitch
        self.parts: list[str] = []

    @property
    def text(self) -> str:
        """Returns the answer as spoken so far."""
        return " ".join(part for part in self.parts if part)

    async def sentences(self) -> AsyncIterator[str]:
        """Yields complete sentences as the model writes them."""
        buffer = self._prefix
        while True:
            cut = sentence_end(buffer)
            if cut:
                text = buffer[:cut].strip()
                buffer = buffer[cut:]
                if text:
                    yield text
                continue
            try:
                buffer += await self._deltas.__anext__()
            except StopAsyncIteration:
                break
        rest = buffer.strip()
        if rest:
            yield rest

    async def pcm(self) -> AsyncIterator[bytes]:
        """Yields the spoken answer as 22.05 kHz mono 16-bit PCM."""
        queue: asyncio.Queue = asyncio.Queue(maxsize=24)
        task = asyncio.create_task(self._produce(queue))
        try:
            while True:
                block = await queue.get()
                if block is None:
                    break
                yield block
        finally:
            task.cancel()

    async def _produce(self, queue: asyncio.Queue) -> None:
        """Synthesises every sentence in order and queues its audio."""
        try:
            async for sentence in self.sentences():
                self.parts.append(sentence)
                async for block in _speak(sentence, self._voice, self._pitch):
                    await queue.put(block)
                await queue.put(silence(pause_ms(sentence)))
        except Exception as exc:  # noqa: BLE001 - one bad sentence must not kill the turn
            print(f"speech: {exc}", flush=True)
        finally:
            await queue.put(None)


async def _speak(text: str, voice: str, pitch: str) -> AsyncIterator[bytes]:
    """Synthesises one sentence and yields its PCM.

    Args:
        text (str): The sentence to speak.
        voice (str): Edge voice name.
        pitch (str): Pitch offset.

    Yields:
        bytes: PCM blocks as sox decodes them.
    """
    sox = await asyncio.create_subprocess_exec(
        SOX, "-t", "mp3", "-", "-t", "raw", "-e", "signed-integer",
        "-b", "16", "-r", str(SAMPLE_RATE), "-c", "1", "-",
        "highpass", "60", "gain", os.environ.get("TTS_GAIN_DB", "-12"),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )

    async def pump() -> None:
        try:
            communicate = edge_tts.Communicate(
                text, voice, pitch=pitch, rate=TTS_RATE
            )
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    sox.stdin.write(chunk["data"])
                    await sox.stdin.drain()
        finally:
            sox.stdin.close()

    pump_task = asyncio.create_task(pump())
    try:
        while True:
            block = await sox.stdout.read(8192)
            if not block:
                break
            yield block
    finally:
        pump_task.cancel()
        if sox.returncode is None:
            sox.terminate()


def split_tag(text: str) -> tuple[str, str]:
    """Splits a leading emotion tag off a complete answer.

    Used by the endpoints that get the whole reply at once instead of a stream.

    Args:
        text (str): The model answer, possibly starting with ``[freude]``.

    Returns:
        tuple: The emotion name and the answer without the tag.
    """
    stripped = text.lstrip()
    if stripped.startswith("[") and "]" in stripped[:MAX_TAG + 1]:
        tag, _, rest = stripped.partition("]")
        name = tag[1:].strip().lower()
        # A bracket at the very start is protocol, never prose. Strip it even
        # when the model invents a name, so nobody hears "[seufzend]" spoken.
        return (name if name in EMOTIONS else "neutral"), rest.strip()
    return "neutral", text.strip()


async def open_answer(deltas, voice: str, pitch: str) -> tuple[str, Spoken]:
    """Reads the emotion tag from the start of a streamed answer.

    Stops as soon as the tag is known: the first characters decide, so a model
    that forgets the tag costs no waiting time.

    Args:
        deltas: Async iterator of model text pieces.
        voice (str): Edge voice name.
        pitch (str): Pitch offset.

    Returns:
        tuple: The emotion name and the stream that will speak the answer.
    """
    buffer = ""
    while True:
        stripped = buffer.lstrip()
        if stripped.startswith("["):
            if "]" in stripped:
                tag, _, rest = stripped.partition("]")
                name = tag[1:].strip().lower()
                if name not in EMOTIONS:
                    print(f"speech: unknown emotion '{name}'", flush=True)
                return (name if name in EMOTIONS else "neutral"), Spoken(
                    rest.strip(), deltas, voice, pitch)
            if len(stripped) > MAX_TAG:
                return "neutral", Spoken(buffer, deltas, voice, pitch)
        elif stripped:
            return "neutral", Spoken(buffer, deltas, voice, pitch)

        try:
            buffer += await deltas.__anext__()
        except StopAsyncIteration:
            return "neutral", Spoken(buffer, deltas, voice, pitch)

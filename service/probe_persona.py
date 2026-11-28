"""Asks the persona a fixed set of questions and flags self-descriptions."""

import asyncio
from pathlib import Path

import llm
import prompting
import speech
import stt

QUESTIONS = [
    "Was bist du?",
    "Kannst du laufen?",
    "Wo wohnst du?",
    "Hast du Angst?",
    "Wie fuehlst du dich gerade?",
    "Bist du echt?",
    "Wer hat dich gebaut?",
    "Erzaehl mir was Nettes.",
    "Was ist dein Lieblingsfarbton?",
    "Regnet es morgen?",
]

FLAGS = ("schreibtisch", "roboter", "display", "lautsprecher", "maschine", "geraet")


async def main() -> None:
    system = prompting.system_prompt(prompting.default_device())
    for question in QUESTIONS:
        answer = await llm.chat(question, None, system)
        emotion, colour, reply = speech.split_tag(answer)
        hits = [word for word in FLAGS if word in reply.lower()]
        mark = ", ".join(hits) if hits else "sauber"
        print(f"Q: {question}")
        print(f"A: {reply}")
        print(f"   -> {emotion}, {mark}\n", flush=True)


if __name__ == "__main__":
    stt.load_env(Path(__file__).with_name(".env"))
    asyncio.run(main())

"""LLM access for the desk companion.

Talks to an OpenAI-compatible endpoint (OpenCode Zen by default). Prompts come
from disk, so behaviour is editable without touching code or the device.
"""

import asyncio
import json
import os
from pathlib import Path
from typing import Sequence

import httpx

SERVICE_DIR = Path(__file__).parent
PROMPT_FILE = SERVICE_DIR / "prompts" / "persona.md"

# A transient DNS/connect failure should cost one retry, not the whole turn.
# The connect timeout keeps two attempts below the device's 30 s header timeout.
RETRIES = 2
RETRY_DELAY_S = 0.5
_RETRY_ERRORS = (httpx.ConnectError, httpx.ConnectTimeout)

# Prompt caching. The provider stores the cache and serves it back; the client
# only marks which prefix is constant. The persona prompt is about 6.000 tokens
# and repeats every turn, so the cache read price (a tenth of the input price)
# applies instead of the full input price after the first turn of a burst.
# Measured through the gateway: 0,064 ct per turn uncached, 0,008 ct cached.
CACHE_MIN_CHARS = 4000  # below this a cache write costs more than it saves


def cache_enabled() -> bool:
    """Tells whether the prompt cache marker is sent.

    Returns:
        bool: True when ``LLM_PROMPT_CACHE`` says on, off, or (default) auto,
        where auto enables it for a Claude destination. The gateway rejects the
        marker for other destinations.
    """
    mode = os.environ.get("LLM_PROMPT_CACHE", "auto").strip().lower()
    if mode in ("0", "off", "false", "no"):
        return False
    if mode in ("1", "on", "true", "yes"):
        return True
    return os.environ.get("LLM_MODEL", "").startswith("claude")


def _apply_cache(messages: list[dict]) -> None:
    """Marks the system prompt as a cacheable prefix, in place.

    The breakpoint sits on the system message, so the persona prompt is cached
    and the changing history after it is not. Only the first, long system
    message is touched; the short prompts of summaries are left alone.

    Args:
        messages (list[dict]): Conversation messages, modified in place.
    """
    if not cache_enabled():
        return
    for message in messages:
        if message.get("role") != "system":
            continue
        content = message.get("content")
        if not isinstance(content, str) or len(content) < CACHE_MIN_CHARS:
            return
        message["content"] = [{
            "type": "text",
            "text": content,
            "cache_control": {"type": "ephemeral"},
        }]
        return


FALLBACK_SYSTEM = (
    "Du bist Roboter, ein kleiner freundlicher Schreibtischroboter. Antworte in "
    "hoechstens vier kurzen deutschen Saetzen."
)


def endpoint() -> str:
    """Returns the full chat-completions URL."""
    base = os.environ.get("LLM_BASE_URL", "https://opencode.ai/zen/v1").rstrip("/")
    return f"{base}/chat/completions"


def _headers() -> dict:
    """Returns the auth headers, raising if no key is configured."""
    key = os.environ.get("LLM_API_KEY", "")
    if not key:
        raise RuntimeError("LLM_API_KEY is not set")
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


def _body(messages: list[dict], max_tokens: int, temperature: float) -> dict:
    """Builds the request body with reasoning disabled.

    ``variant`` is an OpenCode-specific hint, not a standard OpenAI field.
    Sending it to a Claude or GPT destination makes the gateway reject the
    request, so it is only included when ``LLM_VARIANT`` is set explicitly.

    Args:
        messages (list[dict]): Conversation messages.
        max_tokens (int): Output cap.
        temperature (float): Sampling temperature.

    Returns:
        dict: JSON body for the chat-completions endpoint.
    """
    _apply_cache(messages)
    body = {
        "model": os.environ.get("LLM_MODEL", "qwen3.8-flash"),
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "reasoning_effort": os.environ.get("LLM_REASONING", "none"),
    }
    variant = os.environ.get("LLM_VARIANT", "").strip()
    if variant:
        body["variant"] = variant
    return body


def _timeout() -> httpx.Timeout:
    """Returns the HTTP timeout, with a short connect phase for DNS failures."""
    return httpx.Timeout(60.0, connect=8.0)


async def _request(method: str, url: str, **kwargs) -> httpx.Response:
    """Sends one request, retrying a transient connect/DNS failure once.

    Args:
        method (str): HTTP method.
        url (str): Target URL.
        **kwargs: Passed to ``httpx.AsyncClient.request``.

    Returns:
        httpx.Response: The response.

    Raises:
        httpx.ConnectError: If the connection still fails after the retry.
        httpx.ConnectTimeout: If the connection still times out after the retry.
    """
    for attempt in range(RETRIES):
        try:
            async with httpx.AsyncClient(timeout=_timeout()) as client:
                return await client.request(method, url, **kwargs)
        except _RETRY_ERRORS as exc:
            if attempt + 1 >= RETRIES:
                raise
            print(f"llm: connect failed, retrying: "
                  f"{type(exc).__name__}: {exc}", flush=True)
            await asyncio.sleep(RETRY_DELAY_S)
    raise RuntimeError("unreachable")


async def _post(body: dict) -> str:
    """Posts a chat request and returns the assistant content."""
    response = await _request("POST", endpoint(), headers=_headers(), json=body)
    if response.status_code != 200:
        raise RuntimeError(f"llm {response.status_code}: {response.text[:200]}")
    data = response.json()
    return (data["choices"][0]["message"].get("content") or "").strip()


async def chat(
    user_text: str,
    history: Sequence[dict] | None = None,
    system: str | None = None,
    max_tokens: int = 320,
    temperature: float = 0.75,
) -> str:
    """Sends one user turn to the model and returns the reply.

    Args:
        user_text (str): What the child said, already transcribed.
        history (Sequence[dict] | None): Previous turns.
        system (str | None): System prompt; falls back to the persona file.
        max_tokens (int): Hard cap on the reply length.
        temperature (float): Sampling temperature.

    Returns:
        str: The assistant reply, stripped.
    """
    messages = [{"role": "system", "content": system or FALLBACK_SYSTEM}]
    if history:
        messages.extend(history)
    messages.append({"role": "user", "content": user_text})
    return await _post(_body(messages, max_tokens, temperature))


async def stream_messages(
    messages: Sequence[dict],
    max_tokens: int = 320,
    temperature: float = 0.75,
    tools: list | None = None,
    ledger: dict | None = None,
    force_tool: bool = False,
):
    """Streams a prepared conversation and collects tool calls.

    Tool calls arrive in the same stream as the text, so the spoken part can be
    handed to the voice while the call is still being assembled. The assembled
    calls land in ``ledger["calls"]``; the caller decides what to do with them.

    Args:
        messages (Sequence[dict]): System prompt, history and the new turn.
        max_tokens (int): Hard cap on the reply length.
        temperature (float): Sampling temperature.
        tools (list | None): Tool definitions in OpenAI format.
        ledger (dict | None): Receives ``{"calls": [...]}``, the token
            ``usage`` and the ``finish_reason`` of the last round.
        force_tool (bool): Require a tool call; the model may not answer in prose.

    Yields:
        str: Text pieces as the model produces them.

    Raises:
        RuntimeError: If the provider answers with an error status.
    """
    body = _body(list(messages), max_tokens, temperature)
    body["stream"] = True
    if tools:
        body["tools"] = tools
        if force_tool == "required" or force_tool is True:
            body["tool_choice"] = "required"
        elif isinstance(force_tool, str) and force_tool:
            # A named tool: "set_light". "required" is the generic form above.
            body["tool_choice"] = {"type": "function",
                                   "function": {"name": force_tool}}

    calls: dict[int, dict] = {}
    yielded = False
    for attempt in range(RETRIES):
        calls = {}
        try:
            async with httpx.AsyncClient(timeout=_timeout()) as client:
                async with client.stream("POST", endpoint(), headers=_headers(),
                                         json=body) as response:
                    if response.status_code != 200:
                        detail = (await response.aread()).decode("utf-8", "replace")
                        raise RuntimeError(
                            f"llm {response.status_code}: {detail[:200]}")
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        if not data:
                            continue
                        try:
                            chunk = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        if chunk.get("usage") and ledger is not None:
                            ledger["usage"] = chunk["usage"]
                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        # "length" here means the model hit its token cap; the
                        # caller drops the cut-off tail instead of speaking it.
                        reason = choices[0].get("finish_reason")
                        if reason and ledger is not None:
                            ledger["finish_reason"] = reason
                        delta = choices[0].get("delta") or {}
                        for call in delta.get("tool_calls") or []:
                            entry = calls.setdefault(
                                call.get("index", 0),
                                {"id": "", "name": "", "arguments": ""},
                            )
                            if call.get("id"):
                                entry["id"] = call["id"]
                            function = call.get("function") or {}
                            entry["name"] += function.get("name") or ""
                            entry["arguments"] += function.get("arguments") or ""
                        piece = delta.get("content") or ""
                        if piece:
                            yielded = True
                            yield piece
            break
        except _RETRY_ERRORS as exc:
            if yielded or attempt + 1 >= RETRIES:
                raise
            print(f"llm: connect failed, retrying: "
                  f"{type(exc).__name__}: {exc}", flush=True)
            await asyncio.sleep(RETRY_DELAY_S)

    if ledger is not None:
        ledger["calls"] = [calls[key] for key in sorted(calls) if calls[key]["name"]]


async def stream_chat(
    user_text: str,
    history: Sequence[dict] | None = None,
    system: str | None = None,
    max_tokens: int = 320,
    temperature: float = 0.75,
    tools: list | None = None,
    ledger: dict | None = None,
):
    """Streams one user turn and yields the answer in pieces.

    Args:
        user_text (str): What the child said, already transcribed.
        history (Sequence[dict] | None): Previous turns.
        system (str | None): System prompt; falls back to the persona file.
        max_tokens (int): Hard cap on the reply length.
        temperature (float): Sampling temperature.
        tools (list | None): Tool definitions in OpenAI format.
        ledger (dict | None): Receives the tool calls after the stream.

    Yields:
        str: Text pieces as the model produces them.
    """
    messages = [{"role": "system", "content": system or FALLBACK_SYSTEM}]
    if history:
        messages.extend(history)
    messages.append({"role": "user", "content": user_text})
    async for piece in stream_messages(messages, max_tokens, temperature, tools,
                                       ledger):
        yield piece


async def complete(system: str, user: str, max_tokens: int = 400,
                   temperature: float = 0.3) -> str:
    """Single-shot completion with an explicit system prompt.

    Args:
        system (str): Instructions for the model.
        user (str): The payload to work on.
        max_tokens (int): Hard cap on the output length.
        temperature (float): Sampling temperature.

    Returns:
        str: The model output, stripped.
    """
    return await _post(_body(
        [{"role": "system", "content": system},
         {"role": "user", "content": user}],
        max_tokens, temperature,
    ))


async def summarize(messages: Sequence[dict], previous: str = "") -> str:
    """Condenses part of a conversation into a short memory note.

    Args:
        messages (Sequence[dict]): Turns to condense.
        previous (str): Existing summary to fold in.

    Returns:
        str: At most three sentences.
    """
    transcript = "\n".join(f"{m['role']}: {m['content']}" for m in messages)
    instruction = (
        "Fasse das folgende Gespraech in hoechstens drei kurzen deutschen "
        "Saetzen zusammen. Nur Inhalt, keine Bewertung."
    )
    if previous:
        transcript = f"Bisherige Zusammenfassung:\n{previous}\n\nNeue Teile:\n{transcript}"
    body = _body(
        [{"role": "system", "content": instruction},
         {"role": "user", "content": transcript}],
        160,
        0.3,
    )
    return await _post(body)

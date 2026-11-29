"""Local language model through Ollama (free, open source, runs on this machine; nothing leaves it).

Default model: qwen3:4b (Apache 2.0). Set OLLAMA_URL / OLLAMA_MODEL to change it, or
ASSISTANT_LLM=off to always use the built-in template writer. When the model is not available the
assistant still works: rules understand the question and templates write the answer.
"""

from __future__ import annotations

import json
import os
import time

import httpx

from .. import config

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:4b")
_status: dict = {"checked": 0.0, "ok": False}


class LLMUnavailable(RuntimeError):
    pass


def enabled() -> bool:
    return os.environ.get("ASSISTANT_LLM", "on").lower() not in ("off", "0", "false") and not config.offline()


def available() -> bool:
    """Is Ollama up with the model pulled? Cached for 60 s."""
    if not enabled():
        return False
    if time.monotonic() - _status["checked"] < 60:
        return _status["ok"]
    try:
        tags = httpx.get(f"{OLLAMA_URL}/api/tags", timeout=2.0).json()
        names = {m.get("name") for m in tags.get("models", [])}
        ok = OLLAMA_MODEL in names or f"{OLLAMA_MODEL}:latest" in names
    except (httpx.HTTPError, ValueError):
        ok = False
    _status.update(checked=time.monotonic(), ok=ok)
    return ok


def chat(messages: list[dict], schema: dict | None = None, temperature: float = 0.2, timeout: float = 60.0,
         max_tokens: int = 400) -> str:
    """One chat turn. Pass a JSON schema whenever possible: constrained output also stops "thinking"
    models (like qwen3) from writing long reasoning first, which makes answers ~100x faster."""
    if not available():
        raise LLMUnavailable("the local model is not available")
    body = {"model": OLLAMA_MODEL, "messages": messages, "stream": False, "think": False,
            "options": {"temperature": temperature, "num_ctx": 4096, "num_predict": max_tokens}}
    if schema:
        body["format"] = schema
    try:
        r = httpx.post(f"{OLLAMA_URL}/api/chat", json=body, timeout=timeout)
        r.raise_for_status()
        return r.json()["message"]["content"].strip()
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise LLMUnavailable(str(exc)) from exc


def chat_json(messages: list[dict], schema: dict, **kw) -> dict:
    text = chat(messages, schema=schema, **kw)
    try:
        return json.loads(text)
    except ValueError as exc:
        raise LLMUnavailable("the model did not return JSON") from exc

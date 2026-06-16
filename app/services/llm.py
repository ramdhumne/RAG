"""A thin, provider-agnostic chat client. Pick the provider with the
LLM_PROVIDER env var. Ollama is the default because it runs locally for free.

All providers expose the same `generate(system, user)` interface so the rest
of the app never cares which backend is in use."""

from __future__ import annotations

import time
import httpx

from ..config import get_settings

_settings = get_settings()


def generate(system: str, user: str) -> str:
    provider = _settings.llm_provider
    if provider == "ollama":
        return _ollama(system, user)
    if provider == "openai":
        return _openai(system, user)
    if provider == "anthropic":
        return _anthropic(system, user)
    if provider == "gemini":
        return _gemini(system, user)
    raise ValueError(f"Unknown LLM provider: {provider}")


def _ollama(system: str, user: str) -> str:
    url = f"{_settings.ollama_base_url}/api/chat"
    payload = {
        "model": _settings.llm_model,
        "stream": False,
        "options": {"temperature": _settings.llm_temperature},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    with httpx.Client(timeout=120) as client:
        resp = client.post(url, json=payload)
        resp.raise_for_status()
        return resp.json()["message"]["content"].strip()


def _openai(system: str, user: str) -> str:
    if not _settings.openai_api_key:
        raise RuntimeError("OPENAI_API_KEY is not set")
    url = "https://api.openai.com/v1/chat/completions"
    headers = {"Authorization": f"Bearer {_settings.openai_api_key}"}
    payload = {
        "model": _settings.llm_model,
        "temperature": _settings.llm_temperature,
        "max_tokens": _settings.llm_max_tokens,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    with httpx.Client(timeout=120) as client:
        resp = client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"].strip()


def _gemini(system: str, user: str) -> str:
    if not _settings.gemini_api_key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{_settings.llm_model}:generateContent?key={_settings.gemini_api_key}"
    )
    payload = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {
            "maxOutputTokens": _settings.llm_max_tokens,
            "temperature": _settings.llm_temperature,
        },
    }
    # Retry up to 3 times on 429 with backoff starting at 15s.
    # Gemini free tier: 15 RPM for flash, 30 RPM for flash-lite.
    # Starting at 15s gives the per-minute window time to reset.
    delay = 15
    with httpx.Client(timeout=120) as client:
        for attempt in range(4):
            resp = client.post(url, json=payload)
            if resp.status_code == 429 and attempt < 3:
                time.sleep(delay)
                delay = min(delay * 2, 60)
                continue
            if resp.status_code == 429:
                raise RuntimeError(
                    "Gemini rate limit reached. You are on the free tier (15–30 requests/minute). "
                    "Please wait a minute and try again, or upgrade your API plan."
                )
            resp.raise_for_status()
            return resp.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    raise RuntimeError("Gemini rate limit reached. Please wait a minute and try again.")


def _anthropic(system: str, user: str) -> str:
    if not _settings.anthropic_api_key:
        raise RuntimeError("ANTHROPIC_API_KEY is not set")
    url = "https://api.anthropic.com/v1/messages"
    headers = {
        "x-api-key": _settings.anthropic_api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    payload = {
        "model": _settings.llm_model,
        "max_tokens": _settings.llm_max_tokens,
        "temperature": _settings.llm_temperature,
        "system": system,
        "messages": [{"role": "user", "content": user}],
    }
    with httpx.Client(timeout=120) as client:
        resp = client.post(url, json=payload, headers=headers)
        resp.raise_for_status()
        blocks = resp.json().get("content", [])
        return "".join(b.get("text", "") for b in blocks if b.get("type") == "text").strip()

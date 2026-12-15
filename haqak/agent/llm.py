"""Thin wrapper around the Claude API (official Anthropic Python SDK).

* Credentials are resolved by the SDK from the environment (ANTHROPIC_API_KEY, or an
  `ant auth login` profile). No key is ever stored in this repository.
* Every call requests JSON constrained by a JSON schema (structured outputs), so the agent
  never has to parse free text.
* Any failure raises LLMError; the agent then falls back to its offline engine and records
  that fallback as a visible event (no silent switching).
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time

from haqak import config

log = logging.getLogger("haqak.llm")


class LLMError(RuntimeError):
    pass


_client = None
_status: dict = {"checked": False, "available": False, "reason": ""}
_status_lock = threading.Lock()


def _credentials_present() -> bool:
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    # `ant auth login` stores a profile under ~/.config/anthropic
    return os.path.isdir(os.path.expanduser("~/.config/anthropic"))


def status() -> dict:
    """Whether Claude can be used, decided once per process.

    The result is published (``checked = True``) only after it is computed, under a lock: the first
    ``import anthropic`` can take seconds, and a concurrent caller must wait for the real answer
    instead of reading a half-initialised "unavailable" state.
    """
    if not _status["checked"]:
        with _status_lock:
            if not _status["checked"]:
                if config.LLM_MODE == "offline":
                    available, reason = False, "HAQAK_LLM_MODE=offline"
                else:
                    try:
                        import anthropic  # noqa: F401
                        sdk = True
                    except Exception:  # pragma: no cover
                        sdk = False
                    if not sdk:
                        available, reason = False, "anthropic SDK not installed"
                    elif _credentials_present():
                        available, reason = True, "credentials found"
                    else:
                        available, reason = False, "no Claude credentials (set ANTHROPIC_API_KEY)"
                _status.update(available=available, reason=reason, checked=True)
    return {**_status, "model": config.LLM_MODEL if _status["available"] else None,
            "mode": "claude" if _status["available"] else "offline"}


def mark_unavailable(reason: str) -> None:
    """Called after an authentication failure so later steps go straight to offline mode."""
    _status.update(checked=True, available=False, reason=reason)


def _get_client():
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic(timeout=config.LLM_TIMEOUT_S, max_retries=2)
    return _client


def json_call(system: str, user: str, schema: dict, max_tokens: int = 8000) -> tuple[dict, dict]:
    """Ask Claude for a JSON object matching `schema`. Returns (data, meta)."""
    if not status()["available"]:
        raise LLMError(_status["reason"])
    import anthropic

    client = _get_client()
    t0 = time.perf_counter()
    try:
        response = client.beta.messages.create(
            model=config.LLM_MODEL,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_config={"effort": config.LLM_EFFORT,
                           "format": {"type": "json_schema", "schema": schema}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.AuthenticationError as exc:
        mark_unavailable("Claude authentication failed")
        raise LLMError("authentication failed") from exc
    except anthropic.PermissionDeniedError as exc:
        raise LLMError("permission denied for this model") from exc
    except anthropic.NotFoundError as exc:
        raise LLMError(f"model not found: {config.LLM_MODEL}") from exc
    except anthropic.RateLimitError as exc:
        raise LLMError("rate limited") from exc
    except anthropic.APIStatusError as exc:
        raise LLMError(f"API error {exc.status_code}") from exc
    except anthropic.APIConnectionError as exc:
        raise LLMError("network error contacting Claude API") from exc

    if response.stop_reason == "refusal":
        raise LLMError("model declined the request")
    if response.stop_reason == "max_tokens":
        raise LLMError("response truncated (max_tokens)")
    text = next((b.text for b in response.content if getattr(b, "type", "") == "text"), None)
    if not text:
        raise LLMError("empty response")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise LLMError("invalid JSON from model") from exc
    usage = getattr(response, "usage", None)
    meta = {"model": getattr(response, "model", config.LLM_MODEL),
            "request_id": getattr(response, "_request_id", None),
            "input_tokens": getattr(usage, "input_tokens", None),
            "output_tokens": getattr(usage, "output_tokens", None),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000)}
    return data, meta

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


def _provider_keys() -> dict[str, bool]:
    return {"gemini": bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")),
            "groq": bool(os.environ.get("GROQ_API_KEY")),
            "deepseek": bool(os.environ.get("DEEPSEEK_API_KEY"))}


def providers() -> list[str]:
    """Providers to try, in order. Gemini and Groq have free tiers; Claude is the paid option."""
    if config.LLM_MODE == "offline":
        return []
    wanted = config.LLM_PROVIDER
    order = ["gemini", "groq", "deepseek", "claude"] if wanted == "auto" else [wanted]
    keys = _provider_keys()
    out = []
    now = time.time()
    for p in order:
        if p in _dead or _cooldown.get(p, 0) > now:
            continue
        if p in keys and keys[p]:
            out.append(p)
        elif p == "claude" and _claude_ok():
            out.append(p)
    return out


_dead: set[str] = set()  # providers whose key was rejected in this process
_cooldown: dict[str, float] = {}  # provider -> time until which it is skipped (busy / rate-limited / down)
COOLDOWN_S = 180
_claude_state: dict = {"checked": False, "ok": False}


def _claude_ok() -> bool:
    if not _claude_state["checked"]:
        try:
            import anthropic  # noqa: F401
            sdk = True
        except Exception:  # pragma: no cover
            sdk = False
        _claude_state.update(ok=sdk and _credentials_present(), checked=True)
    return _claude_state["ok"]


def status() -> dict:
    """Whether an AI provider can be used, decided once per process.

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
                    _claude_state["checked"] = False
                    found = providers()
                    if found:
                        available, reason = True, "credentials found: " + ", ".join(found)
                    else:
                        available, reason = False, ("no AI credentials (set GEMINI_API_KEY, GROQ_API_KEY "
                                                    "or ANTHROPIC_API_KEY)")
                _status.update(available=available, reason=reason, checked=True)
    found = providers() if _status["available"] else []
    model = None
    if found:
        model = {"gemini": config.GEMINI_MODEL, "groq": config.GROQ_MODEL, "deepseek": config.DEEPSEEK_MODEL,
                 "claude": config.LLM_MODEL}[found[0]]
    return {**_status, "model": _discovered.get("gemini") or model if found and found[0] == "gemini" else model,
            "providers": found, "last_errors": _last_errors[-5:],
            "mode": found[0] if found else "offline", "pii_masking": config.PII_MASKING}


def mark_unavailable(reason: str, provider: str = "claude") -> None:
    """Called after an authentication failure so later steps skip that provider."""
    _dead.add(provider)
    if not providers():
        _status.update(checked=True, available=False, reason=reason)


def _get_client():
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic(timeout=config.LLM_TIMEOUT_S, max_retries=2)
    return _client


def _claude_call(system: str, user: str, schema: dict, max_tokens: int = 8000) -> tuple[dict, dict]:
    """Ask Claude for a JSON object matching `schema`. Returns (data, meta)."""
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
        mark_unavailable("Claude authentication failed", "claude")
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


# ------------------------------------------------------------------ free providers (OpenAI-compatible)
def _openai_compatible_call(provider: str, system: str, user: str, schema: dict,
                            max_tokens: int) -> tuple[dict, dict]:
    """Gemini (Google AI Studio) and Groq both expose an OpenAI-compatible chat endpoint.

    JSON mode is requested and the schema is given in the system prompt; the answer is then
    checked against the schema's required keys (and enums) before the agent may use it."""
    import httpx

    if provider == "gemini":
        base, model = config.GEMINI_BASE_URL, _discovered.get("gemini") or config.GEMINI_MODEL
        key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    elif provider == "deepseek":
        base, model, key = config.DEEPSEEK_BASE_URL, config.DEEPSEEK_MODEL, os.environ.get("DEEPSEEK_API_KEY")
    else:
        base, model, key = config.GROQ_BASE_URL, config.GROQ_MODEL, os.environ.get("GROQ_API_KEY")
    sys_prompt = (system + "\n\nReturn ONLY one JSON object (no markdown) that matches this JSON schema:\n"
                  + json.dumps(schema, ensure_ascii=False))
    body = {"model": model, "max_tokens": max(max_tokens, 8000), "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": sys_prompt}, {"role": "user", "content": user}]}
    t0 = time.perf_counter()
    try:
        r = httpx.post(base.rstrip("/") + "/chat/completions", json=body,
                       timeout=httpx.Timeout(min(config.LLM_TIMEOUT_S, 45), connect=10),
                       headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError as exc:
        _cooldown[provider] = time.time() + COOLDOWN_S
        raise LLMError(f"network error contacting {provider}") from exc
    if r.status_code in (429, 500, 502, 503, 504):  # busy or down: skip it for a few minutes, use the next one
        _cooldown[provider] = time.time() + COOLDOWN_S
    if r.status_code in (401, 403):
        mark_unavailable(f"{provider} key rejected", provider)
        raise LLMError(f"{provider}: key rejected ({r.status_code})")
    if r.status_code == 404 and provider == "gemini" and "gemini" not in _discovered:
        found = _discover_gemini_model(base, key)
        if found and found != model:
            log.warning("Gemini model %s not available; using %s", model, found)
            return _openai_compatible_call(provider, system, user, schema, max_tokens)
    if r.status_code == 402:
        raise LLMError(f"{provider}: no balance left on the account")
    if r.status_code == 429:
        raise LLMError(f"{provider}: rate limited (free-tier quota)")
    if r.status_code >= 400:
        raise LLMError(f"{provider}: API error {r.status_code} (model {model}): {r.text[:120]}")
    try:
        payload = r.json()
        choice = payload["choices"][0]
        text = choice["message"]["content"] or ""
    except Exception as exc:
        raise LLMError(f"{provider}: unexpected response") from exc
    if choice.get("finish_reason") == "length":
        raise LLMError(f"{provider}: response truncated")
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    try:
        data = json.loads(text[text.find("{"): text.rfind("}") + 1])
    except (json.JSONDecodeError, ValueError) as exc:
        raise LLMError(f"{provider}: invalid JSON") from exc
    data = _fill_defaults(data, schema)
    problem = _schema_problem(data, schema)
    if problem:
        raise LLMError(f"{provider}: answer does not match the schema ({problem})")
    usage = payload.get("usage") or {}
    return data, {"model": payload.get("model", model), "request_id": payload.get("id"),
                  "input_tokens": usage.get("prompt_tokens"), "output_tokens": usage.get("completion_tokens"),
                  "elapsed_ms": round((time.perf_counter() - t0) * 1000)}


_discovered: dict[str, str] = {}
_last_errors: list[str] = []


def _discover_gemini_model(base: str, key: str) -> str | None:
    """Model names change over time: pick the newest stable 'flash' text model the key can use."""
    import re

    import httpx
    _discovered["gemini"] = ""
    ids: list[str] = []
    try:
        r = httpx.get(base.rstrip("/") + "/models", headers={"Authorization": f"Bearer {key}"}, timeout=20)
        ids = [m["id"].split("/")[-1] for m in r.json().get("data", [])]
    except Exception:
        pass
    if not ids:
        try:
            r = httpx.get("https://generativelanguage.googleapis.com/v1beta/models", params={"key": key}, timeout=20)
            ids = [m["name"].split("/")[-1] for m in r.json().get("models", [])
                   if "generateContent" in (m.get("supportedGenerationMethods") or [])]
        except Exception:
            return None
    bad = re.compile(r"lite|image|tts|audio|live|embed|vision|robotics|computer|exp", re.I)
    cands = [i for i in ids if "gemini" in i and "flash" in i and not bad.search(i)]

    def rank(i):
        v = re.search(r"gemini-(\d+(?:\.\d+)?)", i)
        return (float(v.group(1)) if v else 0, "preview" not in i, -len(i))
    if not cands:
        return None
    _discovered["gemini"] = max(cands, key=rank)
    return _discovered["gemini"]


def _fill_defaults(data, schema: dict):
    """Fill required string/array/boolean fields an answer left out with empty values (models often omit
    fields that do not apply, e.g. doc_id on a search step). Types are still checked afterwards."""
    t = schema.get("type")
    if t == "object" and isinstance(data, dict):
        props = schema.get("properties") or {}
        for k in schema.get("required", []):
            if k not in data and k in props:
                pt = props[k].get("type")
                if pt == "string" and "enum" not in props[k]:
                    data[k] = ""
                elif pt == "array":
                    data[k] = []
        for k, sub in props.items():
            if k in data:
                data[k] = _fill_defaults(data[k], sub)
    elif t == "array" and isinstance(data, list):
        data = [_fill_defaults(x, schema.get("items") or {}) for x in data]
    return data


def _schema_problem(data, schema: dict, path: str = "$") -> str | None:
    """Small structural check (types, required keys, enums) — enough to reject malformed answers."""
    t = schema.get("type")
    if t == "object":
        if not isinstance(data, dict):
            return f"{path} is not an object"
        for k in schema.get("required", []):
            if k not in data:
                return f"{path}.{k} missing"
        for k, sub in (schema.get("properties") or {}).items():
            if k in data:
                p = _schema_problem(data[k], sub, f"{path}.{k}")
                if p:
                    return p
    elif t == "array":
        if not isinstance(data, list):
            return f"{path} is not an array"
        for i, x in enumerate(data):
            p = _schema_problem(x, schema.get("items") or {}, f"{path}[{i}]")
            if p:
                return p
    elif t == "string":
        if not isinstance(data, str):
            return f"{path} is not a string"
        if "enum" in schema and data not in schema["enum"]:
            return f"{path} not in enum"
    elif t in ("number", "integer"):
        if isinstance(data, bool) or not isinstance(data, (int, float)):
            return f"{path} is not a number"
    elif t == "boolean" and not isinstance(data, bool):
        return f"{path} is not a boolean"
    return None


def json_call(system: str, user: str, schema: dict, max_tokens: int = 8000) -> tuple[dict, dict]:
    """Ask the AI for a JSON object matching `schema`. Returns (data, meta).

    1. Privacy guard: personal identifiers in `user` are replaced by tokens before sending.
    2. Providers are tried in order (Gemini -> Groq -> Claude); a failure hands over to the next.
    3. The tokens are replaced back locally in the answer."""
    if not status()["available"]:
        raise LLMError(_status["reason"])
    from haqak import privacy

    sent_user, mapping = privacy.mask(user) if config.PII_MASKING else (user, {})
    errors = []
    for provider in providers():
        try:
            if provider == "claude":
                data, meta = _claude_call(system, sent_user, schema, max_tokens)
            else:
                data, meta = _openai_compatible_call(provider, system, sent_user, schema, max_tokens)
        except LLMError as exc:
            errors.append(str(exc))
            _last_errors.append(str(exc)[:200])
            del _last_errors[:-20]
            log.warning("provider %s failed: %s", provider, exc)
            continue
        meta.update(provider=provider, pii_masked=privacy.summary(mapping), failed_providers=errors)
        _report_privacy(provider, meta["pii_masked"], errors)
        return privacy.unmask(data, mapping), meta
    raise LLMError("; ".join(errors) or "no AI provider available")


def _report_privacy(provider: str, masked: dict, errors: list[str]) -> None:
    """Log on the Agents board what the Privacy Guard hid before this AI call (counts only, never values)."""
    from haqak.agent.agents import current_agent, current_case
    case = current_case.get()
    if case is None:
        return
    from haqak.agent.events import message
    kinds = ", ".join(f"{k}×{v}" for k, v in masked.items())
    if not config.PII_MASKING:
        en, ar = f"Sent to {provider} (privacy masking is OFF)", f"أُرسل إلى {provider} (إخفاء البيانات معطّل)"
    elif masked:
        en = f"Masked {sum(masked.values())} personal identifier(s) ({kinds}) before sending to {provider}"
        ar = f"أخفيت {sum(masked.values())} معلومة شخصية ({kinds}) قبل الإرسال إلى {provider}"
    else:
        en, ar = f"Checked the text before sending to {provider}: no personal identifiers found", \
            f"فحصت النص قبل الإرسال إلى {provider}: لا توجد بيانات شخصية"
    if errors:
        en += f" (fell back after: {'; '.join(errors)[:120]})"
        ar += " (بعد تعذّر مزوّد آخر)"
    message(case, "privacy", current_agent.get(), en, ar, {"kind": "privacy", "provider": provider, "masked": masked})

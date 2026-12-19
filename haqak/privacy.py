"""Privacy guard: personal identifiers never leave the machine.

Before any text is sent to an AI provider, :func:`mask` replaces identifiers with placeholder
tokens ([PHONE_1], [EMAIL_1], [NAME_1], [CARD_1], [IBAN_1], [NATIONAL_ID_1]). The AI works on
the tokens only; :func:`unmask` puts the real values back into its answer locally.

This is pattern-based (deterministic, testable). It covers the identifiers that appear in
banking documents; free-text names that are not introduced by a label (Name:, الاسم:) are not
detected, which is why demo data is fictional and the UI tells users not to type full names.
"""
from __future__ import annotations

import re

# order matters: longer / more specific patterns first
_PATTERNS: list[tuple[str, re.Pattern, int]] = [
    ("IBAN", re.compile(r"\bJO\d{2}\s?[A-Z]{4}(?:\s?\d{4}){5}\s?\d{2}\b"), 0),
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"), 0),
    # full card numbers (13-19 digits, optional spaces/dashes). Already-masked XXXX-...-4417 is left alone.
    ("CARD", re.compile(r"\b(?:\d[ -]?){12,18}\d\b"), 0),
    ("PHONE", re.compile(r"(?<!\d)(?:\+?962[ -]?|0)7[789][ -]?\d{3}[ -]?\d{4}(?!\d)"), 0),
    ("NATIONAL_ID", re.compile(r"(?:national (?:id|number)|الرقم الوطني|رقم وطني)\s*[:：]?\s*(\d{10})", re.I), 1),
    ("NAME", re.compile(r"(?:\b(?:customer name|cardholder name|cardholder|customer|name)|اسم العميل|الاسم|اسم صاحب البطاقة)"
                        r"\s*[:：]\s*([^\n|,،:]{2,40}?)(?=\s*(?:\n|\||,|،|$|\s{2}))", re.I), 1),
]


def mask(text: str) -> tuple[str, dict[str, str]]:
    """Return (masked_text, {token: original}). Same value -> same token."""
    if not text:
        return text, {}
    mapping: dict[str, str] = {}
    reverse: dict[str, str] = {}
    counters: dict[str, int] = {}

    def token_for(kind: str, value: str) -> str:
        if value in reverse:
            return reverse[value]
        counters[kind] = counters.get(kind, 0) + 1
        tok = f"[{kind}_{counters[kind]}]"
        mapping[tok], reverse[value] = value, tok
        return tok

    for kind, pat, group in _PATTERNS:
        def repl(m: re.Match, kind=kind, group=group) -> str:
            val = m.group(group).strip() if group else m.group(0)
            if not val or val.startswith("["):
                return m.group(0)
            if kind == "CARD" and len(re.sub(r"\D", "", val)) < 13:
                return m.group(0)
            tok = token_for(kind, val)
            if group:
                s, e = m.span(group)
                whole = m.group(0)
                off = m.start(0)
                return whole[: s - off] + tok + whole[e - off:]
            return tok
        text = pat.sub(repl, text)
    return text, mapping


def unmask(obj, mapping: dict[str, str]):
    """Put the real values back into an AI answer (str / list / dict, recursively)."""
    if not mapping:
        return obj
    if isinstance(obj, str):
        for tok, val in mapping.items():
            obj = obj.replace(tok, val)
        return obj
    if isinstance(obj, list):
        return [unmask(x, mapping) for x in obj]
    if isinstance(obj, dict):
        return {k: unmask(v, mapping) for k, v in obj.items()}
    return obj


def summary(mapping: dict[str, str]) -> dict[str, int]:
    """Counts per kind, e.g. {"PHONE": 1, "NAME": 2} — safe to log (no values)."""
    out: dict[str, int] = {}
    for tok in mapping:
        kind = tok.strip("[]").rsplit("_", 1)[0]
        out[kind] = out.get(kind, 0) + 1
    return out

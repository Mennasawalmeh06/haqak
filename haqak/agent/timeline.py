"""Chronological timeline of all dated facts, each with its source (document + page or user)."""
from __future__ import annotations

import re

# ------------------------------------------------------------------ timeline
def build_timeline(case: dict) -> list[dict]:
    facts = [f for f in case.get("facts") or [] if f.get("included", True)]
    events = []
    seen = set()
    for f in facts:
        if f["kind"] != "date" or not f.get("normalized"):
            continue
        snippet = f.get("snippet") or ""
        desc = _date_context(snippet, f["value"])
        key = (f["normalized"], desc[:40].lower())
        if key in seen:
            continue
        seen.add(key)
        events.append({"date": f["normalized"], "description": desc, "provenance": f["provenance"],
                       "source": f["source"], "page": f.get("page"), "fact_id": f["id"],
                       "flags": f.get("flags", [])})
    events.sort(key=lambda e: e["date"])
    return events


def _date_context(snippet: str, value: str) -> str:
    s = re.sub(r"\s+", " ", snippet or "").strip()
    rows = [p.strip() for p in s.split(" | ")]
    if len(rows) > 1:  # table row: "date | description | ref | amount"
        return " · ".join(p for p in rows if p and p != value)[:140]
    # sentence window: keep the clause containing the date
    pos = s.find(value)
    if pos >= 0:
        left = max(s.rfind(". ", 0, pos), s.rfind(": ", 0, max(pos - 25, 0)))
        a = left + 2 if left >= 0 else 0
        b = s.find(". ", pos)
        s = s[a: b if b >= 0 else len(s)]
    return s.strip(" .")[:160]

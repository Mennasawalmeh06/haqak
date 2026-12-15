"""The case event log — the single source of the "agent activity" the UI shows.

Every phase, tool call, tool result, fallback, pause, approval and gate decision is appended
to ``case["events"]`` by :func:`emit`. Nothing in the UI is animated from fake data: the
activity feed and the dashboard counters are computed from these real events.
"""
from __future__ import annotations

from haqak import store


def emit(case: dict, etype: str, title_en: str, title_ar: str, detail: dict | None = None,
         status: str = "ok", duration_ms: float | None = None, persist: bool = True) -> dict:
    ev = {"seq": len(case["events"]) + 1, "ts": store.now(), "type": etype, "title_en": title_en,
          "title_ar": title_ar, "detail": detail or {}, "status": status}
    if duration_ms is not None:
        ev["duration_ms"] = round(duration_ms, 1)
    case["events"].append(ev)
    if persist:
        store.save(case)
    return ev

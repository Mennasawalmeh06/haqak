"""The case event log — the single source of the "agent activity" the UI shows.

Every phase, tool call, tool result, fallback, pause, approval and gate decision is appended
to ``case["events"]`` by :func:`emit`. Nothing in the UI is animated from fake data: the
activity feed and the dashboard counters are computed from these real events.
"""
from __future__ import annotations

from haqak import store


def emit(case: dict, etype: str, title_en: str, title_ar: str, detail: dict | None = None,
         status: str = "ok", duration_ms: float | None = None, persist: bool = True, agent: str | None = None) -> dict:
    """Append one event. ``agent`` defaults to the agent currently running a step (see agents.py)."""
    from haqak.agent.agents import current_agent
    ev = {"seq": len(case["events"]) + 1, "ts": store.now(), "type": etype, "title_en": title_en,
          "title_ar": title_ar, "detail": detail or {}, "status": status, "agent": agent or current_agent.get()}
    if duration_ms is not None:
        ev["duration_ms"] = round(duration_ms, 1)
    case["events"].append(ev)
    if persist:
        store.save(case)
    return ev


def message(case: dict, sender: str, receiver: str, text_en: str, text_ar: str, detail: dict | None = None,
            status: str = "ok") -> dict:
    """An agent-to-agent message (hand-over, objection, rebuttal, verdict) shown on the Agents board."""
    d = {"from": sender, "to": receiver, **(detail or {})}
    ev = emit(case, "agent_message", text_en, text_ar, d, status=status, agent=sender)
    from haqak import config
    if config.DEMO_PACE_MS:
        import time
        time.sleep(config.DEMO_PACE_MS / 1000)
    return ev

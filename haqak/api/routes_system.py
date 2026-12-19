"""System status, dashboard statistics and knowledge-base endpoints."""
from __future__ import annotations

import json

from fastapi import APIRouter

from haqak import __version__, config, store
from haqak.agent import llm
from haqak.agent.agents import public_agents
from haqak.tools import extraction
from haqak.tools.retrieval import retriever, search_cbj_guidance

router = APIRouter()


@router.get("/api/health")
def health():
    retriever._load()
    return {"status": "ok", "version": __version__, "llm": llm.status(), "ocr": extraction.ocr_available(),
            "kb_chunks": len(retriever.chunks)}


@router.get("/api/stats")
def stats():
    """Dashboard numbers — computed from the real case database, never hard-coded."""
    cases = store.list_cases()
    by_status: dict[str, int] = {}
    for c in cases:
        by_status[c["status"]] = by_status.get(c["status"], 0) + 1
    return {"cases": len(cases), "by_status": by_status,
            "documents": sum(len(c.get("documents", [])) for c in cases),
            "reports": sum(1 for c in cases if c.get("report")),
            "tool_calls": sum(1 for c in cases for e in c.get("events", []) if e["type"] == "tool_result"),
            "gaps_found": sum((c.get("evidence") or {}).get("counts", {}).get("missing", 0) for c in cases)}


@router.get("/api/kb/search")
def kb_search(q: str, k: int = 4):
    return search_cbj_guidance(q, k=min(max(k, 1), 8))


@router.get("/api/kb/sources")
def kb_sources():
    return json.loads(config.KB_MANIFEST_FILE.read_text(encoding="utf-8"))


@router.get("/api/agents")
def agents():
    """The agent team shown on the Agents board."""
    return public_agents()

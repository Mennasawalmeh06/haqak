"""Demo scenarios (data/scenarios/scenarios.json) and the fictional sample documents.

Every scenario and sample document is fictional and marked as such; a case created here has
``demo_data: true``.
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse

from haqak import config, store
from haqak.agent import engine
from haqak.api.common import err, public, store_document

router = APIRouter()


def _scenarios() -> list[dict]:
    return json.loads((config.SCENARIOS_DIR / "scenarios.json").read_text(encoding="utf-8"))["scenarios"]


@router.get("/api/demo/scenarios")
def demo_scenarios():
    return [{k: s[k] for k in ("id", "title_en", "title_ar", "language", "narrative", "documents", "difficulty")}
            for s in _scenarios()]


@router.post("/api/demo/scenarios/{sid}")
def load_scenario(sid: str, autorun: bool = True):
    s = next((x for x in _scenarios() if x["id"] == sid), None)
    if not s:
        err(404, "Unknown scenario.", "سيناريو غير معروف.")
    case = store.new_case(s["narrative"], s["language"], s["title_ar"] if s["language"] == "ar" else s["title_en"],
                          demo=True)
    for fname in s["documents"]:
        src = config.SAMPLE_DOCS_DIR / fname
        if not src.exists():
            src = config.DATA_DIR / "test_fixtures" / fname
        case["documents"].append(store_document(case, fname, src.read_bytes(), src.suffix.lower()))
    store.save(case)
    if autorun:
        engine.start_background(engine.run_agent, case["id"])
    return public(case)


@router.get("/api/demo/sample-docs/{name}")
def sample_doc(name: str):
    p = (config.SAMPLE_DOCS_DIR / Path(name).name)
    if not p.exists():
        err(404, "Not found", "غير موجود")
    return FileResponse(p, media_type="application/pdf", filename=p.name)

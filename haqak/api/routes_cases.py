"""Case lifecycle endpoints: create, list, read, delete, add documents, run the agent, answer questions.

The agent runs in a background thread (``engine.start_background``); these endpoints return
immediately and the UI polls ``GET /api/cases/{cid}`` to follow the real event log.
"""
from __future__ import annotations

import shutil

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from haqak import config, store
from haqak.agent import engine, followup
from haqak.agent.understanding import detect_language
from haqak.api.common import case_or_404, err, public, save_upload

router = APIRouter()


@router.get("/api/cases")
def list_cases():
    out = []
    for c in store.list_cases():
        out.append({"id": c["id"], "title": c.get("title"), "status": c["status"], "language": c["language"],
                    "created_at": c["created_at"], "updated_at": c["updated_at"], "demo_data": c.get("demo_data"),
                    "documents": len(c.get("documents", [])),
                    "issue_type": (c.get("understanding") or {}).get("issue_type"),
                    "counts": (c.get("evidence") or {}).get("counts"),
                    "narrative": c["narrative"][:160], "has_report": bool(c.get("report")),
                    "last_event": (c["events"][-1] if c.get("events") else None),
                    "followup": followup.state(c),
                    "owed": (c.get("audit") or {}).get("total_owed"),
                    "strength": (c.get("debate") or {}).get("score")})
    return out


@router.post("/api/cases")
async def create_case(narrative: str = Form(""), title: str = Form(""), autorun: bool = Form(True),
                      files: list[UploadFile] = File(default=[])):
    narrative = (narrative or "").strip()
    if len(narrative) < 3:
        err(400, "Please describe your problem.", "يرجى وصف مشكلتك.")
    if len(narrative) > 6000:
        err(400, "Description is too long (max 6000 characters).", "الوصف طويل جداً (الحد 6000 حرف).")
    if len(files) > 8:
        err(400, "At most 8 files per case.", "الحد الأقصى 8 ملفات لكل حالة.")
    case = store.new_case(narrative, detect_language(narrative), title.strip() or None)
    try:
        for up in files:
            if up.filename:
                case["documents"].append(await save_upload(case, up))
    except HTTPException:
        store.delete(case["id"])
        shutil.rmtree(config.UPLOAD_DIR / case["id"], ignore_errors=True)
        raise
    store.save(case)
    if autorun:
        engine.start_background(engine.run_agent, case["id"])
    return public(case)


@router.get("/api/cases/{cid}")
def get_case(cid: str):
    return public(case_or_404(cid))


@router.delete("/api/cases/{cid}")
def delete_case(cid: str):
    case_or_404(cid)
    if engine.is_running(cid):
        err(409, "The agent is running on this case.", "الوكيل يعمل على هذه الحالة.")
    store.delete(cid)
    shutil.rmtree(config.UPLOAD_DIR / cid, ignore_errors=True)
    (config.REPORT_DIR / f"HAQAK_{cid}.pdf").unlink(missing_ok=True)
    return {"deleted": cid}


@router.post("/api/cases/{cid}/documents")
async def add_documents(cid: str, files: list[UploadFile] = File(...)):
    case = case_or_404(cid)
    if engine.is_running(cid):
        err(409, "Wait for the agent to finish.", "انتظر انتهاء الوكيل.")
    if case["status"] in ("approved", "report_ready"):
        err(409, "This case is already approved.", "تمت الموافقة على هذه الحالة.")
    for up in files:
        case["documents"].append(await save_upload(case, up))
    case["status"] = "draft"
    engine.emit(case, "phase", f"{len(files)} document(s) added — run the agent again",
                f"أضيف {len(files)} مستند — أعد تشغيل الوكيل", {})
    return public(case)


@router.post("/api/cases/{cid}/run")
def run_case(cid: str):
    case = case_or_404(cid)
    if engine.is_running(cid):
        err(409, "The agent is already running.", "الوكيل يعمل بالفعل.")
    if case["status"] == "report_ready":
        err(409, "A report was already generated for this case.", "تم إنشاء تقرير لهذه الحالة بالفعل.")
    engine.start_background(engine.run_agent, cid)
    return {"started": True}


class AnswerItem(BaseModel):
    status: str = Field(pattern="^(provided|not_available)$")
    value: str = ""


class AnswersIn(BaseModel):
    answers: dict[str, AnswerItem] = {}


@router.post("/api/cases/{cid}/answers")
def answer(cid: str, body: AnswersIn):
    case = case_or_404(cid)
    if case["status"] != "needs_input":
        err(409, "The agent is not waiting for answers.", "الوكيل لا ينتظر إجابات.")
    if engine.is_running(cid):
        err(409, "The agent is running.", "الوكيل قيد التشغيل.")
    valid_ids = {q["id"] for q in case.get("questions", [])}
    scope = None
    for qid, a in body.answers.items():
        if qid not in valid_ids:
            continue
        value = a.value.strip()[:1500]
        if qid == "scope":
            scope = value
            continue
        case["answers"][qid] = {"status": a.status if (value or a.status == "not_available") else "not_available",
                                "value": value, "answered_at": store.now()}
    engine.emit(case, "user_input", "User answered the clarification questions", "أجاب المستخدم عن أسئلة التوضيح",
                {"answers": {k: v["status"] for k, v in case["answers"].items()}})
    if "scope" in valid_ids:
        if not scope:
            err(400, "Please describe the problem.", "يرجى وصف المشكلة.")
        case["narrative"] = (case["narrative"] + "\n" + scope).strip()
        case["language"] = detect_language(case["narrative"])
        store.save(case)
        engine.start_background(engine.run_agent, cid)
    else:
        store.save(case)
        engine.start_background(engine.resume_agent, cid)
    return {"resumed": True}

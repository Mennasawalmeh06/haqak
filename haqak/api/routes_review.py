"""Review, approval and report endpoints — the HTTP face of the human-approval gate.

All rules live in ``haqak.approval`` (framework-independent, unit-tested). These routes only
parse the request, call it, and translate ``WorkflowError`` into a bilingual HTTP error.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import FileResponse
from pydantic import BaseModel

from haqak import approval
from haqak.api.common import case_or_404, err, public

router = APIRouter()


class FactEdit(BaseModel):
    id: str
    value: str | None = None
    included: bool | None = None


class ReviewIn(BaseModel):
    subject: str | None = None
    body: str | None = None
    facts: list[FactEdit] = []


class ReturnIn(BaseModel):
    reason: str = ""


class ApproveIn(BaseModel):
    content_hash: str   # the hash the UI received as ``current_hash`` when it showed the content
    confirm: bool       # must be true: the user ticked the explicit confirmation


def _run(action, *args):
    try:
        return action(*args)
    except approval.WorkflowError as e:
        err(e.status, e.en, e.ar)


@router.put("/api/cases/{cid}/review")
def save_review(cid: str, body: ReviewIn):
    case = case_or_404(cid)
    _run(approval.apply_review, case, body.subject, body.body, [f.model_dump() for f in body.facts])
    return public(case)


@router.post("/api/cases/{cid}/return")
def return_for_editing(cid: str, body: ReturnIn):
    case = case_or_404(cid)
    _run(approval.return_for_edit, case, body.reason)
    return public(case)


@router.post("/api/cases/{cid}/approve")
def approve(cid: str, body: ApproveIn):
    case = case_or_404(cid)
    _run(approval.approve, case, body.content_hash, body.confirm)
    return public(case)


@router.post("/api/cases/{cid}/report")
def make_report(cid: str):
    case = case_or_404(cid)
    _run(approval.produce_report, case)  # HUMAN APPROVAL GATE: 403 without approval, 409 if stale
    return public(case)


@router.get("/api/cases/{cid}/report.pdf")
def download_report(cid: str):
    case = case_or_404(cid)
    rep = case.get("report")
    if not rep or not Path(rep["path"]).exists():
        err(404, "No report has been generated.", "لم يُنشأ أي تقرير.")
    return FileResponse(rep["path"], media_type="application/pdf", filename=rep["filename"])

"""Follow-up Agent endpoints: record the submission, calendar reminder, CBJ escalation letter."""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import BaseModel

from haqak.agent import followup
from haqak.api.common import case_or_404, err, public

router = APIRouter()

ERRORS = {
    "report_not_ready": (409, "Generate the approved report first.", "أنشئ التقرير المعتمد أولاً."),
    "future_date": (400, "The submission date cannot be in the future.", "تاريخ التقديم لا يمكن أن يكون في المستقبل."),
    "no_followup": (409, "Record the submission first.", "سجّل تاريخ التقديم أولاً."),
    "already_at_cbj": (409, "This complaint is already with the CBJ.", "هذه الشكوى مقدّمة للبنك المركزي أصلاً."),
    "bad_reason": (400, "Unknown reason.", "سبب غير معروف."),
    "deadline_not_passed": (409, "The bank's 30-day response window has not ended yet (CBJ FAQ Q8).",
                            "لم تنتهِ مهلة الـ30 يوماً لرد البنك بعد (س8 من أسئلة البنك المركزي)."),
}


def _fail(exc: ValueError):
    code, en, ar = ERRORS.get(str(exc), (400, "Invalid request.", "طلب غير صالح."))
    err(code, en, ar)


class StartBody(BaseModel):
    submitted_on: str
    reference: str = ""


class EscalateBody(BaseModel):
    reason: str
    provider_reply: str = ""


def _out(case):
    return public(case)


@router.post("/api/cases/{cid}/followup")
def start(cid: str, body: StartBody):
    case = case_or_404(cid)
    try:
        followup.start(case, body.submitted_on, body.reference)
    except ValueError as exc:
        _fail(exc)
    return _out(case)


@router.post("/api/cases/{cid}/followup/escalate")
def escalate(cid: str, body: EscalateBody):
    case = case_or_404(cid)
    try:
        followup.escalate(case, body.reason, body.provider_reply[:600])
    except ValueError as exc:
        _fail(exc)
    return _out(case)


@router.get("/api/cases/{cid}/followup.ics")
def calendar(cid: str):
    case = case_or_404(cid)
    if not case.get("followup"):
        err(404, "No follow-up yet.", "لا توجد متابعة بعد.")
    return Response(followup.ics(case), media_type="text/calendar",
                    headers={"Content-Disposition": f'attachment; filename="HAQAK_{cid}_reminder.ics"'})

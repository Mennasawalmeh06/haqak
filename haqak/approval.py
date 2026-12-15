"""The human-approval gate and the review workflow (server-side, framework-independent).

This module is the ONLY place that changes a case between "awaiting_approval" and
"report_ready". The HTTP routes in ``haqak.api.routes_review`` are thin wrappers around it,
so the rules below hold for the web UI, for direct API calls and for Python callers alike.

Rules (each one is covered by tests/test_approval_bypass.py):
  1. ``approve`` requires status "awaiting_approval", ``confirm=True`` AND the hash of the content
     the user reviewed to equal ``content_hash(case)`` now. A stale or guessed hash is rejected.
  2. ``produce_report`` requires status "approved"/"report_ready", a stored approval, AND the
     approval's hash to still equal ``content_hash(case)``. Otherwise it refuses (403/409).
  3. Any change to the draft or the facts (``apply_review``) withdraws the approval.
  4. ``haqak.tools.report.generate_report`` independently refuses to run without an approval
     (defence in depth: even a caller that skips this module cannot build the PDF).

What the hash covers: the draft (subject + body), every fact (id, value, normalized, included),
the evidence checklist statuses, the official reference chunk ids and the user's answers —
i.e. exactly what the user sees on the review screen.
"""
from __future__ import annotations

import hashlib
import json
import time

from haqak import store
from haqak.agent.events import emit
from haqak.tools.report import generate_report

EDITABLE_STATES = {"awaiting_approval", "returned_for_edit"}


class WorkflowError(Exception):
    """A refused workflow action. ``status`` is the HTTP status the API returns; ``en``/``ar``
    are the user-facing messages (the UI shows the one for the current language)."""

    def __init__(self, status: int, en: str, ar: str):
        super().__init__(en)
        self.status, self.en, self.ar = status, en, ar


def content_hash(case: dict) -> str:
    """Fingerprint of exactly what the user reviews. Approval is bound to this hash."""
    material = {
        "draft": case.get("draft"),
        "facts": [(f["id"], f["value"], f.get("normalized"), f.get("included", True)) for f in case.get("facts", [])],
        "evidence": [(i["id"], i["status"]) for i in (case.get("evidence") or {}).get("items", [])],
        "references": [r["chunk_id"] for r in case.get("references", [])],
        "answers": case.get("answers"),
    }
    return hashlib.sha256(json.dumps(material, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


# ------------------------------------------------------------------ review (edit) and return
def apply_review(case: dict, subject: str | None = None, body: str | None = None,
                 fact_edits: list[dict] | tuple = ()) -> list[str]:
    """Apply the user's edits to the draft and facts. Returns the list of changes.

    ``fact_edits`` items: {"id": "F3", "value": "new value" | None, "included": bool | None}.
    Any change withdraws an existing approval and puts the case back to "awaiting_approval"
    with a fresh ``review_hash``. Saving a returned case without changes re-submits it.
    """
    if case["status"] not in EDITABLE_STATES | {"approved"}:
        raise WorkflowError(409, "The case is not in review.", "الحالة ليست قيد المراجعة.")
    changes = []
    if subject is not None and case["draft"] and subject != case["draft"]["subject"]:
        case["draft"]["subject"] = subject[:300]
        changes.append("subject")
    if body is not None and case["draft"] and body != case["draft"]["body"]:
        case["draft"]["body"] = body[:12000]
        case["draft"]["edited_by_user"] = True
        changes.append("draft body")
    facts = {f["id"]: f for f in case.get("facts", [])}
    for fe in fact_edits:
        f = facts.get(fe.get("id"))
        if not f:
            continue
        value, included = fe.get("value"), fe.get("included")
        if value is not None and value.strip() and value != f["value"]:
            f["original_value"] = f.get("original_value", f["value"])
            f["value"] = value.strip()[:400]
            f["edited"] = True
            changes.append(f"fact {f['id']}")
        if included is not None and included != f.get("included", True):
            f["included"] = included
            f["edited"] = True
            changes.append(f"fact {f['id']} {'included' if included else 'excluded'}")
    if changes:
        if case.get("approval"):
            emit(case, "approval", "Approval withdrawn because the content changed",
                 "سُحبت الموافقة لأن المحتوى تغيّر", {}, status="warning", persist=False)
        case["approval"] = None
        case["status"] = "awaiting_approval"
        case["review_hash"] = content_hash(case)
        emit(case, "review_edit", f"User edited: {', '.join(changes[:6])}", "عدّل المستخدم المحتوى",
             {"changes": changes})
    elif case["status"] == "returned_for_edit":
        case["status"] = "awaiting_approval"
        case["review_hash"] = content_hash(case)
        emit(case, "review_edit", "Returned case re-submitted for approval without changes",
             "أُعيد تقديم الحالة للموافقة دون تغييرات", {})
    return changes


def return_for_edit(case: dict, reason: str = "") -> None:
    """The user sends the case back for editing; any approval is withdrawn."""
    if case["status"] not in ("awaiting_approval", "approved"):
        raise WorkflowError(409, "Only a case in review can be returned for editing.",
                            "يمكن إعادة الحالة للتعديل فقط أثناء المراجعة.")
    case["status"] = "returned_for_edit"
    case["approval"] = None
    emit(case, "approval", "Returned for editing by the user", "أعاد المستخدم الحالة للتعديل",
         {"reason": reason[:500]}, status="warning")


# ------------------------------------------------------------------ approval
def approve(case: dict, reviewed_hash: str, confirm: bool) -> None:
    """Record the user's explicit approval of the content identified by ``reviewed_hash``."""
    if case["status"] == "returned_for_edit":
        raise WorkflowError(409, "Save your edits first, then approve.", "احفظ تعديلاتك أولاً ثم وافق.")
    if case["status"] != "awaiting_approval":
        raise WorkflowError(409, "The case is not waiting for approval.", "الحالة لا تنتظر الموافقة.")
    if not confirm:
        raise WorkflowError(400, "Explicit confirmation is required.", "يلزم تأكيد صريح.")
    current = content_hash(case)
    if reviewed_hash != current:
        raise WorkflowError(409, "The content changed since you reviewed it. Please review again.",
                            "تغيّر المحتوى منذ مراجعتك. يرجى المراجعة مجدداً.")
    case["approval"] = {"approved_at": store.now(), "content_hash": current,
                        "statement": "User reviewed the facts, evidence checklist, references and draft, "
                                     "and approved generating the report."}
    case["status"] = "approved"
    for s in case["plan"]:
        if s["tool"] == "human_approval":
            s["status"] = "done"
    emit(case, "approval", "Approved by the user", "وافق المستخدم", {"content_hash": current})


# ------------------------------------------------------------------ report (gated)
def check_report_allowed(case: dict) -> None:
    """THE GATE. Raises WorkflowError (403 no approval / 409 stale approval) and logs a 'gate' event."""
    if case["status"] not in ("approved", "report_ready") or not case.get("approval"):
        emit(case, "gate", "Report request blocked: no approval", "رُفض طلب التقرير: لا توجد موافقة",
             {"status": case["status"]}, status="error")
        raise WorkflowError(403, "Report generation requires the user's explicit approval.",
                            "إنشاء التقرير يتطلب موافقة المستخدم الصريحة.")
    if case["approval"]["content_hash"] != content_hash(case):
        emit(case, "gate", "Report request blocked: content changed after approval",
             "رُفض طلب التقرير: تغيّر المحتوى بعد الموافقة", {}, status="error")
        raise WorkflowError(409, "Content changed after approval. Approve again.",
                            "تغيّر المحتوى بعد الموافقة. وافق مجدداً.")


def produce_report(case: dict) -> dict:
    """Gate check, then the real ``generate_report`` tool call, verification and event logging."""
    check_report_allowed(case)
    step = next((s for s in case["plan"] if s["tool"] == "generate_report"), None)
    emit(case, "tool_call", "Calling generate_report (ReportLab)", "استدعاء أداة إنشاء التقرير",
         {"tool": "generate_report"}, status="running")
    t0 = time.perf_counter()
    case["status"] = "approved"  # a re-generation starts again from the approved state
    try:
        report = generate_report(case)
    except Exception as exc:
        emit(case, "error", f"Report generation failed: {type(exc).__name__}", "فشل إنشاء التقرير",
             {"error": str(exc)[:300]}, status="error")
        raise WorkflowError(500, "Report generation failed.", "فشل إنشاء التقرير.") from exc
    case["report"] = report
    case["status"] = "report_ready"
    if step:
        step["status"] = "done"
        step["result"] = report["verification"]
    emit(case, "tool_result", f"Report generated and verified: {report['verification']['pages']} pages, "
                              f"sha256 {report['sha256'][:12]}…",
         f"تم إنشاء التقرير والتحقق منه: {report['verification']['pages']} صفحات",
         {"tool": "generate_report", **report["verification"], "sha256": report["sha256"],
          "filename": report["filename"]}, duration_ms=(time.perf_counter() - t0) * 1000)
    return report

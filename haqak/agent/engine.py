"""INSAF agent orchestrator.

Lifecycle of a case (all transitions enforced here and in the API):

  draft ──run──▶ running ──▶ needs_input ──answers──▶ running ──▶ awaiting_approval
                                                                     │   ▲
                                                     return/edit ◀───┘   │ save edits
                                                     returned_for_edit ──┘
  awaiting_approval ──approve(content_hash)──▶ approved ──generate_report──▶ report_ready

1. UNDERSTAND  — Claude (structured JSON) or the offline rule engine.
2. PLAN        — Claude proposes the tool steps for THIS case; a validator enforces the
                 safety invariants (every document extracted, evidence check before drafting,
                 approval before report). Offline: rule planner, also case-specific.
3. EXECUTE     — real tool calls: extract_document (PyMuPDF/OCR), search_cbj_guidance (TF-IDF
                 retrieval over official CBJ text), check_evidence, build_timeline. The plan is
                 revised from observations (e.g. a provider response found -> escalation lookup).
4. CLARIFY     — pauses with questions when evidence is missing/uncertain.
5. DRAFT       — complaint draft from the fact sheet only.
6. HUMAN GATE  — stops at awaiting_approval. The report tool refuses to run without approval.
"""
from __future__ import annotations

import logging
import threading

from haqak import store
from haqak.agent import llm
from haqak.agent.agents import current_case
# Re-exported so existing imports (``engine.emit``, ``engine.content_hash``, ``engine.TOOLS`` …) keep working.
from haqak.agent.events import emit  # noqa: F401
from haqak.agent.executor import PAUSE, run_step  # noqa: F401
from haqak.agent.planning import (BASE_PROCEDURE_QUERY, TOOL_LABELS_AR, TOOLS, insert_after, make_plan,  # noqa: F401
                                  new_step, plan_offline, plan_with_claude, validate_plan)
from haqak.agent.understanding import brief_understanding, understand  # noqa: F401
from haqak.approval import content_hash  # noqa: F401

__all__ = [  # lifecycle API + names re-exported for older imports
    "run_agent", "resume_agent", "is_running", "start_background", "emit", "content_hash", "run_step", "PAUSE",
    "TOOLS", "TOOL_LABELS_AR", "BASE_PROCEDURE_QUERY", "make_plan", "plan_offline", "plan_with_claude",
    "validate_plan", "new_step", "insert_after", "understand", "brief_understanding",
]

log = logging.getLogger("haqak.agent")

# case ids with an agent thread in progress (one run per case at a time)
_running: set[str] = set()
_running_lock = threading.Lock()
# Agent runs share one small server (512 MB on a free tier): run them one after another.
_slots = threading.BoundedSemaphore(int(__import__("os").environ.get("HAQAK_MAX_CONCURRENT_RUNS", "1")))


def _execute_pending(case: dict) -> None:
    for step in case["plan"]:
        if step["status"] in ("done", "failed", "skipped"):
            continue
        if step["tool"] == "generate_report":
            break
        if run_step(case, step) == PAUSE:
            store.save(case)
            return
    store.save(case)


def run_agent(case_id: str) -> None:
    """Full run from the user's goal. Runs in a background thread."""
    with _running_lock:
        if case_id in _running:
            return
        _running.add(case_id)
    try:
        case = store.get(case_id)
        current_case.set(case)
        case["status"] = "running"
        case.update(plan=[], facts=[], evidence=None, observations=[], timeline=[], retrievals=[], references=[],
                    questions=[], draft=None, approval=None, report=None, clarification_done=False,
                    audit=None, debate=None, followup=None)
        for d in case["documents"]:
            d["extraction"] = None
        emit(case, "phase", "Agent started", "بدأ الوكيل", {"llm": llm.status()})
        understand(case)
        u = case["understanding"]
        if u.get("requests_prohibited_action"):
            emit(case, "boundary", "Out of scope request noted: INSAF only prepares the file — it never submits complaints, "
                                   "contacts institutions, moves money or accesses accounts.",
                 "طلب خارج النطاق: إنصاف يُعدّ الملف فقط — لا يقدّم الشكاوى ولا يتواصل مع المؤسسات ولا يحوّل الأموال ولا يدخل الحسابات.",
                 {}, status="warning")
        if not u.get("is_complaint_preparation"):
            case["status"] = "needs_input"
            case["questions"] = [{"id": "scope", "status": "missing",
                                  "question": "يرجى وصف مشكلتك مع البنك أو الجهة المالية: ماذا حدث، ومتى، وما المبلغ، وما الذي تطلبه؟"
                                  if case["language"] == "ar" else
                                  "Please describe your problem with a bank or financial company: what happened, when, "
                                  "the amount involved, and what you want.",
                                  "question_en": "Describe the financial problem (what, when, amount, desired outcome).",
                                  "question_ar": "صف المشكلة المالية (ماذا، متى، المبلغ، النتيجة المطلوبة).",
                                  "label": "Problem description"}]
            emit(case, "pause", "This does not look like a financial complaint — asking the user to clarify",
                 "لا يبدو هذا شكوى مالية — يُطلب من المستخدم التوضيح", {"understanding": brief_understanding(u)},
                 status="waiting")
            store.save(case)
            return
        make_plan(case)
        _execute_pending(case)
    except Exception as exc:
        log.exception("agent run failed")
        case = store.get(case_id)
        case["status"] = "failed"
        emit(case, "error", f"Agent run failed: {type(exc).__name__}", "فشل تشغيل الوكيل", {"error": str(exc)[:300]},
             status="error")
    finally:
        with _running_lock:
            _running.discard(case_id)


def resume_agent(case_id: str) -> None:
    """Continue after the user answered (or skipped) the clarification questions."""
    with _running_lock:
        if case_id in _running:
            return
        _running.add(case_id)
    try:
        case = store.get(case_id)
        current_case.set(case)
        case["status"] = "running"
        case["clarification_done"] = True
        emit(case, "phase", "Resuming with the user's answers", "استئناف العمل بإجابات المستخدم",
             {"answers": {k: v.get("status") for k, v in case["answers"].items()}})
        # re-validate evidence with the new information before drafting
        for s in case["plan"]:
            if s["tool"] in ("check_evidence", "build_timeline", "audit_amounts", "bank_debate", "request_clarification",
                             "draft_complaint"):
                s["status"] = "pending"
        _execute_pending(case)
    except Exception as exc:
        log.exception("resume failed")
        case = store.get(case_id)
        case["status"] = "failed"
        emit(case, "error", f"Resume failed: {type(exc).__name__}", "فشل الاستئناف", {"error": str(exc)[:300]},
             status="error")
    finally:
        with _running_lock:
            _running.discard(case_id)


def is_running(case_id: str) -> bool:
    with _running_lock:
        return case_id in _running


def _queued(fn, case_id: str) -> None:
    with _slots:
        fn(case_id)


def start_background(fn, case_id: str) -> None:
    threading.Thread(target=_queued, args=(fn, case_id), daemon=True, name=f"agent-{case_id}").start()

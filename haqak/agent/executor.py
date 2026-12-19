"""Tool execution: runs ONE plan step by dispatching to a handler per tool.

Every handler is a real call into a module that does the work (no simulated results):
  extract_document      -> haqak.tools.extraction.extract_document   (PyMuPDF / RapidOCR)
  search_cbj_guidance   -> haqak.tools.retrieval.search_cbj_guidance (TF-IDF over official CBJ text)
  check_evidence        -> haqak.agent.facts / evidence / checks
  build_timeline        -> haqak.agent.timeline
  request_clarification -> haqak.agent.evidence.build_questions      (may PAUSE the agent)
  draft_complaint       -> haqak.agent.drafting                      (Claude or offline template)
  human_approval        -> always PAUSES (status awaiting_approval)
  generate_report       -> never executed by the agent; see haqak.approval.produce_report

A handler returns ``PAUSE`` to stop the run, or ``None`` to mark the step done and continue.
A handler exception marks the step "failed" with an error event; the agent keeps going.
"""
from __future__ import annotations

import logging
import time
import traceback

from haqak import store
from haqak.agent import llm
from haqak.agent.agents import HANDOFF, TOOL_AGENT, current_agent
from haqak.agent.audit import audit_amounts
from haqak.agent.debate import prepared_answers_section, run_debate
from haqak.agent.drafting import draft_offline, draft_with_claude
from haqak.agent.events import emit, message
from haqak.agent.evidence import (build_questions, collect_facts, consistency_checks, escalation_assessment,
                                  evaluate_evidence)
from haqak.agent.planning import TOOL_LABELS_AR, insert_after, new_step
from haqak.agent.timeline import build_timeline
from haqak.approval import content_hash
from haqak.tools.extraction import extract_document
from haqak.tools.retrieval import search_cbj_guidance

log = logging.getLogger("haqak.agent")

PAUSE = "pause"
CONTINUE = "continue"


def _doc(case: dict, doc_id: str) -> dict:
    return next(d for d in case["documents"] if d["id"] == doc_id)


def _extract_document(case: dict, step: dict, t0: float) -> str | None:
    """Read one uploaded file (text layer or OCR) and store its fields.

    Observation-driven re-planning: a provider response adds an escalation search step; an
    unreadable file is announced (the evidence check will then ask for a clearer copy)."""
    tool = step["tool"]
    title_ar = TOOL_LABELS_AR.get(step["tool"], step["tool"])
    d = _doc(case, step["doc_id"])
    emit(case, "tool_call", f"Calling extract_document on {d['filename']}", f"{title_ar}: {d['filename']}",
         {"tool": tool, "args": {"doc_id": d["id"], "file": d["filename"]}}, status="running")
    res = extract_document(d["path"], d["filename"])
    d["extraction"] = res
    summary = {"doc_type": res["doc_type"], "pages": res["page_count"], "methods": res["methods"],
               "field_counts": res["field_counts"], "warnings": res["warnings"]}
    step["result"] = summary
    emit(case, "tool_result", f"Extracted {sum(res['field_counts'].values())} fields from {d['filename']}",
         f"تم استخراج {sum(res['field_counts'].values())} حقلاً من {d['filename']}",
         {"tool": tool, **summary}, status="ok" if not res["warnings"] else "warning",
         duration_ms=(time.perf_counter() - t0) * 1000)
    # observation-driven re-planning
    if res["doc_type"] == "provider_response" and not any(
            "escalat" in s.get("query", "") for s in case["plan"]):
        new = new_step("search_cbj_guidance",
                       "A provider response was found: look up how to escalate to the CBJ if unsatisfied.",
                       "تم العثور على رد من مقدّم الخدمة: البحث عن طريقة التصعيد للبنك المركزي.",
                       query="customer not convinced with provider response escalate complaint to CBJ reference number",
                       origin="replan")
        insert_after(case, "search_cbj_guidance", new)
        emit(case, "plan_revised", "Plan revised: provider response detected → escalation lookup added",
             "تعديل الخطة: اكتُشف رد مقدّم الخدمة ← أضيف بحث عن التصعيد", {"added_step": new["id"]})
    if any(w.startswith(("unreadable", "encrypted", "unsupported")) or "no_readable_text" in w
           for w in res["warnings"]):
        emit(case, "plan_revised", f"{d['filename']} is (partly) unreadable → will ask for a clearer copy",
             f"{d['filename']} غير مقروء (جزئياً) ← سيُطلب نسخة أوضح", {"warnings": res["warnings"]},
             status="warning")

def _search_cbj_guidance(case: dict, step: dict, t0: float) -> str | None:
    """Retrieve official CBJ passages for ``step['query']`` and add new ones to the references."""
    tool = step["tool"]
    title_ar = TOOL_LABELS_AR.get(step["tool"], step["tool"])
    emit(case, "tool_call", f"Calling search_cbj_guidance: “{step['query'][:70]}”",
         f"{title_ar}: “{step['query'][:70]}”", {"tool": tool, "args": {"query": step["query"]}},
         status="running")
    res = search_cbj_guidance(step["query"], k=3)
    case["retrievals"].append({"step": step["id"], **res})
    for h in res["hits"]:
        if h["chunk_id"] not in {r["chunk_id"] for r in case["references"]}:
            case["references"].append({**h, "provenance": "official_source", "query": step["query"]})
    step["result"] = {"hits": [(h["title"], h["locator"], h["score"]) for h in res["hits"]]}
    emit(case, "tool_result", f"Retrieved {len(res['hits'])} official passages",
         f"تم استرجاع {len(res['hits'])} مقاطع رسمية",
         {"tool": tool, "hits": [{"title": h["title"], "locator": h["locator"], "score": h["score"],
                                  "url": h["url"]} for h in res["hits"]], "kb_size": res.get("kb_size")},
         status="ok" if res["hits"] else "warning", duration_ms=(time.perf_counter() - t0) * 1000)

def _check_evidence(case: dict, step: dict, t0: float) -> str | None:
    """Collect facts, evaluate the checklist, decide the route, run consistency checks."""
    tool = step["tool"]
    case["facts"] = collect_facts(case)
    case["evidence"] = evaluate_evidence(case)
    case["route"] = escalation_assessment(case)
    case["evidence"] = evaluate_evidence(case)  # re-run: route may use complaint date
    case["observations"] = consistency_checks(case)
    c = case["evidence"]["counts"]
    step["result"] = {**c, "observations": len(case["observations"])}
    emit(case, "tool_result", f"Evidence check: {c['present']} present · {c['missing']} missing · "
                              f"{c['uncertain']} uncertain · {len(case['observations'])} observations",
         f"فحص الأدلة: {c['present']} متوفر · {c['missing']} ناقص · {c['uncertain']} غير مؤكد · "
         f"{len(case['observations'])} ملاحظات",
         {"tool": tool, "counts": c, "missing": [i["id"] for i in case["evidence"]["items"]
                                                 if i["status"] == "missing"],
          "observations": [o["type"] for o in case["observations"]], "route": case["route"]["route"]},
         duration_ms=(time.perf_counter() - t0) * 1000)

def _build_timeline(case: dict, step: dict, t0: float) -> str | None:
    """Order all dated facts chronologically."""
    tool = step["tool"]
    case["timeline"] = build_timeline(case)
    step["result"] = {"events": len(case["timeline"])}
    emit(case, "tool_result", f"Timeline built: {len(case['timeline'])} dated events",
         f"تم بناء التسلسل الزمني: {len(case['timeline'])} حدثاً", {"tool": tool},
         duration_ms=(time.perf_counter() - t0) * 1000)

def _audit_amounts(case: dict, step: dict, t0: float) -> str | None:
    """Financial Auditor: recompute charged vs due for every finding, with proof rows."""
    tool = step["tool"]
    emit(case, "tool_call", "Calling audit_amounts (Decimal recalculation)", "إعادة حساب المبالغ بالكود",
         {"tool": tool, "args": {"observations": [o["type"] for o in case.get("observations") or []]}}, status="running")
    case["audit"] = audit_amounts(case)
    a = case["audit"]
    step["result"] = {"items": len(a["items"]), "total_owed": a["total_owed"], "currency": a["currency"]}
    emit(case, "tool_result", f"Amount owed to the customer: {a['total_owed']} {a['currency']} ({len(a['items'])} finding(s))",
         f"المبلغ المستحق للعميل: {a['total_owed']} {a['currency']} ({len(a['items'])} بند)",
         {"tool": tool, **step["result"], "calculations": [i["calculation_en"] for i in a["items"]]},
         duration_ms=(time.perf_counter() - t0) * 1000)
    if a["items"]:
        message(case, "auditor", "bank_advocate",
                f"Recalculated: the customer is owed {a['total_owed']} {a['currency']}. Try to reject that.",
                f"أعدت الحساب: للعميل {a['total_owed']} {a['currency']}. حاول ترفض هذا.", {"kind": "handoff"})


def _bank_debate(case: dict, step: dict, t0: float) -> str | None:
    """Bank's Advocate vs Defender, scored by the Judge (see haqak.agent.debate)."""
    tool = step["tool"]
    emit(case, "tool_call", "Debate started: Bank's Advocate vs Insaf Defender", "بدأت المناظرة: محامي البنك ضد محامي إنصاف",
         {"tool": tool}, status="running", agent="judge")
    d = run_debate(case)
    case["debate"] = d
    counts = {}
    for r in d["rounds"]:
        counts[r["verdict"]] = counts.get(r["verdict"], 0) + 1
    step["result"] = {"score": d["score"], "level": d["level"], "rounds": len(d["rounds"]), "verdicts": counts}
    prev = d.get("previous_score")
    trend_en = f" (was {prev}%)" if prev is not None and prev != d["score"] else ""
    trend_ar = f" (كان {prev}٪)" if prev is not None and prev != d["score"] else ""
    emit(case, "tool_result", f"Complaint strength: {d['score']}% — {d['label_en']}{trend_en}",
         f"قوة الشكوى: {d['score']}٪ — {d['label_ar']}{trend_ar}", {"tool": tool, **step["result"], "ai": d.get("ai")},
         status="ok" if d["level"] == "strong" else "warning", duration_ms=(time.perf_counter() - t0) * 1000,
         agent="judge")


def _request_clarification(case: dict, step: dict, t0: float) -> str | None:
    """Pause with questions for missing/uncertain items (only once per run)."""
    qs = build_questions(case)
    case["questions"] = qs
    if qs and not case.get("clarification_done"):
        step["status"] = "waiting"
        case["status"] = "needs_input"
        emit(case, "pause", f"Paused: {len(qs)} question(s) for the user", f"توقف: {len(qs)} سؤال للمستخدم",
             {"questions": [q["id"] for q in qs]}, status="waiting")
        return PAUSE
    step["result"] = {"questions": 0 if not qs else len(qs), "skipped_by_user": bool(qs)}
    emit(case, "phase", "No blocking questions — continuing" if not qs else "User chose to continue with open items",
         "لا أسئلة معلّقة — المتابعة" if not qs else "اختار المستخدم المتابعة مع وجود بنود مفتوحة", {})

def _draft_complaint(case: dict, step: dict, t0: float) -> str | None:
    """Draft the complaint from the fact sheet (Claude, or the offline template on fallback)."""
    tool = step["tool"]
    draft, meta = None, {}
    if llm.status()["available"]:
        try:
            draft, meta = draft_with_claude(case)
        except llm.LLMError as exc:
            emit(case, "fallback", "AI drafting failed — template used", "تعذّرت الصياغة بالذكاء الاصطناعي — استخدام القالب",
                 {"reason": str(exc)}, status="warning")
    if draft is None:
        draft = draft_offline(case)
    annex = prepared_answers_section(case)
    if annex:
        draft["body"] = draft["body"].rstrip() + "\n" + annex
        draft["prepared_answers"] = sum(1 for r in (case.get("debate") or {}).get("rounds", [])
                                        if r["verdict"] == "rebutted")
    case["draft"] = draft
    step["result"] = {"engine": draft["engine"], "chars": len(draft["body"]),
                      "grounding_warnings": draft.get("grounding_warnings", [])}
    emit(case, "tool_result", f"Complaint draft prepared ({draft['engine']})", f"تم إعداد مسودة الشكوى ({draft['engine']})",
         {"tool": tool, **meta, **step["result"]}, duration_ms=(time.perf_counter() - t0) * 1000)

def _human_approval(case: dict, step: dict, t0: float) -> str | None:
    """Stop. The case waits for the user's review; ``review_hash`` fingerprints what is shown."""
    step["status"] = "waiting"
    case["status"] = "awaiting_approval"
    case["review_hash"] = content_hash(case)
    emit(case, "pause", "Waiting for human approval — nothing is generated until you approve",
         "بانتظار موافقة المستخدم — لن يُنشأ أي شيء قبل موافقتك", {"content_hash": case["review_hash"]},
         status="waiting")
    return PAUSE

def _generate_report(case: dict, step: dict, t0: float) -> str | None:
    """Never runs here: only the approval-checked API endpoint (haqak.approval) may build the PDF."""
    step["status"] = "pending"
    return PAUSE  # only the API's approval-checked endpoint may run this tool


HANDLERS = {
    "extract_document": _extract_document,
    "search_cbj_guidance": _search_cbj_guidance,
    "check_evidence": _check_evidence,
    "build_timeline": _build_timeline,
    "audit_amounts": _audit_amounts,
    "bank_debate": _bank_debate,
    "request_clarification": _request_clarification,
    "draft_complaint": _draft_complaint,
    "human_approval": _human_approval,
    "generate_report": _generate_report,
}


def run_step(case: dict, step: dict) -> str:
    """Execute one plan step. Returns ``CONTINUE`` or ``PAUSE``."""
    tool = step["tool"]
    step["status"] = "running"
    store.save(case)
    t0 = time.perf_counter()
    title_ar = TOOL_LABELS_AR.get(tool, tool)
    handler = HANDLERS.get(tool)
    agent = TOOL_AGENT.get(tool, "orchestrator")
    if tool in HANDOFF:
        en, ar = HANDOFF[tool]
        doc = next((d["filename"] for d in case["documents"] if d["id"] == step.get("doc_id")), "")
        target = "bank_advocate" if tool == "bank_debate" else agent
        message(case, "orchestrator", target, en.format(doc=doc, query=step.get("query", "")[:70]),
                ar.format(doc=doc, query=step.get("query", "")[:70]), {"kind": "handoff", "step": step["id"]})
    token = current_agent.set(agent)
    try:
        if handler and handler(case, step, t0) == PAUSE:
            return PAUSE
    except Exception as exc:  # a tool failure must not crash the agent
        log.exception("step failed")
        step["status"] = "failed"
        step["result"] = {"error": f"{type(exc).__name__}: {exc}"}
        emit(case, "error", f"Step {step['id']} ({tool}) failed: {type(exc).__name__}",
             f"فشلت الخطوة {step['id']} ({title_ar})", {"error": str(exc)[:300],
                                                       "trace": traceback.format_exc()[-800:]}, status="error")
        return CONTINUE
    finally:
        current_agent.reset(token)
    step["status"] = "done"
    store.save(case)
    return CONTINUE

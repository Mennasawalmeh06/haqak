"""Planning: which tools to call, in what order, for THIS case.

  plan_with_claude  -> Claude proposes the steps (structured JSON, tool names from ``TOOLS``)
  plan_offline      -> rule planner (case-specific: one extraction per document, issue-specific
                       CBJ queries, an extra escalation query when the provider did not respond)
  validate_plan     -> safety invariants enforced on ANY plan (see its docstring)
  make_plan         -> picks the engine, validates, stores ``case["plan"]`` and logs a "plan" event

A plan step is a dict: {id, tool, doc_id, query, reason, reason_ar, status, origin, result}
  status: pending | running | done | waiting | failed | skipped
  origin: ai | planner | validator | replan
"""
from __future__ import annotations

import json
import time

from haqak.agent import llm
from haqak.agent.events import emit
from haqak.agent.understanding import ISSUE_TYPES, brief_understanding

TOOLS = {
    "extract_document": "Read one uploaded file (PyMuPDF text layer, OCR for scans) and extract dates, "
                        "amounts, reference numbers, institutions, fees and clauses with page numbers. Args: doc_id.",
    "search_cbj_guidance": "Search the curated knowledge base of official Central Bank of Jordan consumer-protection "
                           "publications. Args: query (English works best; the official sources are in English).",
    "check_evidence": "Validate collected facts against the complaint requirements; list present/missing/uncertain "
                      "items and consistency observations. No args.",
    "build_timeline": "Order all dated facts chronologically with their sources. No args.",
    "audit_amounts": "Financial Auditor: recalculate the disputed charges in code and compute how much the customer "
                     "is owed, with the document row that proves each number. No args.",
    "bank_debate": "Adversarial stress test: the Bank's Advocate raises the objections a bank would use, the "
                   "Defender answers with cited evidence, the Judge scores the complaint's strength. No args.",
    "request_clarification": "Pause and ask the user for missing or uncertain information. No args.",
    "draft_complaint": "Write the complaint draft from the verified fact sheet only. No args.",
    "human_approval": "Stop and wait for the user's explicit approval. No args.",
    "generate_report": "Generate the final PDF report. Only runs after approval. No args.",
}
TOOL_LABELS_AR = {
    "extract_document": "استخراج بيانات المستند", "search_cbj_guidance": "البحث في إرشادات البنك المركزي",
    "check_evidence": "فحص اكتمال الأدلة", "build_timeline": "بناء التسلسل الزمني",
    "audit_amounts": "إعادة حساب المبالغ المستحقة", "bank_debate": "مناظرة محامي البنك",
    "request_clarification": "طلب توضيح من المستخدم", "draft_complaint": "صياغة مسودة الشكوى",
    "human_approval": "موافقة المستخدم", "generate_report": "إنشاء التقرير النهائي",
}
BASE_PROCEDURE_QUERY = "file a complaint with the CBJ first lodge complaint with financial service provider response"


# ------------------------------------------------------------------ planning
PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "rationale": {"type": "string"},
        "steps": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "tool": {"type": "string", "enum": list(TOOLS)},
                "doc_id": {"type": "string", "description": "for extract_document, else empty"},
                "query": {"type": "string", "description": "for search_cbj_guidance, else empty"},
                "reason": {"type": "string"},
            },
            "required": ["tool", "doc_id", "query", "reason"],
            "additionalProperties": False}},
    },
    "required": ["rationale", "steps"],
    "additionalProperties": False,
}
PLAN_SYSTEM = """You are the planning step of HAQAK (complaint-preparation agent, Jordan).
Create an ordered plan of tool calls for THIS case. Available tools:
{tools}
Guidance: extract every uploaded document that is relevant; write 1-4 focused English search queries about the
complaint procedure and the specific issue; check evidence before drafting; ask for clarification when information
is missing; run audit_amounts and bank_debate after the evidence check and before drafting;
finish with draft_complaint then human_approval then generate_report. Give a short reason per step."""


def new_step(tool: str, reason_en: str, reason_ar: str = "", doc_id: str = "", query: str = "", origin: str = "planner"):
    return {"id": "", "tool": tool, "doc_id": doc_id, "query": query, "reason": reason_en,
            "reason_ar": reason_ar or reason_en, "status": "pending", "origin": origin, "result": None}


def plan_offline(case: dict) -> list[dict]:
    u = case["understanding"]
    steps = []
    for d in case["documents"]:
        steps.append(new_step("extract_document", f"Read '{d['filename']}' and extract dated facts, amounts and references.",
                           f"قراءة '{d['filename']}' واستخراج التواريخ والمبالغ والمراجع.", doc_id=d["id"]))
    steps.append(new_step("search_cbj_guidance", "Find the official complaint route and escalation conditions.",
                       "إيجاد مسار الشكوى الرسمي وشروط التصعيد.", query=BASE_PROCEDURE_QUERY))
    for q in ISSUE_TYPES.get(u.get("issue_type"), {}).get("queries", [])[:2]:
        steps.append(new_step("search_cbj_guidance", f"Find official guidance specific to this issue: {q}.",
                           "إيجاد إرشادات رسمية خاصة بهذه المشكلة.", query=q))
    if u.get("prior_complaint_to_provider") == "yes" and u.get("provider_responded") == "no":
        steps.append(new_step("search_cbj_guidance", "The provider did not respond: check the response period and escalation.",
                           "لم يرد مقدّم الخدمة: التحقق من مدة الرد وشروط التصعيد.",
                           query="provider does not respond within the period complaint escalate CBJ up to 30 days"))
    steps += [
        new_step("check_evidence", "Compare the facts with the requirements for this complaint type.",
              "مقارنة الحقائق بمتطلبات هذا النوع من الشكاوى."),
        new_step("build_timeline", "Order the dated facts chronologically.", "ترتيب الوقائع المؤرخة زمنياً."),
        new_step("audit_amounts", "Recalculate the disputed charges and compute the amount owed.",
              "إعادة حساب الرسوم محل الاعتراض وحساب المبلغ المستحق."),
        new_step("bank_debate", "Let the Bank's Advocate attack the file before the bank does.",
              "ترك محامي البنك يهاجم الملف قبل أن يفعل البنك."),
        new_step("request_clarification", "Ask only for information that is missing or uncertain.",
              "السؤال فقط عن المعلومات الناقصة أو غير المؤكدة."),
        new_step("draft_complaint", "Prepare the complaint draft from verified facts only.",
              "إعداد مسودة الشكوى من الحقائق المتحقق منها فقط."),
        new_step("human_approval", "Stop for the user's review and explicit approval.", "التوقف لمراجعة المستخدم وموافقته الصريحة."),
        new_step("generate_report", "Produce the PDF report after approval.", "إنتاج تقرير PDF بعد الموافقة."),
    ]
    return steps


def plan_with_claude(case: dict) -> tuple[list[dict], dict, str]:
    u = case["understanding"]
    tools = "\n".join(f"- {k}: {v}" for k, v in TOOLS.items())
    user = json.dumps({"understanding": brief_understanding(u), "user_message": case["narrative"],
                       "documents": [{"doc_id": d["id"], "filename": d["filename"], "size_kb": d["size"] // 1024}
                                     for d in case["documents"]]}, ensure_ascii=False, indent=1)
    data, meta = llm.json_call(PLAN_SYSTEM.format(tools=tools), user, PLAN_SCHEMA, max_tokens=4000)
    steps = [new_step(s["tool"], s["reason"], doc_id=s.get("doc_id", ""), query=s.get("query", ""), origin="ai")
             for s in data["steps"]]
    return steps, meta, data.get("rationale", "")


def validate_plan(case: dict, steps: list[dict]) -> tuple[list[dict], list[str]]:
    """Enforce safety invariants on ANY plan (Claude's or offline). Returns (plan, changes)."""
    changes: list[str] = []
    doc_ids = {d["id"] for d in case["documents"]}
    clean = []
    for s in steps:
        if s["tool"] not in TOOLS:
            changes.append(f"removed unknown tool '{s['tool']}'")
            continue
        if s["tool"] == "extract_document" and s["doc_id"] not in doc_ids:
            changes.append(f"removed extraction of unknown document '{s['doc_id']}'")
            continue
        if s["tool"] == "search_cbj_guidance" and not s["query"].strip():
            changes.append("removed search step with empty query")
            continue
        if s["tool"] in ("human_approval", "generate_report"):
            continue  # re-appended at the end in the mandatory order
        clean.append(s)
    extracted = {s["doc_id"] for s in clean if s["tool"] == "extract_document"}
    for d in case["documents"]:
        if d["id"] not in extracted:
            clean.insert(0, new_step("extract_document", f"Read '{d['filename']}' (added by validator: every upload is read).",
                                  f"قراءة '{d['filename']}' (أضافها المدقق).", doc_id=d["id"], origin="validator"))
            changes.append(f"added extraction of {d['filename']}")
    if not any(s["tool"] == "search_cbj_guidance" for s in clean):
        clean.append(new_step("search_cbj_guidance", "Official complaint route (added by validator).",
                           "مسار الشكوى الرسمي (أضافه المدقق).", query=BASE_PROCEDURE_QUERY, origin="validator"))
        changes.append("added official-procedure search")
    for tool in ("check_evidence", "build_timeline", "audit_amounts", "bank_debate", "request_clarification",
                 "draft_complaint"):
        if not any(s["tool"] == tool for s in clean):
            clean.append(new_step(tool, f"{tool} (added by validator).", origin="validator"))
            changes.append(f"added {tool}")
    # ordering invariant: extraction & retrieval before check; check before draft
    order = {"extract_document": 0, "search_cbj_guidance": 1, "check_evidence": 2, "build_timeline": 3,
             "audit_amounts": 4, "bank_debate": 5, "request_clarification": 6, "draft_complaint": 7}
    sorted_steps = sorted(clean, key=lambda s: order[s["tool"]])
    if [s["tool"] for s in sorted_steps] != [s["tool"] for s in clean]:
        changes.append("re-ordered steps so evidence is checked before drafting")
    clean = sorted_steps
    clean.append(new_step("human_approval", "Stop for the user's review and explicit approval.",
                       "التوقف لمراجعة المستخدم وموافقته الصريحة.", origin="validator"))
    clean.append(new_step("generate_report", "Produce the PDF report after approval.", "إنتاج تقرير PDF بعد الموافقة.",
                       origin="validator"))
    for i, s in enumerate(clean, 1):
        s["id"] = f"S{i}"
    return clean, changes


def make_plan(case: dict) -> None:
    t0 = time.perf_counter()
    steps, engine, meta, rationale = None, "offline_rules", {}, ""
    if llm.status()["available"]:
        try:
            steps, meta, rationale = plan_with_claude(case)
            engine = meta.get("provider") or "ai"
        except llm.LLMError as exc:
            emit(case, "fallback", "AI planning failed — offline planner used", "تعذّر التخطيط بالذكاء الاصطناعي — استخدام المخطط المحلي",
                 {"reason": str(exc)}, status="warning")
    if steps is None:
        steps = plan_offline(case)
    plan, changes = validate_plan(case, steps)
    case["plan"] = plan
    emit(case, "plan", f"Plan created: {len(plan)} steps ({engine})", f"تم إنشاء الخطة: {len(plan)} خطوة ({engine})",
         {"engine": engine, "rationale": rationale, "validator_changes": changes, **meta,
          "steps": [{"id": s["id"], "tool": s["tool"], "doc_id": s["doc_id"], "query": s["query"]} for s in plan]},
         duration_ms=(time.perf_counter() - t0) * 1000)



def insert_after(case: dict, after_tool: str, step: dict) -> None:
    idx = max(i for i, s in enumerate(case["plan"]) if s["tool"] == after_tool)
    case["plan"].insert(idx + 1, step)
    for i, s in enumerate(case["plan"], 1):
        s["id"] = f"S{i}"


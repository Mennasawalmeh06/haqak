"""Evidence validation: compares the collected facts with the requirements for this issue type.

  evaluate_evidence      -> checklist of present / missing / uncertain items (never infers a fact)
  escalation_assessment  -> which complaint route applies (provider first, CBJ after 30 days / response)
  build_questions        -> clarification questions for missing / uncertain items only

This module used to also contain understanding, requirements, facts, checks and timeline code.
Those now live in their own modules; their names are re-exported below so existing imports
(``from haqak.agent.evidence import ISSUE_TYPES`` …) keep working.
"""
from __future__ import annotations

import re
from datetime import date, datetime

from haqak import config
from haqak.agent.checks import consistency_checks, row_date, row_description  # noqa: F401
from haqak.agent.facts import (active_facts, collect_facts, docs_of_type, get_answer,  # noqa: F401
                               new_fact)
from haqak.agent.requirements import (COMMON_REQS, REQUIREMENTS, TYPE_REQS, kb_chunks,  # noqa: F401
                                      official, required_items, requirement_basis)
from haqak.agent.timeline import build_timeline  # noqa: F401
from haqak.agent.understanding import (ARABIC_RE, FINANCIAL_HINTS, ISSUE_TYPES, OUTCOME_KW,  # noqa: F401
                                       PROBLEM_SIGNAL, PROHIBITED_ACTIONS, detect_language,
                                       understand_offline)
from haqak.tools.extraction import extract_fields

__all__ = [
    # defined here
    "evaluate_evidence", "complaint_date", "escalation_assessment", "build_questions",
    # re-exported from the modules this file was split into
    "consistency_checks", "row_date", "row_description", "active_facts", "collect_facts", "docs_of_type",
    "get_answer", "new_fact", "COMMON_REQS", "REQUIREMENTS", "TYPE_REQS", "kb_chunks", "official",
    "required_items", "requirement_basis", "build_timeline", "ARABIC_RE", "FINANCIAL_HINTS", "ISSUE_TYPES",
    "OUTCOME_KW", "PROBLEM_SIGNAL", "PROHIBITED_ACTIONS", "detect_language", "understand_offline",
]


def evaluate_evidence(case: dict, today: date | None = None) -> dict:
    """Python validation: compares the collected facts with the requirements for this issue type.
    Never infers a missing fact — an item is 'present' only with concrete evidence."""
    today = today or config.today()
    u = case.get("understanding") or {}
    facts = case.get("facts") or []
    narrative = case.get("narrative", "")
    items = []

    def item(req_id, status, evidence, note_en="", note_ar=""):
        r = REQUIREMENTS[req_id]
        basis = requirement_basis(req_id)
        ans = get_answer(case, req_id)
        if status != "present" and ans and ans.get("status") == "provided":
            status, evidence = "present", evidence + [f"User answer: {ans['value']}"]
            note_en = (note_en + " Provided by the user (not verified).").strip()
            note_ar = (note_ar + " قدّمه المستخدم (غير متحقق منه).").strip()
        elif status == "missing" and ans and ans.get("status") == "not_available":
            note_en = (note_en + " User confirmed this is not available.").strip()
            note_ar = (note_ar + " أكّد المستخدم أنه غير متوفر.").strip()
        items.append({"id": req_id, "label_en": r["en"], "label_ar": r["ar"], "status": status,
                      "evidence": evidence, "note_en": note_en, "note_ar": note_ar,
                      "basis": basis, "basis_type": "official_source" if basis else "haqak_practice",
                      "question_en": r["q_en"], "question_ar": r["q_ar"]})

    doc_facts = active_facts(facts, provenance="document_extracted")
    for req in required_items(u):
        if req == "provider_identified":
            names = sorted({f["value"] for f in active_facts(facts, "institution")})
            if names:
                item(req, "present", [f"{n}" for n in names[:3]])
            elif u.get("institution_name"):
                item(req, "present", [u["institution_name"] + " (from your description)"])
            elif u.get("institution_type") not in (None, "unknown"):
                item(req, "uncertain", [f"Type mentioned: {u['institution_type']}"],
                     "The type of provider is mentioned but not its name.", "ذُكر نوع الجهة دون اسمها.")
            else:
                item(req, "missing", [])
        elif req == "account_reference":
            refs = [f for f in active_facts(facts, "reference")
                    if not re.match(r"(CMP|TRX|RCP|STM)", f["normalized"] or f["value"], re.I)]
            card = re.search(r"(XXXX[- ]?){2,3}\d{4}|ending (in )?\d{4}|\*{2,}\d{4}|آخر.{0,10}\d{4}",
                             narrative + " " + " ".join(f.get("snippet") or "" for f in doc_facts), re.I)
            if card:
                item(req, "present", [card.group(0)] + [f"{f['value']} — {f['source']}" for f in refs[:2]])
            elif refs:
                low = [f for f in refs if f["confidence"] == "low"]
                item(req, "uncertain" if len(low) == len(refs) else "present",
                     [f"{f['value']} — {f['source']}" + (f" p.{f['page']}" if f['page'] else "") for f in refs[:3]],
                     "Read by OCR with low confidence — please confirm." if low and len(low) == len(refs) else "")
            else:
                item(req, "missing", [])
        elif req == "incident_date":
            dates = [f for f in active_facts(facts, "date") if f.get("normalized")]
            if dates:
                bad = [f for f in dates if "invalid_date" in f["flags"]]
                fee_dates = sorted({d.isoformat() for d in (row_date(f.get("snippet") or "")
                                                            for f in active_facts(facts, "fee")) if d})
                item(req, "present", (fee_dates or sorted({f["normalized"] for f in dates}))[:4],
                     "Dates are read as DD/MM/YYYY." if any("assumed_day_month_order" in f["flags"] for f in dates)
                     else "", "تُقرأ التواريخ بصيغة يوم/شهر/سنة." if any(
                        "assumed_day_month_order" in f["flags"] for f in dates) else "")
                if bad:
                    items[-1]["status"] = "uncertain"
            elif re.search(r"yesterday|last (week|month)|ago|recently|أمس|الشهر الماضي|الأسبوع الماضي|منذ", narrative, re.I):
                item(req, "uncertain", ["Relative date in description"],
                     "Only a relative date was given (e.g. 'last month'); an exact date is needed.",
                     "ذُكر تاريخ تقريبي فقط (مثل 'الشهر الماضي')؛ يلزم تاريخ محدد.")
            else:
                item(req, "missing", [])
        elif req == "disputed_amount":
            user_amts = {f["normalized"] for f in active_facts(facts, "amount", "user_provided")}
            doc_amts = {f["normalized"] for f in active_facts(facts, "amount", "document_extracted")}
            fees = active_facts(facts, "fee")
            if user_amts and doc_amts and not (user_amts & doc_amts):
                item(req, "uncertain", sorted(user_amts)[:3] + sorted(doc_amts)[:3],
                     "The amount you stated does not match any amount found in the documents.",
                     "المبلغ الذي ذكرته لا يطابق أي مبلغ في الوثائق المرفوعة.")
            elif user_amts or fees:
                ev = sorted(user_amts)[:3] + [f"{f['value'][:60]}: {f['normalized']}" for f in fees[:3]]
                item(req, "present", ev)
            elif doc_amts:
                item(req, "uncertain", sorted(doc_amts)[:4],
                     "Amounts were found in documents but it is unclear which one is disputed.",
                     "وُجدت مبالغ في الوثائق لكن لم يتضح أيّها محل الاعتراض.")
            else:
                item(req, "missing", [])
        elif req == "issue_description":
            words = len(re.findall(r"\w+", narrative))
            if words >= 12:
                item(req, "present", [f"{words} words"])
            elif words >= 4:
                item(req, "uncertain", [f"{words} words"], "The description is very short.", "الوصف قصير جداً.")
            else:
                item(req, "missing", [])
        elif req == "desired_outcome":
            outs = u.get("desired_outcomes") or []
            if outs:
                item(req, "present", outs)
            else:
                item(req, "missing", [])
        elif req == "provider_complaint_filed":
            cmp_refs = [f for f in active_facts(facts, "reference") if re.match(r"CMP", f["normalized"] or "", re.I)]
            receipts = docs_of_type(case, "complaint_receipt", "provider_response")
            if cmp_refs or receipts:
                ev = [f"{f['value']} — {f['source']}" for f in cmp_refs[:2]] + [d["filename"] for d in receipts[:2]]
                item(req, "present", ev)
            elif u.get("prior_complaint_to_provider") == "yes":
                item(req, "uncertain", ["Stated in your description"],
                     "You said you complained, but no complaint reference number was found.",
                     "ذكرتَ أنك قدّمت شكوى، لكن لم يُعثر على رقم مرجعي للشكوى.")
            else:
                item(req, "missing", [],
                     "CBJ guidance says the complaint must first be lodged with the provider.",
                     "تشير إرشادات البنك المركزي إلى وجوب تقديم الشكوى أولاً لدى مقدّم الخدمة.")
        elif req == "provider_response":
            resp = docs_of_type(case, "provider_response")
            if resp:
                item(req, "present", [d["filename"] for d in resp])
            else:
                cdate = complaint_date(case)
                if u.get("provider_responded") == "no" and cdate:
                    days = (today - cdate).days
                    if days > 30:
                        item(req, "present", [f"No response; complaint dated {cdate.isoformat()} ({days} days ago)"],
                             "More than 30 days have passed without a response (CBJ FAQ Q8: up to 30 days).",
                             "مرّ أكثر من 30 يوماً دون رد (الأسئلة الشائعة للبنك المركزي، س8: حتى 30 يوماً).")
                    else:
                        item(req, "uncertain", [f"Complaint dated {cdate.isoformat()} ({days} days ago)"],
                             "The provider's response period (up to 30 days) may not have ended yet.",
                             "قد لا تكون مدة رد مقدّم الخدمة (حتى 30 يوماً) قد انتهت بعد.")
                elif u.get("provider_responded") == "no":
                    item(req, "uncertain", ["No response (stated)"],
                         "You said there was no response, but the complaint date is unknown.",
                         "ذكرتَ عدم وجود رد، لكن تاريخ الشكوى غير معروف.")
                elif u.get("provider_responded") == "yes":
                    item(req, "uncertain", ["Response mentioned but not uploaded"],
                         "A response was mentioned but not uploaded.", "ذُكر وجود رد لكنه لم يُرفع.")
                else:
                    item(req, "missing", [])
        elif req == "contract_terms":
            docs = docs_of_type(case, "contract")
            clauses = active_facts(facts, "clause")
            if docs or clauses:
                item(req, "present", [d["filename"] for d in docs] + [c["value"][:70] for c in clauses[:2]])
            else:
                item(req, "missing", [])
        elif req == "statement_of_charge":
            docs = docs_of_type(case, "account_statement", "receipt")
            if docs:
                item(req, "present", [d["filename"] for d in docs])
            else:
                item(req, "missing", [])
        elif req == "change_notification":
            if re.search(r"notif|sms|letter|e-?mail|إشعار|اشعار|رسالة|أبلغ", narrative, re.I):
                item(req, "uncertain", ["Mentioned in your description"],
                     "Please state whether a notification was received and when.",
                     "يرجى توضيح ما إذا وصلك إشعار ومتى.")
            else:
                item(req, "missing", [])
        elif req == "report_to_bank_date":
            if u.get("prior_complaint_to_provider") == "yes" and active_facts(facts, "date", "user_provided"):
                item(req, "present", ["Stated in your description"])
            else:
                item(req, "missing", [])

    # unreadable documents are an uncertainty in themselves
    for d in case.get("documents", []):
        ex = d.get("extraction") or {}
        if any(w.startswith(("unreadable_file", "encrypted", "unsupported", "image_uploaded_but"))
               or "little_or_no_readable_text" in w for w in ex.get("warnings", [])):
            items.append({"id": f"doc_readable:{d['id']}", "label_en": f"Readable copy of {d['filename']}",
                          "label_ar": f"نسخة مقروءة من {d['filename']}", "status": "uncertain",
                          "evidence": ex.get("warnings", []),
                          "note_en": "Part or all of this file could not be read. Upload a clearer copy.",
                          "note_ar": "تعذّرت قراءة الملف كلياً أو جزئياً. يرجى رفع نسخة أوضح.",
                          "basis": None, "basis_type": "haqak_practice",
                          "question_en": f"Can you upload a clearer copy of {d['filename']}?",
                          "question_ar": f"هل يمكنك رفع نسخة أوضح من {d['filename']}؟"})
    counts = {s: sum(1 for i in items if i["status"] == s) for s in ("present", "missing", "uncertain")}
    return {"items": items, "counts": counts, "evaluated_at": datetime.now().isoformat(timespec="seconds")}


def complaint_date(case: dict) -> date | None:
    """Date of the complaint to the provider: from a complaint-reference snippet or the user's answer."""
    for f in case.get("facts") or []:
        if f["kind"] == "date" and f.get("normalized") and f.get("snippet") and \
                re.search(r"complain|شكو", f["snippet"], re.I) and f.get("included", True):
            try:
                return date.fromisoformat(f["normalized"])
            except ValueError:
                pass
    for req in ("provider_complaint_filed", "provider_response"):
        ans = get_answer(case, req)
        if ans and ans.get("status") == "provided":
            for f in extract_fields(ans["value"], 0, "user_statement"):
                if f.kind == "date" and f.normalized:
                    return date.fromisoformat(f.normalized)
    return None


def escalation_assessment(case: dict, today: date | None = None) -> dict:
    """Which complaint route applies, based on CBJ FAQ Q8 (cited)."""
    today = today or config.today()
    checklist = {i["id"]: i for i in (case.get("evidence") or {}).get("items", [])}
    basis = official("cbj_faq", "FAQ Q8")
    filed = checklist.get("provider_complaint_filed", {}).get("status") == "present"
    responded = bool(docs_of_type(case, "provider_response"))
    cdate = complaint_date(case)
    if filed and responded:
        route, en, ar = "cbj", ("A response from the provider exists. If you are not satisfied with it, CBJ guidance "
                                "allows escalating the complaint to the CBJ, attaching the provider's reference number "
                                "and response."), ("يوجد رد من مقدّم الخدمة. إن لم تكن مقتنعاً به، تسمح إرشادات البنك "
                                                   "المركزي بتصعيد الشكوى إليه مع إرفاق الرقم المرجعي ورد مقدّم الخدمة.")
    elif filed and cdate and (today - cdate).days > 30:
        route, en, ar = "cbj", ("More than 30 days have passed since the complaint to the provider without a response; "
                                "CBJ guidance allows escalating to the CBJ."), (
            "مرّ أكثر من 30 يوماً على الشكوى لدى مقدّم الخدمة دون رد؛ تسمح إرشادات البنك المركزي بالتصعيد إليه.")
    elif filed:
        route, en, ar = "provider_followup", ("A complaint was lodged with the provider. Wait for its response "
                                              "(up to 30 days per CBJ guidance) or follow up with the provider."), (
            "قُدّمت شكوى لدى مقدّم الخدمة. انتظر الرد (حتى 30 يوماً وفق إرشادات البنك المركزي) أو تابع مع مقدّم الخدمة.")
    else:
        route, en, ar = "provider", ("CBJ guidance says the complaint must first be lodged with the financial "
                                     "service provider. This draft is addressed to the provider's complaints unit."), (
            "تشير إرشادات البنك المركزي إلى تقديم الشكوى أولاً لدى مقدّم الخدمة المالية. هذه المسودة موجّهة "
            "لوحدة الشكاوى لدى مقدّم الخدمة.")
    return {"route": route, "en": en, "ar": ar, "basis": basis, "provenance": "ai_interpretation",
            "complaint_date": cdate.isoformat() if cdate else None}


def build_questions(case: dict) -> list[dict]:
    """Ask only about items the user can actually supply. Never guesses the answers."""
    lang = case.get("language", "en")
    qs = []
    for it in (case.get("evidence") or {}).get("items", []):
        if it["status"] in ("missing", "uncertain"):
            ans = get_answer(case, it["id"])
            if ans:  # already answered or declined
                continue
            qs.append({"id": it["id"], "status": it["status"],
                       "question": it["question_ar"] if lang == "ar" else it["question_en"],
                       "question_en": it["question_en"], "question_ar": it["question_ar"],
                       "label": it["label_ar"] if lang == "ar" else it["label_en"]})
    return qs


"""Complaint draft composition.

Offline engine: deterministic template filled ONLY with collected facts; anything missing
appears as an explicit [MISSING: ...] placeholder — never invented.
Claude engine: writes the draft from the same fact sheet; a grounding check then flags any
amount / date / reference in the text that does not exist in the facts.
"""
from __future__ import annotations

import json
import re

from haqak.agent import llm
from haqak.agent.requirements import REQUIREMENTS
from haqak.agent.understanding import ISSUE_TYPES

OUTCOME_TEXT = {
    "refund": ("a refund of the disputed amount", "استرداد المبلغ محل الاعتراض"),
    "cancel_fee": ("cancellation / reversal of the disputed fee", "إلغاء أو عكس الرسوم محل الاعتراض"),
    "correction": ("correction of the records", "تصحيح السجلات"),
    "explanation": ("a written explanation", "توضيح خطي"),
    "compensation": ("appropriate compensation", "تعويض مناسب"),
}


def _clean(v):
    """Evidence strings look like 'VALUE — source p.1'; keep the value only."""
    if not v:
        return v
    v = re.sub(r"^User answer:\s*", "", str(v))
    return re.sub(r"\s*\(from your description\)$", "", v.split(" — ")[0]).strip()


def fact_sheet(case: dict) -> dict:
    """The only material the draft may use."""
    u = case.get("understanding") or {}
    facts = [f for f in case.get("facts", []) if f.get("included", True)]
    ev = {i["id"]: i for i in (case.get("evidence") or {}).get("items", [])}

    def present(req):
        it = ev.get(req)
        return it["evidence"] if it and it["status"] == "present" else None

    return {
        "case_id": case["id"],
        "language": case.get("language", "en"),
        "issue_type": u.get("issue_type"),
        "user_description": case.get("narrative", ""),
        "institution": _clean((present("provider_identified") or [None])[0]),
        "account_reference": _clean((present("account_reference") or [None])[0]),
        "desired_outcomes": u.get("desired_outcomes") or [],
        "timeline": [{"date": t["date"], "event": t["description"], "source": t["source"]}
                     for t in case.get("timeline", [])][:14],
        "fees_found": [{"description": f["value"][:90], "amount": f["normalized"], "source": f["source"],
                        "page": f.get("page")} for f in facts if f["kind"] == "fee"][:10],
        "references": sorted({f["normalized"] or f["value"] for f in facts if f["kind"] == "reference"})[:10],
        "observations": [o["ar" if case.get("language") == "ar" else "en"] for o in case.get("observations", [])],
        "missing_items": [i["label_en"] for i in ev.values() if i["status"] == "missing"],
        "uncertain_items": [i["label_en"] for i in ev.values() if i["status"] == "uncertain"],
        "route": (case.get("route") or {}).get("route"),
        "user_answers": {k: v.get("value") for k, v in (case.get("answers") or {}).items()
                         if v.get("status") == "provided"},
        "documents": [d["filename"] for d in case.get("documents", [])],
    }


def _missing(label_en: str, label_ar: str, lang: str) -> str:
    return f"[ناقص: {label_ar}]" if lang == "ar" else f"[MISSING: {label_en}]"


def draft_offline(case: dict) -> dict:
    fs = fact_sheet(case)
    lang = fs["language"]
    ar = lang == "ar"
    issue = ISSUE_TYPES.get(fs["issue_type"] or "", {})
    issue_label = issue.get("ar" if ar else "en", "اعتراض مالي" if ar else "Financial service dispute")
    inst = fs["institution"] or _missing(REQUIREMENTS["provider_identified"]["en"],
                                         REQUIREMENTS["provider_identified"]["ar"], lang)
    ref = fs["account_reference"] or _missing(REQUIREMENTS["account_reference"]["en"],
                                              REQUIREMENTS["account_reference"]["ar"], lang)
    route = fs["route"]
    if route == "cbj":
        recipient = ("دائرة حماية المستهلك المالي — البنك المركزي الأردني" if ar
                     else "Financial Consumer Protection Department — Central Bank of Jordan")
    else:
        recipient = f"وحدة الشكاوى — {inst}" if ar else f"Complaints Unit — {inst}"
    outcomes = [OUTCOME_TEXT[o][1 if ar else 0] for o in fs["desired_outcomes"] if o in OUTCOME_TEXT]
    if fs["user_answers"].get("desired_outcome"):
        outcomes.append(fs["user_answers"]["desired_outcome"])
    outcome_txt = ("، ".join(outcomes) if ar else ", ".join(outcomes)) if outcomes else \
        _missing(REQUIREMENTS["desired_outcome"]["en"], REQUIREMENTS["desired_outcome"]["ar"], lang)

    lines = []
    if ar:
        subject = f"شكوى بخصوص: {issue_label} — المرجع {ref}"
        lines.append(f"إلى: {recipient}")
        lines.append("")
        lines.append("تحية طيبة وبعد،")
        lines.append(f"أتقدّم بهذه الشكوى بخصوص {issue_label} لدى {inst}، والمتعلقة بالمرجع {ref}.")
        lines.append("")
        lines.append("أولاً: وصف المشكلة (كما ذكرتها):")
        lines.append(fs["user_description"].strip())
        if fs["timeline"]:
            lines.append("")
            lines.append("ثانياً: التسلسل الزمني (من الوثائق المرفقة):")
            for t in fs["timeline"]:
                lines.append(f"• {t['date']}: {t['event']} ({t['source']})")
        if fs["observations"]:
            lines.append("")
            lines.append("ثالثاً: ملاحظات على الوثائق (للمراجعة):")
            for o in fs["observations"]:
                lines.append(f"• {o}")
        lines.append("")
        lines.append(f"رابعاً: المطلوب: {outcome_txt}.")
        if route == "cbj":
            lines.append("وقد قدّمتُ شكواي أولاً لدى مقدّم الخدمة، وأرفق رقمها المرجعي والرد (إن وُجد).")
        lines.append("")
        lines.append("المرفقات: " + ("، ".join(fs["documents"]) if fs["documents"] else "لا يوجد"))
        lines.append("")
        lines.append("مقدّم الشكوى: [الاسم ووسيلة التواصل — يُكمِلها المستخدم]")
    else:
        subject = f"Complaint regarding: {issue_label} — Reference {ref}"
        lines.append(f"To: {recipient}")
        lines.append("")
        lines.append("Dear Sir/Madam,")
        lines.append(f"I am submitting this complaint regarding a {issue_label.lower()} with {inst}, "
                     f"concerning reference {ref}.")
        lines.append("")
        lines.append("1. Description of the problem (as stated by me):")
        lines.append(fs["user_description"].strip())
        if fs["timeline"]:
            lines.append("")
            lines.append("2. Timeline (from the attached documents):")
            for t in fs["timeline"]:
                lines.append(f"• {t['date']}: {t['event']} ({t['source']})")
        if fs["observations"]:
            lines.append("")
            lines.append("3. Observations on the documents (for review):")
            for o in fs["observations"]:
                lines.append(f"• {o}")
        lines.append("")
        lines.append(f"4. Requested outcome: {outcome_txt}.")
        if route == "cbj":
            lines.append("I first lodged my complaint with the service provider; its reference number and "
                         "response (if any) are attached.")
        lines.append("")
        lines.append("Attachments: " + (", ".join(fs["documents"]) if fs["documents"] else "none"))
        lines.append("")
        lines.append("Complainant: [name and contact details — to be completed by the user]")
    return {"subject": subject, "recipient": recipient, "body": "\n".join(lines), "engine": "offline_template",
            "grounding_warnings": []}


DRAFT_SCHEMA = {
    "type": "object",
    "properties": {
        "subject": {"type": "string"},
        "recipient": {"type": "string"},
        "body": {"type": "string"},
    },
    "required": ["subject", "recipient", "body"],
    "additionalProperties": False,
}

DRAFT_SYSTEM = """You draft consumer complaint letters for INSAF, a complaint-preparation assistant in Jordan.
Rules (strict):
- Use ONLY the facts in the provided fact sheet. Never invent names, dates, amounts, reference numbers or events.
- If a needed item is missing, write an explicit placeholder: [MISSING: item] in English or [ناقص: البند] in Arabic.
- Do not state legal conclusions or claim a law was violated. Describe facts and observations neutrally,
  marking observations as requiring review.
- Write in the language given by "language" ("ar" = Modern Standard Arabic, "en" = English).
- Address the letter to the provider's complaints unit, unless route == "cbj", in which case address it to the
  Financial Consumer Protection Department at the Central Bank of Jordan.
- Keep it under 350 words, structured with short numbered sections, and end with a complainant placeholder."""


def draft_with_claude(case: dict) -> tuple[dict, dict]:
    fs = fact_sheet(case)
    data, meta = llm.json_call(DRAFT_SYSTEM, "Fact sheet (JSON):\n" + json.dumps(fs, ensure_ascii=False, indent=1),
                               DRAFT_SCHEMA, max_tokens=6000)
    data["engine"] = meta.get("provider") or "ai"
    data["grounding_warnings"] = grounding_check(data["body"] + " " + data["subject"], case)
    return data, meta


def grounding_check(text: str, case: dict) -> list[str]:
    """Flag numbers / references in the draft that do not appear anywhere in the case material."""
    haystack = json.dumps(fact_sheet(case), ensure_ascii=False) + " " + json.dumps(
        [f.get("value") for f in case.get("facts", [])] + [f.get("normalized") for f in case.get("facts", [])],
        ensure_ascii=False)
    warnings = []
    for token in set(re.findall(r"[A-Z]{2,5}-\d[\d-]{3,}|\d+(?:[.,]\d+)?", text)):
        bare = token.replace(",", "")
        if len(bare) < 2:
            continue
        if token not in haystack and bare not in haystack and bare.rstrip("0").rstrip(".") not in haystack:
            warnings.append(token)
    return sorted(warnings)

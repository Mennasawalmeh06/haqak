"""Consistency checks across the collected facts (duplicate charges, late fee after an on-time
payment, amounts not found in documents, low-confidence OCR values).

Every observation is labelled ``ai_interpretation`` in the UI and report: INSAF points at the
facts, the user decides. Nothing here is a legal conclusion.
"""
from __future__ import annotations

import re
from datetime import date

# ------------------------------------------------------------------ consistency checks
def row_description(snippet: str) -> str:
    parts = [p.strip() for p in (snippet or "").split(" | ")]
    desc = [p for p in parts if not re.search(r"^\d{1,2}/\d{1,2}/\d{4}$|^[A-Z]{2,5}-\d|^JOD|JOD\s*-?\d", p)]
    return desc[0] if desc else (parts[0] if parts else "")


def row_date(snippet: str) -> date | None:
    m = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b", snippet or "")
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def consistency_checks(case: dict) -> list[dict]:
    """Observations computed from the extracted facts. Labelled ai_interpretation: the user decides."""
    facts = [f for f in case.get("facts") or [] if f.get("included", True)]
    obs = []
    fees = [f for f in facts if f["kind"] == "fee" and f["provenance"] == "document_extracted"]
    groups: dict[tuple, list] = {}
    for f in fees:
        desc = row_description(f.get("snippet") or "").lower()
        groups.setdefault((desc, f["normalized"], f["doc_id"]), []).append(f)
    for (desc, amt, _), fs in groups.items():
        dates = sorted({d for d in (row_date(f["snippet"]) for f in fs) if d})
        if len(fs) >= 2 and len(dates) >= 2:
            ds = ", ".join(d.strftime("%d/%m/%Y") for d in dates)
            obs.append({"type": "possible_duplicate_charge", "severity": "high",
                        "en": f"The charge '{desc}' ({amt}) appears {len(fs)} times in {fs[0]['source']} "
                              f"(dates: {ds}).",
                        "ar": f"يظهر الخصم '{desc}' ({amt}) {len(fs)} مرات في {fs[0]['source']} (التواريخ: {ds}).",
                        "facts": [f["id"] for f in fs]})
            once = [f for f in facts if f["kind"] == "clause" and re.search(r"once|مرة واحدة", f["value"], re.I)
                    and amt.split()[0].rstrip("0").rstrip(".") in f["value"]]
            for c in once[:1]:
                obs.append({"type": "contract_vs_statement", "severity": "high",
                            "en": f"The terms document says: \"{c['value'][:140]}\" — compare with the repeated charge.",
                            "ar": f"تنص وثيقة الشروط على: \"{c['value'][:140]}\" — قارن ذلك مع الخصم المتكرر.",
                            "facts": [c["id"]] + [f["id"] for f in fs]})
    # late fee although payment made on/before the due date
    late = [f for f in fees if re.search(r"late|تأخير|متأخر", f["value"] + (f.get("snippet") or ""), re.I)
            and row_date(f.get("snippet") or "")]
    due = None
    for f in facts:
        if f["kind"] == "date" and re.search(r"due date|تاريخ الاستحقاق", f.get("snippet") or "", re.I):
            m = re.search(r"due date:?\s*(\d{1,2}/\d{1,2}/\d{4})", f["snippet"], re.I)
            if m:
                due = row_date(m.group(1))
                break
    payments = []
    for f in facts:
        if f["kind"] == "amount" and ("credit_or_refund" in f["flags"] or re.search(
                r"payment (received|date)|amount paid|دفعة|تم الدفع", f.get("snippet") or "", re.I)):
            d = row_date(f.get("snippet") or "")
            if d:
                payments.append((d, f))
    if late and due:
        on_time = [(d, f) for d, f in payments if d <= due]
        if on_time:
            d, pf = on_time[0]
            lf = late[0]
            obs.append({"type": "late_fee_after_on_time_payment", "severity": "high",
                        "en": f"A late-payment fee ({lf['normalized']}) was charged, but a payment of "
                              f"{pf['normalized'].lstrip('-')} is recorded on {d.strftime('%d/%m/%Y')}, before the due date "
                              f"{due.strftime('%d/%m/%Y')} ({pf['source']}).",
                        "ar": f"فُرضت رسوم تأخير ({lf['normalized']}) مع أن دفعة بقيمة {pf['normalized'].lstrip('-')} "
                              f"مسجّلة بتاريخ {d.strftime('%d/%m/%Y')} قبل تاريخ الاستحقاق {due.strftime('%d/%m/%Y')} "
                              f"({pf['source']}).",
                        "facts": [lf["id"], pf["id"]]})
    # user-stated amount not found in documents
    user_amts = {f["normalized"] for f in facts if f["kind"] == "amount" and f["provenance"] == "user_provided"}
    doc_amts = {f["normalized"] for f in facts if f["kind"] == "amount" and f["provenance"] == "document_extracted"}
    if doc_amts:
        for a in sorted(user_amts - doc_amts):
            obs.append({"type": "amount_not_in_documents", "severity": "medium",
                        "en": f"The amount {a} from your description was not found in the uploaded documents.",
                        "ar": f"المبلغ {a} الوارد في وصفك غير موجود في الوثائق المرفوعة.", "facts": []})
    # low-confidence OCR values
    low = [f for f in facts if f["confidence"] == "low"]
    if low:
        obs.append({"type": "low_confidence_values", "severity": "medium",
                    "en": f"{len(low)} value(s) were read with low OCR confidence and should be checked.",
                    "ar": f"{len(low)} قيمة/قيم قُرئت بثقة منخفضة عبر التعرّف الضوئي ويجب التحقق منها.",
                    "facts": [f["id"] for f in low]})
    return obs


_row_date = row_date  # backward-compatible names
_row_description = row_description

"""Financial Auditor: "How much are you owed?" — recalculated in code, not guessed by an AI.

For every consistency observation that implies an overcharge, the auditor recomputes what was
charged, what should have been charged, and the difference, with Decimal arithmetic, and keeps a
pointer to the exact document row (fact id, file, page, snippet) that proves each number.

Supported findings (from haqak.agent.checks):
  possible_duplicate_charge        charged n × fee, should be 1 × fee  -> owed (n-1) × fee
  late_fee_after_on_time_payment   charged the late fee, paid on time   -> owed the late fee
Every result is labelled ai_interpretation: the user reviews it before anything is produced.
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation


def _amount(fact: dict) -> tuple[Decimal | None, str]:
    raw = (fact.get("normalized") or fact.get("value") or "")
    m = re.search(r"-?\d+(?:[.,]\d+)?", raw.replace(",", ""))
    cur = "JOD" if re.search(r"JOD|دينار|JD", raw + (fact.get("snippet") or ""), re.I) else ""
    if not m:
        return None, cur
    try:
        return abs(Decimal(m.group(0))), cur or "JOD"
    except InvalidOperation:
        return None, cur


def _fmt(d: Decimal) -> str:
    return f"{d:.3f}"


def _proof(f: dict) -> dict:
    return {"fact_id": f["id"], "source": f["source"], "page": f.get("page"), "snippet": (f.get("snippet") or "")[:160],
            "doc_id": f.get("doc_id"), "provenance": f["provenance"]}


def audit_amounts(case: dict) -> dict:
    facts = {f["id"]: f for f in case.get("facts") or [] if f.get("included", True)}
    obs = case.get("observations") or []
    clause_obs = next((o for o in obs if o["type"] == "contract_vs_statement"), None)
    items: list[dict] = []
    for o in obs:
        fs = [facts[i] for i in o.get("facts", []) if i in facts]
        if o["type"] == "possible_duplicate_charge" and len(fs) >= 2:
            amt, cur = _amount(fs[0])
            if amt is None:
                continue
            n = len(fs)
            owed = amt * (n - 1)
            basis = None
            if clause_obs:
                cl = next((facts[i] for i in clause_obs["facts"] if i in facts and facts[i]["kind"] == "clause"), None)
                if cl:
                    basis = {**_proof(cl), "text": cl["value"][:200]}
            items.append({
                "type": "duplicate_charge",
                "title_en": "Charge billed more than once", "title_ar": "رسوم مخصومة أكثر من مرة",
                "charged": _fmt(amt * n), "correct": _fmt(amt), "owed": _fmt(owed), "currency": cur,
                "calculation_en": f"charged {n} × {_fmt(amt)} = {_fmt(amt * n)}; due once = {_fmt(amt)}; "
                                  f"difference = {_fmt(owed)} {cur}",
                "calculation_ar": f"خُصم {n} × {_fmt(amt)} = {_fmt(amt * n)}؛ المستحق مرة واحدة = {_fmt(amt)}؛ "
                                  f"الفرق = {_fmt(owed)} {cur}",
                "proof": [_proof(f) for f in fs], "basis": basis, "observation": o["type"]})
        elif o["type"] == "late_fee_after_on_time_payment" and fs:
            lf = next((f for f in fs if f["kind"] == "fee"), fs[0])
            pay = next((f for f in fs if f is not lf), None)
            amt, cur = _amount(lf)
            if amt is None:
                continue
            items.append({
                "type": "late_fee_after_on_time_payment",
                "title_en": "Late fee although the payment was on time", "title_ar": "رسوم تأخير رغم الدفع في الموعد",
                "charged": _fmt(amt), "correct": _fmt(Decimal(0)), "owed": _fmt(amt), "currency": cur,
                "calculation_en": f"late fee charged = {_fmt(amt)}; payment recorded before the due date, so due = 0.000; "
                                  f"difference = {_fmt(amt)} {cur}",
                "calculation_ar": f"رسوم التأخير المخصومة = {_fmt(amt)}؛ الدفعة مسجلة قبل تاريخ الاستحقاق فالمستحق = 0.000؛ "
                                  f"الفرق = {_fmt(amt)} {cur}",
                "proof": [_proof(f) for f in ([lf] + ([pay] if pay else []))], "basis": None,
                "observation": o["type"]})
    for i, it in enumerate(items, 1):
        it["id"] = f"A{i}"
    total = sum((Decimal(it["owed"]) for it in items), Decimal(0))
    cur = items[0]["currency"] if items else "JOD"
    return {"items": items, "total_owed": _fmt(total), "currency": cur, "engine": "python_decimal_recalculation",
            "provenance": "ai_interpretation"}

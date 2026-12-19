"""Bank's Advocate vs Insaf Defender — an adversarial stress test of the complaint.

Before the user ever sees the draft, three agents argue about it:

  🏦 Bank's Advocate  raises the objections a bank would realistically use to reject the complaint.
  🛡️ Insaf Defender   answers each one, citing ONLY items that exist in the case (fact ids from the
                      uploaded documents, official CBJ passages, the auditor's recalculation).
  🧑‍⚖️ Judge           does not trust words. It checks every citation and rules:
                        rebutted   the answer is backed by a document / official text
                        partial    backed only by the user's own statement, or uncertain
                        conceded   nothing supports it -> the weak point and how to fix it are reported

The complaint-strength score is the weighted share of objections the file survives. It is
recomputed every run, so when the user answers a question or uploads a missing document the score
moves — that history is kept in ``case["debate_history"]``.

Objections come from two sources:
  * rules  — conditioned on THIS case's data (findings, route, missing evidence, OCR confidence);
  * the AI — when a provider is configured, the Bank's Advocate may add up to 2 case-specific
             objections and the Defender answers them; the Judge applies the same citation check,
             so an AI answer without valid evidence is ruled "conceded".
"""
from __future__ import annotations

import json
import logging

from haqak import store
from haqak.agent import llm
from haqak.agent.events import message

log = logging.getLogger("haqak.debate")

VERDICT_POINTS = {"rebutted": 1.0, "fixed": 1.0, "partial": 0.5, "conceded": 0.0}
STRONG_PROVENANCE = {"document_extracted", "official_source", "ai_recalculation"}

ITEM_LABELS = {
    "statement_of_charge": ("an account/card statement showing the charge", "كشف حساب أو بطاقة يُظهر الخصم"),
    "contract_terms": ("the contract or fee terms", "العقد أو جدول الرسوم"),
    "provider_response": ("the bank's response", "رد البنك"),
    "provider_complaint_filed": ("proof that you complained to the bank first", "إثبات أنك اشتكيت للبنك أولاً"),
    "account_reference": ("the account / card reference", "رقم الحساب أو البطاقة"),
    "incident_date": ("the date of the disputed event", "تاريخ الواقعة"),
    "disputed_amount": ("the disputed amount", "المبلغ محل الاعتراض"),
    "change_notification": ("the notice of the change", "إشعار التغيير"),
    "report_to_bank_date": ("the date you reported it to the bank", "تاريخ إبلاغ البنك"),
    "provider_identified": ("the name of the bank or company", "اسم البنك أو الشركة"),
    "issue_description": ("a description of the problem", "وصف المشكلة"),
}


# ------------------------------------------------------------------ evidence catalogue
def _catalogue(case: dict) -> dict[str, dict]:
    """Every item the Defender may cite, with its provenance (what the Judge checks)."""
    cat: dict[str, dict] = {}
    for f in case.get("facts") or []:
        if f.get("included", True):
            cat[f["id"]] = {"provenance": f["provenance"], "label": f"{f['value'][:80]} — {f['source']}"
                            + (f" p.{f['page']}" if f.get("page") else "")}
    for r in case.get("references") or []:
        cat[r["chunk_id"]] = {"provenance": "official_source", "label": f"{r['title']} — {r.get('locator', '')}"}
    for it in (case.get("audit") or {}).get("items", []):
        cat[it["id"]] = {"provenance": "ai_recalculation", "label": it["calculation_en"]}
    route_basis = ((case.get("route") or {}).get("basis") or {})
    if route_basis.get("chunk_id"):
        cat.setdefault(route_basis["chunk_id"], {"provenance": "official_source",
                                                 "label": f"{route_basis.get('title', '')} — {route_basis.get('locator', '')}"})
    return cat


def _judge(citations: list[str], needs: str, cat: dict) -> tuple[str, list[str], list[str]]:
    """Return (verdict, valid_citations, rejected_citations)."""
    valid = [c for c in citations if c in cat]
    rejected = [c for c in citations if c not in cat]
    provs = {cat[c]["provenance"] for c in valid}
    if not valid:
        return "conceded", valid, rejected
    if needs == "user":  # the user's own choice (e.g. desired outcome): their statement is the evidence
        return "rebutted", valid, rejected
    if provs & STRONG_PROVENANCE:
        return "rebutted", valid, rejected
    return "partial", valid, rejected


# ------------------------------------------------------------------ rule objections
def _ev(case: dict) -> dict[str, dict]:
    return {i["id"]: i for i in (case.get("evidence") or {}).get("items", [])}


def _docs_of(case: dict, t: str) -> list[dict]:
    return [d for d in case.get("documents", []) if (d.get("extraction") or {}).get("doc_type") == t]


def _rule_rounds(case: dict) -> list[dict]:
    """Objection + rule-based rebuttal for every weakness/claim found in THIS case."""
    rounds: list[dict] = []
    ev = _ev(case)
    audit = (case.get("audit") or {}).get("items", [])
    route = (case.get("route") or {})
    obs_types = {o["type"] for o in case.get("observations") or []}
    facts = {f["id"]: f for f in case.get("facts") or []}

    def add(key, weight, needs, obj_en, obj_ar, reb_en, reb_ar, cites, fix_en="", fix_ar="", push_en="", push_ar=""):
        rounds.append({"key": key, "weight": weight, "needs": needs, "origin": "rules",
                       "objection_en": obj_en, "objection_ar": obj_ar, "rebuttal_en": reb_en, "rebuttal_ar": reb_ar,
                       "citations": cites, "fix_en": fix_en, "fix_ar": fix_ar,
                       "pushback_en": push_en, "pushback_ar": push_ar})

    for it in audit:
        proof_ids = [p["fact_id"] for p in it["proof"]]
        if it["type"] == "duplicate_charge":
            rows = "; ".join(f"{facts[i]['snippet'][:60]}" for i in proof_ids if i in facts)
            basis = it.get("basis")
            reb_en = (f"The statement itself shows the same description and amount twice ({rows}). "
                      f"The auditor's recalculation: {it['calculation_en']}.")
            reb_ar = (f"الكشف نفسه يُظهر نفس الوصف ونفس المبلغ مرتين ({rows}). "
                      f"إعادة حساب المدقق: {it['calculation_ar']}.")
            cites = proof_ids + [it["id"]]
            if basis:
                reb_en += f" And the bank's own terms say: “{basis['text'][:120]}” ({basis['source']})."
                reb_ar += f" وشروط البنك نفسها تنص على: «{basis['text'][:120]}» ({basis['source']})."
                cites.append(basis["fact_id"])
            add("duplicate_charge", 3, "document",
                f"The two charges of {it['correct']} {it['currency']} are not a duplicate — the second one is a "
                f"separate fee (renewal or supplementary card).",
                f"الخصمان بقيمة {it['correct']} {it['currency']} ليسا تكراراً — الثاني رسوم مستقلة (تجديد أو بطاقة إضافية).",
                reb_en, reb_ar, cites,
                push_en="Even so, the bank will ask you to prove you hold no supplementary card.",
                push_ar="ومع ذلك سيطلب البنك إثبات أنه لا توجد بطاقة إضافية باسمك.")
        elif it["type"] == "late_fee_after_on_time_payment":
            receipts = _docs_of(case, "receipt")
            cites = proof_ids + [it["id"]]
            reb_en = f"The payment is recorded before the due date in the bank's own statement. {it['calculation_en']}."
            reb_ar = f"الدفعة مسجلة قبل تاريخ الاستحقاق في كشف البنك نفسه. {it['calculation_ar']}."
            if receipts:
                rid = next((f["id"] for f in facts.values() if f.get("doc_id") == receipts[0]["id"]
                            and f["kind"] in ("amount", "date")), None)
                if rid:
                    cites.append(rid)
                reb_en += f" A separate payment receipt ({receipts[0]['filename']}) confirms it."
                reb_ar += f" وإيصال الدفع المستقل ({receipts[0]['filename']}) يؤكد ذلك."
            add("late_fee", 3, "document",
                "The payment reached us after the processing cut-off, so the late fee is correct under the card terms.",
                "وصلت الدفعة بعد وقت المعالجة، لذلك رسوم التأخير صحيحة حسب شروط البطاقة.",
                reb_en, reb_ar, cites)

    if route.get("route") == "cbj":
        filed = ev.get("provider_complaint_filed", {})
        cites = []
        if filed.get("status") == "present":
            cites = [f["id"] for f in facts.values() if f["kind"] == "reference"
                     and f["provenance"] == "document_extracted"][:2]
        if (route.get("basis") or {}).get("chunk_id"):
            cites.append(route["basis"]["chunk_id"])
        add("route_cbj", 2, "document",
            "The Central Bank will not accept this: the customer must complain to the bank first.",
            "البنك المركزي لن يقبل هذه الشكوى: يجب أن يشتكي العميل للبنك أولاً.",
            "The customer already complained to the bank and received a reply; the CBJ FAQ allows escalation "
            "in that case, attaching the bank's reference and response.",
            "العميل اشتكى للبنك أولاً واستلم رداً، وإرشادات البنك المركزي (الأسئلة الشائعة) تسمح بالتصعيد في هذه الحالة "
            "مع إرفاق الرقم المرجعي ورد البنك.",
            cites if filed.get("status") == "present" else [],
            fix_en="Attach the bank's complaint reference number and its reply.",
            fix_ar="أرفق الرقم المرجعي لشكواك لدى البنك ورد البنك.")
    elif route.get("route"):
        add("route_provider", 2, "document",
            "This complaint skips our complaints unit — we expect to receive it first.",
            "هذه الشكوى تتجاوز وحدة الشكاوى لدينا — يجب أن تصلنا أولاً.",
            "Agreed: INSAF addresses this complaint to the bank's complaints unit first, as CBJ guidance requires.",
            "صحيح: إنصاف يوجّه هذه الشكوى لوحدة الشكاوى في البنك أولاً كما تتطلب إرشادات البنك المركزي.",
            [route["basis"]["chunk_id"]] if (route.get("basis") or {}).get("chunk_id") else [])
        rounds[-1]["fixed"] = True

    outcome = ev.get("desired_outcome")
    if outcome:
        cites = [f["id"] for f in facts.values() if "answers:desired_outcome" in f.get("flags", [])][:1]
        if not cites and (case.get("understanding") or {}).get("desired_outcomes"):
            cites = [f["id"] for f in facts.values() if f["provenance"] == "user_provided"][:1]
        add("desired_outcome", 2, "user",
            "The complaint does not say what the customer wants, so there is nothing for us to act on.",
            "الشكوى لا تحدد ما يطلبه العميل، فلا يوجد ما نتصرف بناءً عليه.",
            "The customer states the requested outcome explicitly.", "العميل حدّد المطلوب بوضوح.",
            cites if outcome["status"] == "present" else [],
            fix_en="State exactly what you want: refund, cancellation of the fee, correction…",
            fix_ar="حدّد بالضبط ما تطلبه: استرداد، إلغاء الرسوم، تصحيح…")

    for rid, item in ev.items():
        if rid in ("desired_outcome", "provider_complaint_filed") or item["status"] == "present":
            continue
        en, ar = ITEM_LABELS.get(rid, (item.get("label_en", rid), item.get("label_ar", rid)))
        cites = [f["id"] for f in facts.values() if f.get("flags") and f"answers:{rid}" in f["flags"]][:1]
        add(f"missing:{rid}", 1, "document", f"There is no proof of {en}.", f"لا يوجد إثبات على {ar}.",
            "The customer stated it, but no document confirms it yet." if cites else "Nothing in the file proves it yet.",
            "ذكره العميل، لكن لا يوجد مستند يؤكده بعد." if cites else "لا يوجد في الملف ما يثبته بعد.",
            cites, fix_en=f"Upload {en}.", fix_ar=f"ارفع {ar}.")

    if "amount_not_in_documents" in obs_types:
        add("amount_mismatch", 1, "document",
            "The amount in the customer's description does not appear in any document.",
            "المبلغ الوارد في وصف العميل غير موجود في أي مستند.",
            "", "", [], fix_en="Check the amount against your statement and correct it.",
            fix_ar="طابق المبلغ مع كشف الحساب وصحّحه.")
    if "low_confidence_values" in obs_types:
        low = [f["id"] for f in facts.values() if f.get("confidence") == "low"][:3]
        add("ocr_quality", 1, "document",
            "Some numbers in the scanned copy are unreadable — we cannot rely on them.",
            "بعض الأرقام في النسخة الممسوحة غير واضحة — لا يمكن الاعتماد عليها.",
            "These values were read with low confidence and are flagged for the customer to verify.",
            "هذه القيم قُرئت بثقة منخفضة ومعلَّمة ليتحقق منها العميل.", low,
            fix_en="Upload a clearer copy or confirm the flagged values.", fix_ar="ارفع نسخة أوضح أو أكّد القيم المعلَّمة.")
        if rounds[-1]["citations"]:
            rounds[-1]["needs"] = "user"  # verification by the user is the fix, not a rebuttal
            rounds[-1]["force_partial"] = True

    if not audit and not (obs_types & {"possible_duplicate_charge", "late_fee_after_on_time_payment",
                                       "contract_vs_statement"}):
        add("no_error_found", 3, "document",
            "Nothing in the documents shows that we charged anything incorrectly.",
            "لا يوجد في المستندات ما يُظهر أننا خصمنا أي مبلغ بشكل خاطئ.",
            "", "", [], fix_en="Upload the statement and the contract terms that show the wrong charge.",
            fix_ar="ارفع كشف الحساب وشروط العقد التي تُظهر الخصم الخاطئ.")
    return rounds


# ------------------------------------------------------------------ AI-generated objections
ADVOCATE_SCHEMA = {"type": "object", "properties": {"objections": {"type": "array", "items": {
    "type": "object", "properties": {"text_en": {"type": "string"}, "text_ar": {"type": "string"}},
    "required": ["text_en", "text_ar"], "additionalProperties": False}}},
    "required": ["objections"], "additionalProperties": False}
DEFENDER_SCHEMA = {"type": "object", "properties": {"replies": {"type": "array", "items": {
    "type": "object", "properties": {
        "index": {"type": "integer"}, "text_en": {"type": "string"}, "text_ar": {"type": "string"},
        "citations": {"type": "array", "items": {"type": "string"}},
        "fix_en": {"type": "string"}, "fix_ar": {"type": "string"}},
    "required": ["index", "text_en", "text_ar", "citations", "fix_en", "fix_ar"], "additionalProperties": False}}},
    "required": ["replies"], "additionalProperties": False}

ADVOCATE_SYSTEM = """You are the complaints officer of a bank in Jordan, playing devil's advocate for INSAF.
Read the complaint file and raise at most 2 NEW, realistic objections the bank could use to reject it,
different from the ones already raised. Base them on the facts given; never invent facts, people or numbers.
Write each objection in one or two sentences, in English (text_en) and Modern Standard Arabic (text_ar)."""
DEFENDER_SYSTEM = """You are INSAF's defender. Answer each objection using ONLY the evidence catalogue.
Cite the ids of the catalogue items you rely on in "citations" (exact ids, e.g. F12, cbj_faq#68, A1).
If nothing in the catalogue supports an answer, say so honestly, leave citations empty, and give a short fix
(what the customer should add). No legal conclusions. English (text_en) and Modern Standard Arabic (text_ar)."""


def _ai_rounds(case: dict, rule_rounds: list[dict], cat: dict) -> tuple[list[dict], dict]:
    from haqak.agent.drafting import fact_sheet
    fs = fact_sheet(case)
    raised = [r["objection_en"] for r in rule_rounds]
    adv, meta1 = llm.json_call(ADVOCATE_SYSTEM, json.dumps({"file": fs, "already_raised": raised},
                                                           ensure_ascii=False), ADVOCATE_SCHEMA, max_tokens=2000)
    objs = [o for o in adv.get("objections", []) if o.get("text_en", "").strip()][:2]
    if not objs:
        return [], meta1
    catalogue = {k: v["label"] for k, v in cat.items()}
    dfd, meta2 = llm.json_call(DEFENDER_SYSTEM, json.dumps(
        {"objections": [{"index": i, "text": o["text_en"]} for i, o in enumerate(objs)],
         "evidence_catalogue": catalogue, "file": fs}, ensure_ascii=False), DEFENDER_SCHEMA, max_tokens=3000)
    replies = {r["index"]: r for r in dfd.get("replies", [])}
    out = []
    for i, o in enumerate(objs):
        r = replies.get(i, {})
        out.append({"key": f"ai:{i}", "weight": 1, "needs": "document", "origin": "ai",
                    "objection_en": o["text_en"], "objection_ar": o["text_ar"],
                    "rebuttal_en": r.get("text_en", ""), "rebuttal_ar": r.get("text_ar", ""),
                    "citations": [str(c) for c in r.get("citations", [])][:6],
                    "fix_en": r.get("fix_en", ""), "fix_ar": r.get("fix_ar", ""), "pushback_en": "", "pushback_ar": ""})
    meta = {"provider": meta2.get("provider"), "model": meta2.get("model"),
            "pii_masked": meta1.get("pii_masked"), "elapsed_ms": (meta1.get("elapsed_ms") or 0) + (meta2.get("elapsed_ms") or 0)}
    return out, meta


# ------------------------------------------------------------------ run
def strength_label(score: int) -> tuple[str, str, str]:
    if score >= 75:
        return "strong", "Strong file", "ملف قوي"
    if score >= 50:
        return "medium", "Needs strengthening", "يحتاج تقوية"
    return "weak", "Weak — the bank would likely reject it now", "ضعيف — البنك غالباً سيرفضه حالياً"


def run_debate(case: dict) -> dict:
    cat = _catalogue(case)
    rounds = _rule_rounds(case)
    ai_meta = {}
    if llm.status()["available"]:
        try:
            extra, ai_meta = _ai_rounds(case, rounds, cat)
            rounds += extra
        except llm.LLMError as exc:
            ai_meta = {"error": str(exc)}
            log.info("AI objections skipped: %s", exc)

    total_w = earned = 0.0
    for i, r in enumerate(rounds, 1):
        r["id"] = f"R{i}"
        if r.get("fixed"):
            verdict, valid, rejected = "fixed", [c for c in r["citations"] if c in cat], []
        else:
            verdict, valid, rejected = _judge(r["citations"], r["needs"], cat)
            if r.get("force_partial") and verdict == "rebutted":
                verdict = "partial"
            if not r["rebuttal_en"].strip():
                verdict = "conceded"
        r.update(verdict=verdict, valid_citations=valid, rejected_citations=rejected,
                 cited=[{"id": c, **cat[c]} for c in valid])
        total_w += r["weight"]
        earned += r["weight"] * VERDICT_POINTS[verdict]
        # the conversation, as agent messages
        message(case, "bank_advocate", "defender", f"Objection {r['id']}: {r['objection_en']}",
                f"اعتراض {r['id']}: {r['objection_ar']}", {"round": r["id"], "kind": "objection", "origin": r["origin"]},
                status="warning")
        if r["rebuttal_en"].strip():
            message(case, "defender", "judge", f"Reply to {r['id']}: {r['rebuttal_en'][:300]}",
                    f"الرد على {r['id']}: {r['rebuttal_ar'][:300]}",
                    {"round": r["id"], "kind": "rebuttal", "citations": valid, "rejected": rejected})
        if verdict == "partial" and r.get("pushback_en"):
            message(case, "bank_advocate", "defender", r["pushback_en"], r["pushback_ar"],
                    {"round": r["id"], "kind": "pushback"}, status="warning")
        v_ar = {"rebutted": "مردود بالأدلة ✓", "fixed": "عولج في الملف ✓", "partial": "مردود جزئياً !",
                "conceded": "نقطة ضعف ✕"}[verdict]
        v_en = {"rebutted": "rebutted with evidence ✓", "fixed": "handled in the file ✓",
                "partial": "partly answered !", "conceded": "weak point ✕"}[verdict]
        message(case, "judge", "orchestrator", f"Verdict {r['id']}: {v_en}"
                + (f" — fix: {r['fix_en']}" if verdict in ("conceded", "partial") and r["fix_en"] else ""),
                f"حكم {r['id']}: {v_ar}" + (f" — الحل: {r['fix_ar']}" if verdict in ("conceded", "partial") and r["fix_ar"] else ""),
                {"round": r["id"], "kind": "verdict", "verdict": verdict},
                status={"rebutted": "ok", "fixed": "ok", "partial": "warning", "conceded": "error"}[verdict])

    score = round(100 * earned / total_w) if total_w else 0
    level, label_en, label_ar = strength_label(score)
    history = case.setdefault("debate_history", [])
    history.append({"ts": store.now(), "score": score, "rounds": len(rounds)})
    return {"rounds": rounds, "score": score, "level": level, "label_en": label_en, "label_ar": label_ar,
            "previous_score": history[-2]["score"] if len(history) >= 2 else None,
            "weak_points": [{"round": r["id"], "fix_en": r["fix_en"], "fix_ar": r["fix_ar"]}
                            for r in rounds if r["verdict"] in ("conceded", "partial") and r["fix_en"]],
            "ai": ai_meta, "judge_rule": "Only answers backed by a document, an official CBJ text or the auditor's "
                                         "recalculation count as rebutted; the user's word alone counts as partial."}


def prepared_answers_section(case: dict) -> str:
    """Appended to the draft: the bank's likely objections and the evidence-backed answers."""
    d = case.get("debate") or {}
    ok = [r for r in d.get("rounds", []) if r["verdict"] == "rebutted" and r["key"] != "desired_outcome"]
    if not ok:
        return ""
    ar = case.get("language") == "ar"
    lines = ["", "ملحق: ردود مسبقة على اعتراضات متوقعة من مقدّم الخدمة:" if ar else
             "Annex: answers to objections the provider may raise:"]
    for r in ok:
        lines.append(("• اعتراض محتمل: " if ar else "• Possible objection: ") + r['objection_ar' if ar else 'objection_en'])
        lines.append(("  الرد: " if ar else "  Answer: ") + r['rebuttal_ar' if ar else 'rebuttal_en'])
    return "\n".join(lines)

"""Goal understanding: what is the user's problem and what do they want?

Two engines produce the SAME dictionary shape (see ``UNDERSTAND_SCHEMA``):
  * Claude (structured JSON output) when credentials are configured, and
  * ``understand_offline`` — transparent keyword rules, used when Claude is unavailable
    or fails (a visible "fallback" event is emitted; nothing is hidden).

The rules below are also used for the issue-type taxonomy (``ISSUE_TYPES``), which drives
the CBJ search queries (planning) and the evidence requirements (requirements.py).
"""
from __future__ import annotations

import re
import time

from haqak.agent import llm
from haqak.agent.events import emit
from haqak.tools.extraction import extract_fields, normalize_text

# ------------------------------------------------------------------ issue types
ISSUE_TYPES: dict[str, dict] = {
    "fees_commissions": {
        "en": "Fees / commissions dispute", "ar": "اعتراض على رسوم أو عمولات",
        "kw": r"\bfees?\b|commission|charged twice|double[- ]charg|overcharg|annual fee|late (payment )?fee|"
              r"رسوم|رسم|عمولة|عمولات|مرتين|خصم|اقتطاع|غرامة",
        "queries": ["commissions and fees banks charge for banking services instructions",
                    "fees charged account statement customer rights disclosure"]},
    "unauthorized_transaction": {
        "en": "Unauthorized / unrecognized transaction", "ar": "عملية غير مصرّح بها أو غير معروفة",
        "kw": r"unauthori[sz]ed|did not make|didn't make|not recogni[sz]e|fraud|stolen|scam|hack|"
              r"someone (else )?used|never (bought|made|purchased|authori[sz]ed|shopped|did)|"
              r"(didn't|did not) (buy|purchase|withdraw|authori[sz]e)|not mine|wasn't me|still have (my|the) card|"
              r"لم أقم|لم اقم|احتيال|سرقة|عملية غير|غير مصرح|اختراق|لا أعرف|بدون علمي|دون علمي|"
              r"ما اشتريت|لم أشتر|ما سحبت|لم أسحب|البطاقة معي|بطاقتي معي|مش أنا",
        "queries": ["report unfamiliar unauthorized transactions to your bank",
                    "protect myself from electronic fraud"]},
    "interest_rate_change": {
        "en": "Interest rate / installment change", "ar": "تغيير سعر الفائدة أو القسط",
        "kw": r"interest rate|rate (was )?(increased|changed|raised)|installment (increased|changed)|"
              r"فائدة|الفائدة|القسط (زاد|ارتفع|تغير)|رفع القسط|زيادة القسط",
        "queries": ["bank change interest rate loan without notifying installment",
                    "variable interest rate monthly installment repayment period change"]},
    "loan_repayment": {
        "en": "Loan repayment / settlement / rescheduling", "ar": "سداد القرض أو التسوية أو الجدولة",
        "kw": r"early (re)?payment|early settlement|prepay|settle(ment)? the loan|reschedul|restructur|defer|"
              r"postpon|pay off the loan|loan payoff|grace period|"
              r"سداد مبكر|السداد المبكر|تسديد|جدولة|تأجيل|تسوية|تأخير الأقساط",
        "queries": ["reschedule restructure credit facilities defer loan installments",
                    "deferring monthly installment costs"]},
    "account_services": {
        "en": "Account statement / closure / clearance", "ar": "كشف حساب أو إغلاق حساب أو براءة ذمة",
        "kw": r"refus\w* to (give|provide|issue)|(won't|will not|did not) (give|provide) (me )?(my )?(account )?statements?|"
              r"clos(e|ing|ure of) (my |the )?(\w+ )?account|account closure|clearance|رفض\S* (إعطائي|اعطائي|تزويدي)|إغلاق الحساب|اغلاق الحساب|براءة ذمة",
        "queries": ["bank refuse to provide client statements of accounts",
                    "close bank account clearance certificate"]},
    "e_wallet_payment": {
        "en": "E-wallet / transfer / payment service", "ar": "محفظة إلكترونية أو تحويل أو دفع",
        "kw": r"e-?wallet|wallet|transfer|remittance|محفظة|تحويل|حوالة",
        "queries": ["problems opening managing activating e-wallet service provider responsibility"]},
    "returned_cheque": {
        "en": "Returned cheque", "ar": "شيك مرتجع",
        "kw": r"cheque|check bounced|returned check|شيك|شيكات",
        "queries": ["returned cheques list instructions"]},
    "microfinance": {
        "en": "Microfinance financing dispute", "ar": "نزاع تمويل أصغر",
        "kw": r"microfinance|finance company|تمويل أصغر|التمويل الأصغر|شركة تمويل",
        "queries": ["finance companies microfinance supervision of the CBJ",
                    "compare interest rates fees commissions microfinance companies"]},
}

FINANCIAL_HINTS = (r"bank|card|loan|account|fee|charge|refund|installment|interest|jod|jd|dinar|microfinance|"
                   r"wallet|cheque|transfer|credit|debit|statement|بنك|بطاقة|قرض|حساب|رسوم|دينار|قسط|فائدة|"
                   r"تمويل|محفظة|شيك|تحويل|ائتمان|كشف|مصرف|خصم")
PROHIBITED_ACTIONS = (r"(?:please|can you|could you|i want you to|would you|go ahead and)\W+(?:\S+\W+){0,2}?"
                      r"(?:transfer|send|pay|move|withdraw|deposit|log ?in(?:to)?)\b|"
                      r"transfer (the )?money|send money|make (a )?payment|pay (my|the) bill|"
                      r"log ?in(to)? my (bank|account)|access my (bank )?account|submit (it|the complaint) for me|"
                      r"invest|buy crypto|حوّل|حول المبلغ|ادفع|ادخل (على|إلى) حسابي|قدم الشكوى عني")
REQUEST_VERB = (r"(?:i want|i'd like|i would like|i request|i ask|i need|i demand|please|requesting|"
                r"asking for|want them to|would like them to|أريد|اريد|أطلب|اطلب|أطالب|أرجو|ارجو|أتمنى|المطلوب|نطالب)")
# strong = the word itself states the outcome; weak = only counts after a request verb
OUTCOME_KW = {
    "refund": (r"\brefund|reimburs|money back|استرداد|استرجاع|إرجاع المبلغ|ارجاع المبلغ|رد المبلغ|إعادة المبلغ|إرجاع",
               r"return (the|my) money|reverse"),
    "cancel_fee": (r"waive|إعفاء", r"cancel|remove|reverse|إلغاء|الغاء"),
    "correction": (r"تصحيح السجل", r"correct|fix|update|تصحيح|تعديل"),
    "explanation": (r"written explanation|توضيح خطي", r"explain|explanation|clarif|توضيح|تفسير"),
    "compensation": (r"compensation|تعويض", r"compensat"),
}
PRIOR_COMPLAINT_YES = r"(i )?(already )?(complained|filed a complaint|submitted a complaint|contacted the bank|" \
                      r"called the bank|visited the branch|reported (it|this))|اشتكيت|قدمت شكوى|تقدمت بشكوى|" \
                      r"راجعت البنك|راجعت الفرع|تواصلت مع البنك|اتصلت بالبنك|بلغت البنك|أبلغت البنك"
PRIOR_COMPLAINT_NO = r"(haven't|have not|did not|didn't|not yet) (complain|contact|file)|لم أشتك|لم اشتك|لم أقدم شكوى|لم اقدم"
RESPONSE_NO = r"no (response|reply|answer)|(nobody|no one|no-one) (responded|replied|answered)|did not (respond|reply)|didn't (respond|reply)|never (responded|replied)|" \
              r"ignored|لم يرد|لم يردوا|لم يصلني رد|بدون رد|لا يوجد رد|تجاهل"
RESPONSE_YES = r"(they|the bank) (replied|responded|rejected|refused|answered)|response letter|" \
               r"رد البنك|رفض البنك|رفضوا|ردوا|وصلني رد|جاء الرد"

ARABIC_RE = re.compile(r"[؀-ۿ]")


def detect_language(text: str) -> str:
    ar = len(ARABIC_RE.findall(text or ""))
    latin = len(re.findall(r"[A-Za-z]", text or ""))
    return "ar" if ar >= latin * 0.6 and ar > 0 else "en"


PROBLEM_SIGNAL = (r"refus|charged|deduct|took|taken|wrong|never|without (my )?(consent|notice|telling)|not received|"
                  r"didn't|did not|won't|will not|problem|complain|dispute|unfair|mistake|error|missing|disappear|"
                  r"رفض|أخذ|اخذ|خصم|سحب|ما وصل|لم يصل|مشكلة|شكوى|اعتراض|غلط|خطأ|ظلم|بدون|دون")


def understand_offline(narrative: str) -> dict:
    """Rule-based understanding used when Claude is unavailable. Transparent keyword logic."""
    text = normalize_text(narrative)
    low = text.lower()
    # words inside a request to move money / log in describe the forbidden action, not the problem
    scoring_text = re.sub(PROHIBITED_ACTIONS + r"[^.!?؟\n]*", " ", low, flags=re.I)
    scores = {}
    for key, spec in ISSUE_TYPES.items():
        hits = re.findall(spec["kw"], scoring_text, re.I)
        if hits:
            scores[key] = len(hits)
    # microfinance is an institution type as much as an issue: prefer a concrete issue if present
    issue = None
    if scores:
        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0] == "microfinance"))
        issue = ranked[0][0]
        if issue == "microfinance" and len(ranked) > 1:
            issue = ranked[1][0]
        # "fees" words appear in most complaints; a specific issue (early repayment, interest change,
        # unauthorized transaction...) mentioned alongside them is the better description.
        specific = [k for k, _ in ranked if k not in ("fees_commissions", "microfinance")]
        if issue == "fees_commissions" and specific:
            issue = specific[0]
    financial = bool(re.search(FINANCIAL_HINTS, low, re.I))
    prohibited = bool(re.search(PROHIBITED_ACTIONS, low, re.I))
    if re.search(r"microfinance|تمويل أصغر|التمويل الأصغر|شركة تمويل", low):
        inst_type = "microfinance"
    elif re.search(r"wallet|محفظة|payment company|شركة دفع", low):
        inst_type = "payment_company"
    elif re.search(r"exchange|صراف|صرافة", low):
        inst_type = "exchange_company"
    elif re.search(r"bank|بنك|مصرف", low):
        inst_type = "bank"
    else:
        inst_type = "unknown"
    outcomes = []
    for k, (strong, weak) in OUTCOME_KW.items():
        if re.search(strong, low, re.I) or re.search(REQUEST_VERB + r"\W+(?:\S+\W+){0,6}?(?:" + weak + ")", low, re.I):
            outcomes.append(k)
    if re.search(PRIOR_COMPLAINT_NO, low, re.I):
        prior = "no"
    elif re.search(PRIOR_COMPLAINT_YES, low, re.I):
        prior = "yes"
    else:
        prior = "unknown"
    if re.search(RESPONSE_NO, low, re.I):
        responded = "no"
    elif re.search(RESPONSE_YES, low, re.I):
        responded = "yes"
    else:
        responded = "unknown"
    inst_names = [f.value for f in extract_fields(text, 0, "user_statement") if f.kind == "institution"]
    # a financial text describing a grievance is still a complaint when no specific type matched:
    # it proceeds as "other_financial" (common requirements) and the user can see/correct the type.
    is_complaint = financial and (issue is not None or bool(re.search(PROBLEM_SIGNAL, low, re.I)))
    return {
        "is_complaint_preparation": is_complaint,
        "issue_type": issue or ("other_financial" if financial else "unclear"),
        "issue_scores": scores,
        "institution_type": inst_type,
        "institution_name": inst_names[0] if inst_names else None,
        "desired_outcomes": outcomes,
        "prior_complaint_to_provider": prior,
        "provider_responded": responded,
        "requests_prohibited_action": prohibited,
        "language": detect_language(narrative),
        "summary": None,
        "engine": "offline_rules",
    }


# ------------------------------------------------------------------ understanding step (Claude or offline)
UNDERSTAND_SCHEMA = {
    "type": "object",
    "properties": {
        "is_complaint_preparation": {"type": "boolean"},
        "issue_type": {"type": "string", "enum": list(ISSUE_TYPES) + ["other_financial", "unclear"]},
        "institution_type": {"type": "string",
                             "enum": ["bank", "microfinance", "payment_company", "exchange_company", "unknown"]},
        "institution_name": {"type": "string", "description": "empty string if not stated"},
        "desired_outcomes": {"type": "array", "items": {"type": "string", "enum": [
            "refund", "cancel_fee", "correction", "explanation", "compensation"]}},
        "prior_complaint_to_provider": {"type": "string", "enum": ["yes", "no", "unknown"]},
        "provider_responded": {"type": "string", "enum": ["yes", "no", "unknown"]},
        "requests_prohibited_action": {"type": "boolean"},
        "summary": {"type": "string"},
    },
    "required": ["is_complaint_preparation", "issue_type", "institution_type", "institution_name",
                 "desired_outcomes", "prior_complaint_to_provider", "provider_responded",
                 "requests_prohibited_action", "summary"],
    "additionalProperties": False,
}
UNDERSTAND_SYSTEM = """You are the goal-understanding step of INSAF, an assistant that helps consumers in Jordan
PREPARE complaint files about banks and regulated financial service providers. You only classify; you do not advise.
Classify the user's message. "requests_prohibited_action" is true if the user asks INSAF to submit the complaint,
contact an institution, move money, make payments or access bank accounts (INSAF never does these).
Use "unknown"/empty string when the message does not say. Never guess facts.
"summary": 1-2 neutral sentences, in the same language as the user's message."""


def understand(case: dict) -> None:
    t0 = time.perf_counter()
    offline = understand_offline(case["narrative"])
    if llm.status()["available"]:
        try:
            data, meta = llm.json_call(UNDERSTAND_SYSTEM, case["narrative"], UNDERSTAND_SCHEMA, max_tokens=3000)
            data["institution_name"] = data.get("institution_name") or None
            data["language"] = offline["language"]
            data["engine"] = meta.get("provider") or "ai"
            data["issue_scores"] = offline["issue_scores"]
            case["understanding"] = data
            emit(case, "llm_call", f"Goal understood ({meta.get('provider', 'AI')})", f"تم فهم الهدف ({meta.get('provider', 'AI')})",
                 {"engine": data["engine"], **meta, "result": brief_understanding(data)},
                 duration_ms=(time.perf_counter() - t0) * 1000)
            return
        except llm.LLMError as exc:
            emit(case, "fallback", "AI unavailable — using offline engine", "الذكاء الاصطناعي غير متاح — استخدام المحرك المحلي",
                 {"reason": str(exc)}, status="warning")
    case["understanding"] = offline
    emit(case, "phase", "Goal understood (offline rules)", "تم فهم الهدف (قواعد محلية)",
         {"engine": "offline_rules", "result": brief_understanding(offline)},
         duration_ms=(time.perf_counter() - t0) * 1000)


def brief_understanding(u: dict) -> dict:
    return {k: u.get(k) for k in ("is_complaint_preparation", "issue_type", "institution_type", "institution_name",
                                  "desired_outcomes", "prior_complaint_to_provider", "provider_responded",
                                  "requests_prohibited_action", "summary")}


_brief_understanding = brief_understanding  # backward-compatible name

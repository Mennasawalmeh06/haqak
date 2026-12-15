"""What a complete complaint file needs, and the official CBJ basis for each requirement.

``REQUIREMENTS[req_id]["basis"]`` is either a pointer into the official CBJ knowledge base
(source_id, locator, contains) or ``None``. ``None`` means the item is HAQAK's own
evidence-organisation practice and is labelled "haqak_practice" in the UI/report — it is never
presented as an official rule.
"""
from __future__ import annotations

import json

from haqak.config import KB_CHUNKS_FILE

# ------------------------------------------------------------------ official basis lookup
_KB_CACHE: list[dict] | None = None


def kb_chunks() -> list[dict]:
    global _KB_CACHE
    if _KB_CACHE is None:
        _KB_CACHE = json.loads(KB_CHUNKS_FILE.read_text(encoding="utf-8"))
    return _KB_CACHE


def official(source_id: str, locator: str | None = None, contains: str | None = None) -> dict | None:
    for c in kb_chunks():
        if c["source_id"] != source_id:
            continue
        if locator and c["locator"] != locator:
            continue
        if contains and contains.lower() not in c["text"].lower():
            continue
        return {"chunk_id": c["chunk_id"], "source_id": c["source_id"], "title": c["title"],
                "title_ar": c.get("title_ar", ""), "url": c["url"], "locator": c["locator"], "text": c["text"]}
    return None


# requirement id -> definition. "basis" is either an official KB pointer or None
# (None = HAQAK evidence-organisation practice, labelled as such; NOT an official rule).
REQUIREMENTS: dict[str, dict] = {
    "provider_identified": {
        "en": "Name of the financial service provider", "ar": "اسم مقدّم الخدمة المالية",
        "q_en": "Which bank or financial company is the complaint about?",
        "q_ar": "ما اسم البنك أو الشركة المالية التي تتعلق بها الشكوى؟", "basis": None},
    "account_reference": {
        "en": "Account / card / contract reference number", "ar": "رقم الحساب أو البطاقة أو العقد",
        "q_en": "What is the account, card (last 4 digits only) or contract reference number?",
        "q_ar": "ما رقم الحساب أو البطاقة (آخر 4 أرقام فقط) أو رقم العقد؟", "basis": None},
    "incident_date": {
        "en": "Date(s) of the disputed event", "ar": "تاريخ الواقعة محل الاعتراض",
        "q_en": "On what date did the disputed charge or event happen? (DD/MM/YYYY)",
        "q_ar": "في أي تاريخ حدثت الواقعة أو الخصم محل الاعتراض؟ (يوم/شهر/سنة)", "basis": None},
    "disputed_amount": {
        "en": "Disputed amount", "ar": "المبلغ محل الاعتراض",
        "q_en": "What is the exact disputed amount in JOD?",
        "q_ar": "ما المبلغ محل الاعتراض بالدينار تحديداً؟", "basis": None},
    "issue_description": {
        "en": "Clear description of the problem", "ar": "وصف واضح للمشكلة",
        "q_en": "Please describe what happened in a few sentences.",
        "q_ar": "يرجى وصف ما حدث في بضع جمل.", "basis": None},
    "desired_outcome": {
        "en": "Requested outcome (refund, correction, explanation…)", "ar": "النتيجة المطلوبة (استرداد، تصحيح، توضيح…)",
        "q_en": "What outcome do you want (e.g., refund of the amount, cancellation of the fee, an explanation)?",
        "q_ar": "ما النتيجة التي تطلبها (مثل استرداد المبلغ، إلغاء الرسوم، تقديم توضيح)؟", "basis": None},
    "provider_complaint_filed": {
        "en": "Complaint first lodged with the provider (with its reference number)",
        "ar": "تقديم الشكوى أولاً لدى مقدّم الخدمة (مع رقمها المرجعي)",
        "q_en": "Have you already complained to the provider? If yes, what is the complaint reference number and date?",
        "q_ar": "هل قدّمت شكوى لمقدّم الخدمة؟ إن كان نعم، ما رقم الشكوى المرجعي وتاريخها؟",
        "basis": ("cbj_faq", "FAQ Q8", None)},
    "provider_response": {
        "en": "Provider's response, or proof the response period (up to 30 days) has passed",
        "ar": "ردّ مقدّم الخدمة، أو ما يثبت انقضاء مدة الرد (حتى 30 يوماً)",
        "q_en": "Did the provider respond? If yes, please upload the response. If not, on what date did you complain?",
        "q_ar": "هل ردّ مقدّم الخدمة؟ إن ردّ فيرجى رفع الرد، وإن لم يرد فما تاريخ تقديم الشكوى؟",
        "basis": ("cbj_faq", "FAQ Q8", None)},
    "contract_terms": {
        "en": "Contract / terms showing the agreed fee, rate or condition",
        "ar": "العقد أو الشروط التي تبيّن الرسوم أو الفائدة أو الشرط المتفق عليه",
        "q_en": "Do you have the contract or terms and conditions? Please upload them if possible.",
        "q_ar": "هل لديك العقد أو الشروط والأحكام؟ يرجى رفعها إن أمكن.",
        "basis": ("cbj_faq", "FAQ Q10", None)},
    "statement_of_charge": {
        "en": "Statement or record showing the disputed charge / transaction",
        "ar": "كشف أو سجل يُظهر الرسوم أو العملية محل الاعتراض",
        "q_en": "Do you have a statement showing the disputed charge? Please upload it if possible.",
        "q_ar": "هل لديك كشف حساب يُظهر الخصم محل الاعتراض؟ يرجى رفعه إن أمكن.",
        "basis": ("cbj_faq", "FAQ Q1", None)},
    "change_notification": {
        "en": "Notification received about the rate / installment change (or confirmation none was received)",
        "ar": "الإشعار المستلم بتغيير الفائدة أو القسط (أو تأكيد عدم استلامه)",
        "q_en": "Did the bank notify you about the change (SMS, e-mail, letter)? When?",
        "q_ar": "هل أبلغك البنك بالتغيير (رسالة نصية، بريد إلكتروني، خطاب)؟ ومتى؟",
        "basis": ("cbj_faq", "FAQ Q9", None)},
    "report_to_bank_date": {
        "en": "Date you reported the unrecognized transaction to the bank",
        "ar": "تاريخ إبلاغ البنك بالعملية غير المعروفة",
        "q_en": "On what date did you report the unrecognized transaction to your bank?",
        "q_ar": "في أي تاريخ أبلغت البنك بالعملية غير المعروفة؟",
        "basis": ("cbj_rights_responsibilities", None, "Report Unfamiliar Transactions")},
}

COMMON_REQS = ["provider_identified", "account_reference", "incident_date", "issue_description",
               "desired_outcome", "provider_complaint_filed", "provider_response"]
TYPE_REQS = {
    "fees_commissions": ["disputed_amount", "contract_terms", "statement_of_charge"],
    "unauthorized_transaction": ["disputed_amount", "statement_of_charge", "report_to_bank_date"],
    "interest_rate_change": ["contract_terms", "change_notification"],
    "loan_repayment": ["disputed_amount", "contract_terms"],
    "account_services": [],
    "e_wallet_payment": ["disputed_amount"],
    "returned_cheque": [],
    "microfinance": ["disputed_amount", "contract_terms"],
    "other_financial": [],
}


def requirement_basis(req_id: str) -> dict | None:
    b = REQUIREMENTS[req_id]["basis"]
    if not b:
        return None
    return official(b[0], b[1], b[2])


def required_items(understanding: dict) -> list[str]:
    issue = understanding.get("issue_type") or "other_financial"
    reqs = list(COMMON_REQS)
    for r in TYPE_REQS.get(issue, []):
        if r not in reqs:
            reqs.insert(4, r) if r == "disputed_amount" else reqs.append(r)
    return reqs

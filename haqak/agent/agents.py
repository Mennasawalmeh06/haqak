"""The INSAF agent team.

INSAF is organised as a team of specialised agents coordinated by an orchestrator. Each plan
tool belongs to one agent; every event the agent writes is tagged with the agent that produced
it, and every hand-over between agents is logged as an ``agent_message`` event. The UI's
"Agents board" is drawn ONLY from these events (nothing is animated from fake data).
"""
from __future__ import annotations

import contextvars

AGENTS: dict[str, dict] = {
    "orchestrator": {"en": "Orchestrator", "ar": "المنسّق", "icon": "🧭",
                     "role_en": "Understands the goal, plans, assigns work, asks the user",
                     "role_ar": "يفهم الهدف ويخطط ويوزّع المهام ويسأل المستخدم"},
    "privacy": {"en": "Privacy Guard", "ar": "حارس الخصوصية", "icon": "🔒",
                "role_en": "Masks personal identifiers before anything reaches an AI model",
                "role_ar": "يخفي البيانات الشخصية قبل أن تصل لأي نموذج ذكاء اصطناعي"},
    "documents": {"en": "Document Reader", "ar": "قارئ المستندات", "icon": "📄",
                  "role_en": "Reads statements, contracts, letters and scanned receipts (text layer + OCR)",
                  "role_ar": "يقرأ الكشوفات والعقود والرسائل والإيصالات الممسوحة (نص + OCR)"},
    "regulations": {"en": "Regulations Expert", "ar": "خبير الأنظمة", "icon": "⚖️",
                    "role_en": "Searches official Central Bank of Jordan consumer-protection texts",
                    "role_ar": "يبحث في نصوص البنك المركزي الأردني الرسمية لحماية المستهلك"},
    "auditor": {"en": "Financial Auditor", "ar": "المدقّق المالي", "icon": "🔍",
                "role_en": "Checks evidence, recalculates charges in code, computes the amount owed",
                "role_ar": "يفحص الأدلة ويعيد حساب الرسوم بالكود ويحسب المبلغ المستحق"},
    "bank_advocate": {"en": "Bank's Advocate", "ar": "محامي البنك", "icon": "🏦",
                      "role_en": "Plays the bank: tries to reject the complaint before the bank does",
                      "role_ar": "يلعب دور البنك: يحاول رفض الشكوى قبل أن يرفضها البنك"},
    "defender": {"en": "Insaf Defender", "ar": "محامي إنصاف", "icon": "🛡️",
                 "role_en": "Answers every objection with documents and official texts",
                 "role_ar": "يرد على كل اعتراض بالمستندات والنصوص الرسمية"},
    "judge": {"en": "Judge", "ar": "الحَكَم", "icon": "🧑‍⚖️",
              "role_en": "Accepts only evidence-backed answers and scores the complaint's strength",
              "role_ar": "لا يقبل إلا الردود المدعومة بالأدلة ويقيّم قوة الشكوى"},
    "followup": {"en": "Follow-up Agent", "ar": "وكيل المتابعة", "icon": "📅",
                 "role_en": "After you submit: tracks the bank's 30-day deadline and prepares the CBJ escalation",
                 "role_ar": "بعد التقديم: يتابع مهلة الـ30 يوماً لرد البنك ويجهّز التصعيد للبنك المركزي"},
    "drafter": {"en": "Drafter", "ar": "وكيل الصياغة", "icon": "✍️",
                "role_en": "Writes the complaint from verified facts only, plus prepared answers to the bank",
                "role_ar": "يكتب الشكوى من الحقائق المتحقق منها فقط مع ردود جاهزة على البنك"},
}

TOOL_AGENT = {
    "extract_document": "documents",
    "search_cbj_guidance": "regulations",
    "check_evidence": "auditor",
    "build_timeline": "auditor",
    "audit_amounts": "auditor",
    "bank_debate": "judge",
    "request_clarification": "orchestrator",
    "draft_complaint": "drafter",
    "human_approval": "orchestrator",
    "generate_report": "drafter",
}

# what the orchestrator says when handing a step to an agent (shown on the board)
HANDOFF = {
    "extract_document": ("Read this document and extract the facts: {doc}", "اقرأ هذا المستند واستخرج الحقائق: {doc}"),
    "search_cbj_guidance": ("Find the official CBJ text for: {query}", "ابحث عن النص الرسمي للبنك المركزي: {query}"),
    "check_evidence": ("Check which evidence we have and what is missing", "افحص الأدلة المتوفرة والناقصة"),
    "build_timeline": ("Put the events in chronological order", "رتّب الأحداث زمنياً"),
    "audit_amounts": ("Recalculate the charges: how much is the customer owed?", "أعد حساب الرسوم: كم المبلغ المستحق للعميل؟"),
    "bank_debate": ("Stress-test the complaint: let the Bank's Advocate attack it", "اختبر قوة الشكوى: خلّي محامي البنك يهاجمها"),
    "draft_complaint": ("Write the complaint from the verified facts", "اكتب الشكوى من الحقائق المتحقق منها"),
}

current_agent: contextvars.ContextVar[str] = contextvars.ContextVar("haqak_agent", default="orchestrator")


def public_agents() -> list[dict]:
    return [{"id": k, **v} for k, v in AGENTS.items()]

current_case: contextvars.ContextVar[dict | None] = contextvars.ContextVar("haqak_case", default=None)

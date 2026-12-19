"""Stand-alone tools that do not need a complaint case.

  POST /api/scan          "Check your statement in seconds": Document Reader + Financial Auditor on one
                          or more uploads. Nothing is stored: the files are deleted after the scan.
  POST /api/scan/sample   The same scan on the fictional sample statement + card terms.
  POST /api/ask           "Ask about your rights": answers ONLY from official CBJ passages, each answer
                          with its citations; says so honestly when the official texts do not cover it.
"""
from __future__ import annotations

import json
import shutil
import uuid

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from haqak import config
from haqak.agent import llm
from haqak.agent.audit import audit_amounts
from haqak.agent.checks import consistency_checks
from haqak.agent.facts import collect_facts
from haqak.agent.understanding import detect_language
from haqak.api.common import err, save_upload, store_document
from haqak.tools.extraction import extract_document
from haqak.tools.retrieval import search_cbj_guidance

router = APIRouter()


# ------------------------------------------------------------------ statement scan
def _scan(case: dict) -> dict:
    for d in case["documents"]:
        d["extraction"] = extract_document(d["path"], d["filename"])
    case["facts"] = collect_facts(case)
    case["observations"] = consistency_checks(case)
    audit = audit_amounts({**case})
    stmt_ids = {d["id"] for d in case["documents"] if d["extraction"]["doc_type"] == "account_statement"}
    fees = [f for f in case["facts"] if f["kind"] == "fee" and (not stmt_ids or f.get("doc_id") in stmt_ids)]
    other_obs = [o for o in case["observations"]
                 if o["type"] not in ("possible_duplicate_charge", "late_fee_after_on_time_payment", "contract_vs_statement")]
    items = audit["items"]
    nar_en = nar_ar = ""
    if items:
        nar_en = ("My statement shows: " + "; ".join(f"{i['title_en'].lower()} ({i['calculation_en']})" for i in items)
                  + f". I want a refund of {audit['total_owed']} {audit['currency']}.")
        nar_ar = ("يُظهر كشف حسابي: " + "؛ ".join(f"{i['title_ar']} ({i['calculation_ar']})" for i in items)
                  + f". أطلب استرداد {audit['total_owed']} {audit['currency']}.")
    return {
        "documents": [{"filename": d["filename"], "doc_type": d["extraction"]["doc_type"],
                       "pages": d["extraction"]["page_count"], "methods": d["extraction"]["methods"],
                       "warnings": d["extraction"]["warnings"]} for d in case["documents"]],
        "fees_found": [{"value": f["value"][:80], "amount": f["normalized"], "row": (f.get("snippet") or "")[:120],
                        "source": f["source"]} for f in fees][:20],
        "audit": {k: audit[k] for k in ("items", "total_owed", "currency")},
        "observations": [{"type": o["type"], "en": o["en"], "ar": o["ar"], "severity": o["severity"]} for o in
                         case["observations"]],
        "other_observations": len(other_obs),
        "suggested_narrative": {"en": nar_en, "ar": nar_ar},
        "stored": False,
    }


def _scan_case() -> dict:
    return {"id": "SCAN-" + uuid.uuid4().hex[:10].upper(), "documents": [], "narrative": "", "answers": {},
            "facts": [], "language": "ar"}


@router.post("/api/scan")
async def scan(files: list[UploadFile] = File(default=[])):
    files = [f for f in files if f.filename]
    if not files:
        err(400, "Upload a statement (PDF, PNG or JPG).", "ارفع كشف حساب (PDF أو PNG أو JPG).")
    if len(files) > 4:
        err(400, "At most 4 files per scan.", "الحد الأقصى 4 ملفات للفحص.")
    case = _scan_case()
    try:
        for up in files:
            case["documents"].append(await save_upload(case, up))
        return _scan(case)
    except HTTPException:
        raise
    finally:  # nothing is kept
        shutil.rmtree(config.UPLOAD_DIR / case["id"], ignore_errors=True)


@router.post("/api/scan/sample")
def scan_sample():
    case = _scan_case()
    try:
        for name in ("01_card_statement_fictional.pdf", "02_card_terms_fictional.pdf"):
            src = config.SAMPLE_DOCS_DIR / name
            case["documents"].append(store_document(case, name, src.read_bytes(), ".pdf"))
        out = _scan(case)
        out["sample"] = True
        return out
    finally:
        shutil.rmtree(config.UPLOAD_DIR / case["id"], ignore_errors=True)


# ------------------------------------------------------------------ ask about your rights
class AskBody(BaseModel):
    question: str


ASK_SCHEMA = {"type": "object", "properties": {
    "answered": {"type": "boolean"}, "answer": {"type": "string"},
    "citations": {"type": "array", "items": {"type": "string"}}},
    "required": ["answered", "answer", "citations"], "additionalProperties": False}
ASK_SYSTEM = """You answer a financial consumer's question in Jordan using ONLY the official Central Bank of Jordan
passages provided. Rules: cite the passage ids you used in "citations" (exact ids). If the passages do not answer the
question, set answered=false and say briefly what the official texts do cover. No legal advice, no invented rules,
numbers or deadlines. Answer in {lang_name}, in 2-5 short sentences, plain words."""
MIN_SCORE = 0.06


@router.post("/api/ask")
def ask(body: AskBody):
    q = (body.question or "").strip()
    if len(q) < 4:
        err(400, "Please write your question.", "اكتب سؤالك.")
    if len(q) > 600:
        err(400, "The question is too long.", "السؤال طويل جداً.")
    lang = detect_language(q)
    res = search_cbj_guidance(q, k=4)
    hits = [h for h in res["hits"] if h["score"] >= MIN_SCORE]
    sources = [{"id": h["chunk_id"], "title": h["title_ar"] if lang == "ar" else h["title"], "locator": h["locator"],
                "url": h["url"], "text": h["text"][:700], "score": h["score"]} for h in hits]
    if not hits:
        return {"answered": False, "engine": "retrieval", "language": lang, "sources": [],
                "answer": ("لم أجد نصاً رسمياً من البنك المركزي يجيب عن هذا السؤال. جرّب أن تسأل عن الرسوم أو الشكاوى أو "
                           "القروض أو البطاقات أو الفائدة." if lang == "ar" else
                           "I found no official CBJ text that answers this. Try asking about fees, complaints, loans, "
                           "cards or interest.")}
    if llm.status()["available"]:
        try:
            data, meta = llm.json_call(ASK_SYSTEM.format(lang_name="Arabic (simple, close to Jordanian usage)"
                                                         if lang == "ar" else "English"),
                                       json.dumps({"question": q, "passages": [{"id": s["id"], "source": s["title"],
                                                   "locator": s["locator"], "text": s["text"]} for s in sources]},
                                                  ensure_ascii=False), ASK_SCHEMA, max_tokens=1500)
            valid = [c for c in data["citations"] if c in {s["id"] for s in sources}]
            if data["answered"] and valid:  # an answer without a valid official citation is not shown
                return {"answered": True, "engine": meta.get("provider"), "language": lang, "answer": data["answer"],
                        "citations": valid, "sources": sources}
            if not data["answered"]:
                return {"answered": False, "engine": meta.get("provider"), "language": lang, "answer": data["answer"],
                        "citations": [], "sources": sources}
        except llm.LLMError:
            pass
    top = sources[0]
    lead = (f"أقرب نص رسمي لسؤالك من «{top['title']}» ({top['locator']}). النص الرسمي بالإنجليزية:"
            if lang == "ar" else f"The closest official text is from “{top['title']}” ({top['locator']}):")
    return {"answered": True, "engine": "retrieval", "language": lang, "answer": lead, "quote": top["text"][:450],
            "citations": [top["id"]], "sources": sources}

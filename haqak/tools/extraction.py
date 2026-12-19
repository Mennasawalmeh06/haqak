"""TOOL A — Document extraction.

Reads the real bytes of an uploaded PDF / image:
  * text-layer PDF pages  -> PyMuPDF text extraction
  * scanned pages / images -> RapidOCR (ONNX, runs locally, no system binary needed)
Then detects dates, monetary amounts, reference numbers, institution names, fee lines and
contract clauses with their page numbers and a confidence level. Unreadable pages and
ambiguous values are flagged, never guessed.
"""
from __future__ import annotations

import logging
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pymupdf

log = logging.getLogger("haqak.extraction")

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
MIN_TEXT_CHARS = 25          # below this a PDF page is treated as scanned
OCR_LOW_CONF = 0.80          # OCR lines below this score are flagged as uncertain

_ocr_engine = None
# One OCR job at a time: the ONNX models are the biggest memory spike, and two cases (or a case and a
# statement scan) running OCR together can exceed a small host's memory (e.g. 512 MB on a free tier).
_ocr_lock = __import__("threading").Lock()


def _get_ocr():
    global _ocr_engine
    if _ocr_engine is None:
        from rapidocr import RapidOCR  # imported lazily: heavy
        logging.getLogger("RapidOCR").setLevel(logging.WARNING)
        _ocr_engine = RapidOCR(params={"Global.log_level": "warning",
                                       # cap the detector's input size: same text, much less memory
                                       "Det.limit_type": "max", "Det.limit_side_len": 1280})
    return _ocr_engine


def ocr_available() -> bool:
    try:
        import rapidocr  # noqa: F401
        return True
    except Exception:
        return False


# ---------------------------------------------------------------- patterns
MONTHS = {m.lower(): i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July", "August", "September",
     "October", "November", "December"], 1)}
MONTHS.update({m[:3].lower(): i for m, i in list(MONTHS.items())})
AR_MONTHS = {"كانون الثاني": 1, "يناير": 1, "شباط": 2, "فبراير": 2, "آذار": 3, "اذار": 3, "مارس": 3,
             "نيسان": 4, "أبريل": 4, "ابريل": 4, "أيار": 5, "ايار": 5, "مايو": 5, "حزيران": 6,
             "يونيو": 6, "تموز": 7, "يوليو": 7, "آب": 8, "اب": 8, "أغسطس": 8, "أيلول": 9, "ايلول": 9,
             "سبتمبر": 9, "تشرين الأول": 10, "تشرين الاول": 10, "أكتوبر": 10, "تشرين الثاني": 11,
             "نوفمبر": 11, "كانون الأول": 12, "كانون الاول": 12, "ديسمبر": 12}

RE_DATE_NUM = re.compile(r"\b(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\b")
RE_DATE_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
RE_DATE_TXT = re.compile(r"\b(\d{1,2})\s+(" + "|".join(sorted(MONTHS, key=len, reverse=True)) +
                         r")\.?,?\s+(\d{4})\b", re.I)
RE_DATE_AR = re.compile(r"(\d{1,2})\s+(" + "|".join(sorted(AR_MONTHS, key=len, reverse=True)) +
                        r")\s+(\d{4})")
CUR = r"(?:JOD|JD|J\.D\.?|دينار(?:اً|ا)?(?:\s+أردني)?|د\.أ)"
NUM = r"(\d{1,3}(?:,\d{3})+(?:\.\d{1,3})?|\d+(?:\.\d{1,3})?)"
RE_AMT_PRE = re.compile(CUR + r"[ \t]*(-?)[ \t]*" + NUM, re.I)
RE_AMT_POST = re.compile(r"(?<![\w\-/])()" + NUM + r"\s{0,3}" + CUR, re.I)
RE_REF = re.compile(
    r"(?:(?:Ref(?:erence)?|Complaint|Ticket|Case|Contract|Loan|Account|Card|Statement|Transaction)"
    r"\s*(?:No\.?|Number|#|ID)?\s*[:#]?\s*|(?:رقم\s+(?:المرجع|الشكوى|العقد|القرض|الحساب|البطاقة|المعاملة)"
    r"\s*[:：]?\s*))([A-Z]{2,5}[-/]?\d[\d\-/]{3,}|\d[\d\-/]{5,})", re.I)
RE_REF_BARE = re.compile(r"\b([A-Z]{2,5}-\d{2,4}-\d{2,8}(?:-\d+)?)\b")
RE_INSTITUTION = re.compile(
    r"((?:[A-Z][a-z][\w&'.\-]*[ \t]+){0,4}(?:Bank|Microfinance|Finance Company|Financial Services"
    r"|Exchange Company)(?:[ \t]+(?:of[ \t]+)?[A-Z][a-z][\w&'.\-]*){0,3})"
    r"|((?:بنك|مصرف|شركة)[ \t]+[؀-ۿ \t]{2,48})")
FEE_WORDS = re.compile(r"\b(fee|fees|commission|charge[ds]?|penalt\w*|fine|interest)\b|رسوم|رسم|عمولة|غرامة|فائدة",
                       re.I)
RE_CLAUSE = re.compile(r"((?:Clause|Article|Section|Term)\s+\(?\d+(?:\.\d+)*\)?[^\n]{0,220}"
                       r"|(?:البند|المادة|بند)\s+\(?\d+\)?[^\n]{0,220})", re.I)
RE_RATE = re.compile(r"(\d{1,2}(?:\.\d{1,2})?)\s*%")

DOC_TYPES = [
    ("provider_response", r"response to your complaint|reply to your complaint|regret to inform|"
                          r"we have reviewed your complaint|رداً على شكواكم|ردا على شكواكم|نأسف"),
    ("complaint_receipt", r"complaint (?:receipt|acknowledg)|we have received your complaint|"
                          r"استلام الشكوى|تم استلام شكواكم"),
    ("account_statement", r"statement of account|account statement|card statement|opening balance|"
                          r"closing balance|كشف حساب"),
    ("contract", r"agreement|contract|terms and conditions|the borrower|the customer agrees|عقد|اتفاقية"),
    ("fee_notice", r"fee notice|tariff|schedule of fees|notice of change|إشعار"),
    ("receipt", r"payment receipt|receipt no|إيصال"),
]


@dataclass
class Field:
    kind: str            # date | amount | reference | institution | fee | clause | rate
    value: str
    normalized: str | None
    page: int
    snippet: str
    confidence: str      # high | medium | low
    source: str          # text_layer | ocr
    flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def _norm_date(d: int, m: int, y: int) -> str | None:
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return None


def _snippet(text: str, start: int, end: int, pad: int = 70) -> str:
    s = text[max(0, start - pad): min(len(text), end + pad)]
    return re.sub(r"\s+", " ", s).strip()


def _line_of(text: str, pos: int) -> str:
    a = text.rfind("\n", 0, pos) + 1
    b = text.find("\n", pos)
    return text[a: b if b >= 0 else len(text)].strip()


def normalize_text(text: str) -> str:
    """NFKC turns Arabic presentation-form glyphs (common in PDFs) back into normal letters."""
    return unicodedata.normalize("NFKC", text or "").translate(AR_DIGITS)


def _date_row(text: str, start: int, end: int) -> str:
    """Context for a date. If the date sits alone on its line (a table cell), return the row:
    the date line plus following lines up to the next date. Otherwise the sentence around it."""
    line = _line_of(text, start)
    if re.sub(re.escape(text[start:end]), "", line).strip(" :-–|"):
        return _snippet(text, start, end, pad=90)
    b = text.find("\n", end)
    row = [line]
    while b >= 0 and len(row) < 5:
        nb = text.find("\n", b + 1)
        nxt = text[b + 1: nb if nb >= 0 else len(text)].strip()
        if not nxt or RE_DATE_NUM.search(nxt):
            break
        row.append(nxt)
        b = nb
    return " | ".join(row)


def _context_lines(text: str, pos: int, before: int = 3) -> str:
    """The line containing pos plus up to `before` previous lines, joined with ' | '."""
    a = text.rfind("\n", 0, pos) + 1
    b = text.find("\n", pos)
    lines = [text[a: b if b >= 0 else len(text)].strip()]
    cur = a - 1
    for _ in range(before):
        if cur <= 0:
            break
        prev_start = text.rfind("\n", 0, cur) + 1
        prev = text[prev_start:cur].strip()
        cur = prev_start - 1
        if prev:
            lines.insert(0, prev)
        if RE_DATE_NUM.search(prev):  # a date usually starts a table row: stop there
            break
    return " | ".join(lines)


def extract_fields(text: str, page: int, source: str, low_conf_lines: set[str] | None = None) -> list[Field]:
    text = normalize_text(text)
    base_conf = "high" if source == "text_layer" else "medium"
    out: list[Field] = []
    seen: set[tuple] = set()

    def add(f: Field):
        # snippet is part of the key so that the SAME amount on two different lines
        # (e.g. a fee charged twice) is kept as two findings.
        key = (f.kind, f.normalized or f.value, f.page, f.snippet if f.kind in ("amount", "fee") else "")
        f.value = re.sub(r"\s+", " ", f.value).strip()
        if key in seen:
            return
        seen.add(key)
        if low_conf_lines and any(f.value in ln for ln in low_conf_lines):
            f.confidence = "low"
            f.flags.append("ocr_low_confidence")
        out.append(f)

    for m in RE_DATE_NUM.finditer(text):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        flags = []
        norm = _norm_date(d, mo, y)
        if norm is None:
            flags.append("invalid_date")
        elif d <= 12 and mo <= 12 and d != mo:
            flags.append("assumed_day_month_order")  # Jordan uses DD/MM/YYYY
        add(Field("date", m.group(0), norm, page, _date_row(text, m.start(), m.end()),
                  "low" if norm is None else base_conf, source, flags))
    for m in RE_DATE_ISO.finditer(text):
        norm = _norm_date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        add(Field("date", m.group(0), norm, page, _snippet(text, m.start(), m.end()),
                  base_conf if norm else "low", source, [] if norm else ["invalid_date"]))
    for m in RE_DATE_TXT.finditer(text):
        norm = _norm_date(int(m.group(1)), MONTHS[m.group(2).lower()[:3]] if len(m.group(2)) > 3
                          else MONTHS[m.group(2).lower()], int(m.group(3)))
        add(Field("date", m.group(0), norm, page, _snippet(text, m.start(), m.end()), base_conf, source))
    for m in RE_DATE_AR.finditer(text):
        norm = _norm_date(int(m.group(1)), AR_MONTHS[m.group(2)], int(m.group(3)))
        add(Field("date", m.group(0), norm, page, _snippet(text, m.start(), m.end()), base_conf, source))

    for rx in (RE_AMT_PRE, RE_AMT_POST):
        for m in rx.finditer(text):
            raw = m.group(2).replace(",", "")
            try:
                val = float(raw) * (-1 if m.group(1) == "-" else 1)
            except ValueError:
                continue
            line = _line_of(text, m.start())
            context = _context_lines(text, m.start(), before=3)
            flags = []
            if val == 0:
                flags.append("zero_amount")
            if val < 0:
                flags.append("credit_or_refund")
            add(Field("amount", m.group(0).strip(), f"{val:.3f} JOD", page, context[:240], base_conf, source, flags))
            fee_line = line if FEE_WORDS.search(line) else None
            if fee_line is None:
                # table layouts put the description on a previous line (date | description | ref | amount)
                for prev in reversed(context.split(" | ")[:-1]):
                    if FEE_WORDS.search(prev):
                        fee_line = prev
                        break
            if fee_line and val > 0:
                add(Field("fee", fee_line[:160], f"{val:.3f} JOD", page, context[:240], base_conf, source))

    for m in RE_REF.finditer(text):
        add(Field("reference", m.group(1), m.group(1).upper(), page, _snippet(text, m.start(), m.end()),
                  base_conf, source))
    for m in RE_REF_BARE.finditer(text):
        add(Field("reference", m.group(1), m.group(1).upper(), page, _snippet(text, m.start(), m.end()),
                  base_conf, source))

    for m in RE_INSTITUTION.finditer(text):
        name = re.sub(r"\s+", " ", (m.group(1) or m.group(2) or "")).strip(" .,:;")
        if len(name) < 6 or name.lower() in {"the bank", "your bank", "central bank"}:
            continue
        if "central bank of jordan" in name.lower() or "البنك المركزي" in name:
            continue
        add(Field("institution", name, name, page, _snippet(text, m.start(), m.end()), base_conf, source))

    for m in RE_CLAUSE.finditer(text):
        clause = re.sub(r"\s+", " ", m.group(1)).strip()
        add(Field("clause", clause[:220], None, page, clause[:260], base_conf, source))
    for m in RE_RATE.finditer(text):
        line = _line_of(text, m.start())
        add(Field("rate", m.group(0), f"{m.group(1)}%", page, line[:220], base_conf, source))
    return out


def classify_document(text: str) -> str:
    low = text.lower()
    for name, pattern in DOC_TYPES:
        if re.search(pattern, low):
            return name
    return "other"


def _ocr_image(img_bytes_or_path) -> tuple[str, list[dict]]:
    """OCR one image. On Linux servers it runs in a short-lived child process: the OCR models take
    ~200 MB that the ONNX runtime never gives back, so the server's memory returns to its baseline as
    soon as the page is read (needed on a 512 MB host). Elsewhere (Windows/macOS) it runs in-process."""
    with _ocr_lock:
        if _use_subprocess():
            import multiprocessing as mp
            with mp.get_context("fork").Pool(1) as pool:
                return pool.apply(_ocr_direct, (img_bytes_or_path,))
        return _ocr_direct(img_bytes_or_path)


def _use_subprocess() -> bool:
    import os
    import sys
    flag = os.environ.get("HAQAK_OCR_SUBPROCESS", "auto").lower()
    if flag in ("0", "off", "false"):
        return False
    return sys.platform.startswith("linux") or flag in ("1", "on", "true")


def _ocr_direct(img_bytes_or_path) -> tuple[str, list[dict]]:
    engine = _get_ocr()
    res = engine(img_bytes_or_path)
    lines = []
    txts = list(res.txts or []) if res is not None else []
    scores = list(res.scores or []) if res is not None else []
    for t, s in zip(txts, scores):
        lines.append({"text": t, "score": round(float(s), 3)})
    return "\n".join(l["text"] for l in lines), lines


def extract_document(path: str | Path, original_name: str | None = None) -> dict:
    """Run the extraction tool on one file. Returns a JSON-serialisable result dict."""
    path = Path(path)
    t0 = time.perf_counter()
    name = original_name or path.name
    result: dict = {"file": name, "pages": [], "fields": [], "warnings": [], "doc_type": "other",
                    "methods": []}
    ext = path.suffix.lower()
    try:
        if ext == ".pdf":
            doc = pymupdf.open(path)
            if doc.is_encrypted:
                result["warnings"].append("encrypted_pdf_unreadable")
                return _finish(result, t0)
            if doc.page_count == 0:  # PyMuPDF can "open" a damaged PDF that has no readable pages
                result["warnings"].append("unreadable_file: no pages (damaged PDF)")
                return _finish(result, t0)
            for i, page in enumerate(doc, 1):
                text = normalize_text(page.get_text("text"))
                method, low_lines, ocr_lines = "text_layer", set(), []
                if len(text.strip()) < MIN_TEXT_CHARS:
                    if ocr_available():
                        pix = page.get_pixmap(dpi=200)
                        text, ocr_lines = _ocr_image(pix.tobytes("png"))
                        method = "ocr"
                        low_lines = {l["text"] for l in ocr_lines if l["score"] < OCR_LOW_CONF}
                    else:
                        result["warnings"].append(f"page_{i}_scanned_but_ocr_unavailable")
                result["pages"].append(_page_record(i, text, method, ocr_lines))
                result["fields"] += [f.to_dict() for f in extract_fields(text, i, method, low_lines)]
        elif ext in {".png", ".jpg", ".jpeg"}:
            if not ocr_available():
                result["warnings"].append("image_uploaded_but_ocr_unavailable")
                return _finish(result, t0)
            text, ocr_lines = _ocr_image(str(path))
            low_lines = {l["text"] for l in ocr_lines if l["score"] < OCR_LOW_CONF}
            result["pages"].append(_page_record(1, text, "ocr", ocr_lines))
            result["fields"] += [f.to_dict() for f in extract_fields(text, 1, "ocr", low_lines)]
        else:
            result["warnings"].append("unsupported_file_type")
            return _finish(result, t0)
    except Exception as exc:  # corrupted file etc. — never crash the agent
        log.exception("extraction failed for %s", name)
        result["warnings"].append(f"unreadable_file: {type(exc).__name__}")
        return _finish(result, t0)

    full = "\n".join(p["text"] for p in result["pages"])
    result["doc_type"] = classify_document(full)
    for p in result["pages"]:
        if p["char_count"] < MIN_TEXT_CHARS:
            result["warnings"].append(f"page_{p['page']}_little_or_no_readable_text")
        if p.get("ocr_low_conf_lines"):
            result["warnings"].append(f"page_{p['page']}_has_{p['ocr_low_conf_lines']}_low_confidence_ocr_lines")
    return _finish(result, t0)


def _page_record(i: int, text: str, method: str, ocr_lines: list[dict]) -> dict:
    rec = {"page": i, "method": method, "char_count": len(text.strip()), "text": text}
    if ocr_lines:
        rec["ocr_mean_conf"] = round(sum(l["score"] for l in ocr_lines) / len(ocr_lines), 3)
        rec["ocr_low_conf_lines"] = sum(1 for l in ocr_lines if l["score"] < OCR_LOW_CONF)
    return rec


def _finish(result: dict, t0: float) -> dict:
    result["methods"] = sorted({p["method"] for p in result["pages"]})
    result["page_count"] = len(result["pages"])
    result["field_counts"] = {}
    for f in result["fields"]:
        result["field_counts"][f["kind"]] = result["field_counts"].get(f["kind"], 0) + 1
    result["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return result

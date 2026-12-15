"""Tool A — document extraction (PyMuPDF text layer + RapidOCR)."""
import json

from conftest import FIXTURES, SAMPLES
from haqak.tools.extraction import extract_document


def _vals(res, kind):
    return {f["normalized"] for f in res["fields"] if f["kind"] == kind}


def test_text_pdf_dates_amounts_refs():
    r = extract_document(SAMPLES / "01_card_statement_fictional.pdf")
    assert "text_layer" in r["methods"]
    assert {"2026-03-02", "2026-03-05", "2026-03-18", "2026-03-21"} <= _vals(r, "date")
    assert "TRX-2026-779555" in _vals(r, "reference")
    fees = [f for f in r["fields"] if f["kind"] == "fee"]
    assert sum(1 for f in fees if "45.000" in f["normalized"]) == 2, "duplicated annual fee must stay as two findings"
    assert r["doc_type"] == "account_statement"


def test_scanned_receipt_uses_ocr():
    r = extract_document(SAMPLES / "04_scanned_payment_receipt_fictional.pdf")
    assert "ocr" in r["methods"]
    assert "RCP-2026-55810" in _vals(r, "reference")


def test_arabic_contract():
    r = extract_document(SAMPLES / "05_microfinance_contract_ar_fictional.pdf")
    assert "MF-2025-30917" in _vals(r, "reference")
    assert any("1500" in v.replace(",", "") for v in _vals(r, "amount"))


def test_ground_truth_recall():
    gt = json.loads((SAMPLES / "ground_truth.json").read_text(encoding="utf-8"))
    for name, exp in gt["documents"].items():
        if not isinstance(exp, dict) or "references" not in exp:
            continue
        r = extract_document(SAMPLES / name)
        assert set(exp["references"]) <= _vals(r, "reference"), name


def test_blank_scan_is_flagged_not_invented():
    r = extract_document(FIXTURES / "blank_scan_fictional.pdf")
    assert not [f for f in r["fields"] if f["kind"] in ("amount", "date", "reference")]
    assert r["warnings"]


def test_corrupted_and_fake_pdf_do_not_crash():
    for name in ("corrupted.pdf", "fake.pdf"):
        r = extract_document(FIXTURES / name)
        assert r["warnings"], name

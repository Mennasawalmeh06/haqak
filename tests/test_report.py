"""PDF report generation (haqak/tools/report.py) and its self-verification."""
from pathlib import Path

import pymupdf
from conftest import skip_questions, wait

from haqak import store
from haqak.tools.report import verify_report


def _approved(client, sid):
    c = skip_questions(client, wait(client, client.post(f"/api/demo/scenarios/{sid}").json()["id"]))
    assert client.post(f"/api/cases/{c['id']}/approve", json={"content_hash": c["current_hash"], "confirm": True}).status_code == 200
    return c


def test_arabic_case_produces_a_valid_rtl_report(client):
    c = _approved(client, "S08")                     # Arabic scenario
    rep = client.post(f"/api/cases/{c['id']}/report").json()["report"]
    v = rep["verification"]
    assert v["valid"] and v["is_pdf"] and v["contains_case_id"] and v["pages"] >= 2
    path = Path(store.get(c["id"])["report"]["path"])
    text = "".join(p.get_text() for p in pymupdf.open(path))
    assert any("؀" <= ch <= "ۿ" or "ﹰ" <= ch <= "﻿" for ch in text)  # Arabic glyphs present


def test_verification_rejects_a_pdf_for_another_case(client):
    c = _approved(client, "S03")
    client.post(f"/api/cases/{c['id']}/report")
    path = Path(store.get(c["id"])["report"]["path"])
    other = dict(store.get(c["id"]), id="HQ-000000-OTHER")
    assert verify_report(path, other)["verification"]["valid"] is False

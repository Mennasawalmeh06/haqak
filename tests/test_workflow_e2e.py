"""End-to-end workflow through the HTTP API, exactly as the web UI drives it:

upload -> agent plans and calls real tools -> pauses for questions -> user answers -> draft ->
review edit -> explicit approval (content hash) -> gated report -> verified PDF download.

Offline engine (HAQAK_LLM_MODE=offline in conftest). Uses two fictional sample documents.
"""
import io

import pymupdf
from conftest import SAMPLES, wait


def _upload(name):
    return ("files", (name, (SAMPLES / name).read_bytes(), "application/pdf"))


def test_full_workflow_from_upload_to_verified_pdf(client):
    narrative = ("Rawabi Demo Bank charged the annual fee on my credit card twice in March 2026 "
                 "(JOD 45 each time). Card ending 4417.")
    r = client.post("/api/cases", data={"narrative": narrative},
                    files=[_upload("01_card_statement_fictional.pdf"), _upload("02_card_terms_fictional.pdf")])
    assert r.status_code == 200
    cid = r.json()["id"]

    # 1. the agent ran, made a case-specific plan and paused with questions
    c = wait(client, cid)
    assert c["status"] == "needs_input"
    tools = [s["tool"] for s in c["plan"]]
    assert tools.count("extract_document") == 2
    assert tools.index("check_evidence") < tools.index("draft_complaint") < tools.index("human_approval")
    assert tools[-1] == "generate_report"
    assert c["understanding"]["issue_type"] == "fees_commissions"

    # 2. every executed tool produced a real call + result event
    calls = [e["detail"].get("tool") for e in c["events"] if e["type"] == "tool_call"]
    results = [e["detail"].get("tool") for e in c["events"] if e["type"] == "tool_result"]
    assert calls.count("extract_document") == 2 and results.count("extract_document") == 2
    assert "search_cbj_guidance" in calls and "search_cbj_guidance" in results

    # 3. provenance: document facts carry a page; references are official CBJ sources
    doc_facts = [f for f in c["facts"] if f["provenance"] == "document_extracted"]
    assert doc_facts and all(f["page"] for f in doc_facts)
    assert c["references"] and all(r["provenance"] == "official_source" and "cbj.gov.jo" in r["url"]
                                   for r in c["references"])
    assert "possible_duplicate_charge" in [o["type"] for o in c["observations"]]

    # 4. the source viewer can render the page and locate an extracted value
    d0 = c["documents"][0]
    png = client.get(f"/api/cases/{cid}/documents/{d0['id']}/page/1.png")
    assert png.status_code == 200 and png.headers["content-type"] == "image/png"
    hit = client.get(f"/api/cases/{cid}/documents/{d0['id']}/page/1/find", params={"q": "Annual card fee"}).json()
    assert hit["text_layer"] and hit["rects"]

    # 5. the user answers one question and declines the rest; the agent resumes
    answers = {q["id"]: {"status": "not_available", "value": ""} for q in c["questions"]}
    answers["desired_outcome"] = {"status": "provided", "value": "Refund of the duplicate annual fee"}
    assert client.post(f"/api/cases/{cid}/answers", json={"answers": answers}).status_code == 200
    c = wait(client, cid)
    assert c["status"] == "awaiting_approval" and c["draft"]["body"]
    assert {i["id"]: i["status"] for i in c["evidence"]["items"]}["desired_outcome"] == "present"

    # 6. the user edits the draft; the hash they must approve changes with it
    before = c["current_hash"]
    c = client.put(f"/api/cases/{cid}/review", json={"subject": c["draft"]["subject"] + " (reviewed)"}).json()
    assert c["current_hash"] != before

    # 7. explicit approval of exactly the reviewed content, then the gated report
    assert client.post(f"/api/cases/{cid}/approve", json={"content_hash": c["current_hash"], "confirm": True}).status_code == 200
    r = client.post(f"/api/cases/{cid}/report")
    assert r.status_code == 200
    c = r.json()
    assert c["status"] == "report_ready" and c["report"]["verification"]["valid"]

    # 8. the downloaded file is a real PDF about this case
    pdf = client.get(f"/api/cases/{cid}/report.pdf")
    assert pdf.status_code == 200
    doc = pymupdf.open(stream=io.BytesIO(pdf.content), filetype="pdf")
    text = "".join(p.get_text() for p in doc)
    assert doc.page_count >= 2 and cid in text and "(reviewed)" in text

    # 9. ordering: the approval event precedes the report tool call
    types = [(e["type"], e["detail"].get("tool")) for e in c["events"]]
    assert types.index(("approval", None)) < types.index(("tool_call", "generate_report"))

    # 10. dashboard numbers include this case's real report
    assert client.get("/api/stats").json()["reports"] >= 1

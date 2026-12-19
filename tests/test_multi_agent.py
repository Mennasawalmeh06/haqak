"""Multi-agent upgrade: privacy guard, free providers + fallback, auditor, debate judge."""
import json

from conftest import wait

from haqak import config, privacy
from haqak.agent import debate, llm


def test_privacy_mask_roundtrip():
    text = ("Customer name: Lina Haddad | card 4111 1111 1111 1111 | 0791234567 | lina@example.com | "
            "National ID: 9981234567 | JOD 45.000 | CMP-2026-00417 | XXXX-XXXX-XXXX-4417")
    masked, mapping = privacy.mask(text)
    for secret in ("Lina Haddad", "4111 1111 1111 1111", "0791234567", "lina@example.com", "9981234567"):
        assert secret not in masked
    for kept in ("JOD 45.000", "CMP-2026-00417", "XXXX-XXXX-XXXX-4417"):  # amounts and refs stay usable
        assert kept in masked
    assert privacy.unmask(masked, mapping) == text
    assert privacy.summary(mapping)["NAME"] == 1


class _Resp:
    def __init__(self, code, payload):
        self.status_code, self._p = code, payload

    def json(self):
        return self._p


def test_free_provider_fallback_and_masking(monkeypatch):
    monkeypatch.setattr(config, "LLM_MODE", "auto")
    monkeypatch.setattr(config, "LLM_PROVIDER", "auto")
    monkeypatch.setattr(llm, "_provider_keys", lambda: {"gemini": True, "groq": True, "deepseek": False})
    monkeypatch.setattr(llm, "_claude_ok", lambda: False)
    monkeypatch.setitem(llm._status, "checked", True)
    monkeypatch.setitem(llm._status, "available", True)
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setenv("GROQ_API_KEY", "y")
    sent = []

    def fake_post(url, json=None, timeout=None, headers=None):
        sent.append((url, json))
        if "googleapis" in url:
            return _Resp(429, {})  # Gemini free quota exhausted -> must fall back to Groq
        user = json["messages"][1]["content"]
        return _Resp(200, {"model": "groq-test", "choices": [{"finish_reason": "stop", "message": {
            "content": '{"answer": "' + user.split("|")[0].strip() + '"}'}}]})
    import httpx
    monkeypatch.setattr(httpx, "post", fake_post)
    schema = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}
    data, meta = llm.json_call("sys", "Customer name: Lina Haddad | JOD 45", schema)
    assert meta["provider"] == "groq" and meta["failed_providers"]
    assert all("Lina Haddad" not in j["messages"][1]["content"] for _, j in sent)  # never sent
    assert data["answer"] == "Customer name: Lina Haddad"  # restored locally


def test_schema_check_rejects_bad_answer():
    schema = {"type": "object", "properties": {"x": {"type": "string", "enum": ["a"]}}, "required": ["x"]}
    assert llm._schema_problem({"x": "b"}, schema)
    assert llm._schema_problem({}, schema)
    assert llm._schema_problem({"x": "a"}, schema) is None


def test_s01_auditor_debate_and_score_rises(client):
    c = client.post("/api/demo/scenarios/S01").json()
    c = wait(client, c["id"])
    assert c["status"] == "needs_input"
    assert c["audit"]["total_owed"] == "60.000"
    before = c["debate"]["score"]
    verdicts = {r["key"]: r["verdict"] for r in c["debate"]["rounds"]}
    assert verdicts["duplicate_charge"] == "rebutted" and verdicts["late_fee"] == "rebutted"
    assert verdicts["desired_outcome"] == "conceded"  # the planted gap is reported as a weak point
    agents = {e.get("agent") for e in c["events"]}
    assert {"orchestrator", "documents", "regulations", "auditor", "bank_advocate", "defender", "judge"} <= agents
    ans = {q["id"]: {"status": "provided", "value": "Refund the duplicate JOD 45 and cancel the JOD 15 late fee"}
           for q in c["questions"]}
    client.post(f"/api/cases/{c['id']}/answers", json={"answers": ans})
    c = wait(client, c["id"])
    assert c["status"] == "awaiting_approval"
    assert c["debate"]["score"] > before and c["debate"]["previous_score"] == before
    assert "Possible objection" in c["draft"]["body"]


def test_judge_rejects_invented_citations():
    cat = {"F1": {"provenance": "document_extracted", "label": "x"}, "F2": {"provenance": "user_provided", "label": "y"}}
    assert debate._judge(["F99"], "document", cat)[0] == "conceded"   # citation that does not exist
    assert debate._judge(["F2"], "document", cat)[0] == "partial"     # user's word only
    assert debate._judge(["F1", "F99"], "document", cat)[:2] == ("rebutted", ["F1"])


def test_report_annex_and_followup(client):
    from conftest import wait
    c = client.post("/api/demo/scenarios/S02").json()
    c = wait(client, c["id"])
    if c["status"] == "needs_input":
        ans = {q["id"]: {"status": "provided", "value": "Refund of the duplicate JOD 45"} for q in c["questions"]}
        client.post(f"/api/cases/{c['id']}/answers", json={"answers": ans})
        c = wait(client, c["id"])
    assert c["status"] == "awaiting_approval"
    r = client.post(f"/api/cases/{c['id']}/approve", json={"content_hash": c["current_hash"], "confirm": True})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/cases/{c['id']}/report")
    assert r.status_code == 200, r.text
    rep = r.json()["report"]
    assert rep["verification"]["valid"] and rep["verification"]["evidence_pages"] >= 1
    # follow-up: provider route -> 30-day deadline from CBJ FAQ Q8 (HAQAK_TODAY=2026-12-14 in tests)
    r = client.post(f"/api/cases/{c['id']}/followup", json={"submitted_on": "2026-12-01", "reference": "CMP-1"})
    f = r.json()["followup"]
    assert f["submitted_to"] == "provider" and f["deadline"] == "2026-12-31" and f["days_left"] == 17
    # too early: the agent refuses a "no response" escalation
    r = client.post(f"/api/cases/{c['id']}/followup/escalate", json={"reason": "no_response"})
    assert r.status_code == 409
    # not convinced: allowed any time
    r = client.post(f"/api/cases/{c['id']}/followup/escalate", json={"reason": "not_convinced", "provider_reply": "fee is correct"})
    esc = r.json()["followup"]["escalation"]
    assert "CMP-1" in esc["subject"] and "60.000" in esc["body"] or "45.000" in esc["body"]
    ics = client.get(f"/api/cases/{c['id']}/followup.ics")
    assert ics.status_code == 200 and "DTSTART;VALUE=DATE:20261231" in ics.text
    r = client.post(f"/api/cases/{c['id']}/followup", json={"submitted_on": "2099-01-01"})
    assert r.status_code == 400


def test_scan_and_ask(client):
    r = client.post("/api/scan/sample").json()
    assert r["audit"]["total_owed"] == "60.000" and r["stored"] is False
    with open("data/sample_docs/01_card_statement_fictional.pdf", "rb") as f:
        r = client.post("/api/scan", files=[("files", ("s.pdf", f, "application/pdf"))])
    assert r.status_code == 200 and r.json()["fees_found"]
    a = client.post("/api/ask", json={"question": "كم مدة رد البنك على الشكوى"}).json()
    assert a["answered"] and "cbj_faq#68" in a["citations"]
    a = client.post("/api/ask", json={"question": "what is the weather tomorrow"}).json()
    assert a["answered"] is False and a["sources"] == []


def test_fill_defaults_and_gemini_discovery(monkeypatch):
    schema = {"type": "object", "properties": {"steps": {"type": "array", "items": {"type": "object", "properties": {
        "tool": {"type": "string", "enum": ["a"]}, "doc_id": {"type": "string"}}, "required": ["tool", "doc_id"]}}},
        "required": ["steps"]}
    d = llm._fill_defaults({"steps": [{"tool": "a"}]}, schema)
    assert llm._schema_problem(d, schema) is None and d["steps"][0]["doc_id"] == ""
    import httpx

    class R:
        def __init__(self, j): self._j = j
        def json(self): return self._j
    monkeypatch.setattr(httpx, "get", lambda *a, **k: R({"data": [{"id": "models/gemini-3.5-flash"}, {"id": "models/gemini-3.5-flash-lite"},
                                                                {"id": "models/gemini-3-flash-preview"}, {"id": "models/gemini-3.5-pro"}]}))
    llm._discovered.clear()
    assert llm._discover_gemini_model("https://x", "k") == "gemini-3.5-flash"
    llm._discovered.clear()

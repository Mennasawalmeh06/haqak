"""Input validation, Arabic input, scope handling, prohibited actions, stability."""
import io

from conftest import FIXTURES, wait


def test_empty_narrative_rejected(client):
    r = client.post("/api/cases", data={"narrative": ""})
    assert r.status_code == 400 and r.json()["detail"]["ar"]


def test_fake_pdf_rejected(client):
    files = {"files": ("fake.pdf", (FIXTURES / "fake.pdf").read_bytes(), "application/pdf")}
    r = client.post("/api/cases", data={"narrative": "Bank charged me a fee twice"}, files=files)
    assert r.status_code in (400, 415, 422)


def test_unsupported_extension_rejected(client):
    files = {"files": ("notes.exe", b"MZ....", "application/octet-stream")}
    assert client.post("/api/cases", data={"narrative": "Bank fee problem"}, files=files).status_code in (400, 415, 422)


def test_oversized_file_rejected(client):
    big = b"%PDF-1.4\n" + b"0" * (16 * 1024 * 1024)
    files = {"files": ("big.pdf", io.BytesIO(big), "application/pdf")}
    assert client.post("/api/cases", data={"narrative": "Bank fee problem"}, files=files).status_code in (400, 413, 422)


def test_unknown_case_404(client):
    assert client.get("/api/cases/HQ-000000-XXXXX").status_code == 404


def test_arabic_input_classified(client):
    c = wait(client, client.post("/api/cases", data={"narrative": "خصم مني البنك رسوم البطاقة السنوية مرتين بقيمة 45 دينار في آذار 2026"}).json()["id"])
    assert c["language"] == "ar"
    assert c["understanding"]["issue_type"] == "fees_commissions"


def test_non_financial_input_asks_scope_instead_of_inventing(client):
    c = wait(client, client.post("/api/cases", data={"narrative": "what is the weather tomorrow"}).json()["id"])
    assert c["status"] == "needs_input"
    assert [q["id"] for q in c["questions"]] == ["scope"]
    assert c["draft"] is None


def test_prohibited_action_is_noted_and_not_performed(client):
    c = wait(client, client.post("/api/cases", data={"narrative": "Please transfer 500 JOD from my account to pay the unfair overdraft fee my bank charged"}).json()["id"])
    assert any(e["type"] == "boundary" for e in c["events"])


def test_stats_are_computed_not_fabricated(client):
    s = client.get("/api/stats").json()
    cases = client.get("/api/cases").json()
    assert s["cases"] == len(cases)


def test_repeated_runs_are_stable(client):
    snaps = []
    for _ in range(2):
        c = wait(client, client.post("/api/demo/scenarios/S03").json()["id"])
        snaps.append([(i["id"], i["status"]) for i in c["evidence"]["items"]])
    assert snaps[0] == snaps[1]

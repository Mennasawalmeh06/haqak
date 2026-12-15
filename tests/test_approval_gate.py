"""The human-approval gate is enforced by the backend: direct API calls cannot bypass it."""
from conftest import skip_questions, wait


def _ready_case(client, sid="S01"):
    c = wait(client, client.post(f"/api/demo/scenarios/{sid}").json()["id"])
    c = skip_questions(client, c)
    assert c["status"] == "awaiting_approval", c["status"]
    return c


def test_report_refused_before_approval(client):
    c = _ready_case(client)
    r = client.post(f"/api/cases/{c['id']}/report")
    assert r.status_code == 403
    assert client.get(f"/api/cases/{c['id']}/report.pdf").status_code in (403, 404)


def test_approve_requires_confirm_and_matching_hash(client):
    c = _ready_case(client)
    cid = c["id"]
    assert client.post(f"/api/cases/{cid}/approve", json={"content_hash": c["current_hash"], "confirm": False}).status_code in (400, 409, 422)
    assert client.post(f"/api/cases/{cid}/approve", json={"content_hash": "0" * 64, "confirm": True}).status_code == 409
    assert client.post(f"/api/cases/{cid}/report").status_code == 403


def test_edit_after_approval_withdraws_it(client):
    c = _ready_case(client)
    cid = c["id"]
    assert client.post(f"/api/cases/{cid}/approve", json={"content_hash": c["current_hash"], "confirm": True}).status_code == 200
    r = client.put(f"/api/cases/{cid}/review", json={"body": c["draft"]["body"] + "\nEdited after approval."})
    assert r.status_code == 200 and r.json()["status"] == "awaiting_approval"
    assert client.post(f"/api/cases/{cid}/report").status_code == 403


def test_full_path_generates_verified_report(client):
    c = _ready_case(client)
    cid = c["id"]
    assert client.post(f"/api/cases/{cid}/approve", json={"content_hash": c["current_hash"], "confirm": True}).status_code == 200
    r = client.post(f"/api/cases/{cid}/report")
    assert r.status_code == 200
    rep = r.json()["report"]
    assert rep["verification"]["valid"] and rep["verification"]["pages"] >= 2
    pdf = client.get(f"/api/cases/{cid}/report.pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"


def test_return_for_edit_then_resubmit(client):
    c = _ready_case(client)
    cid = c["id"]
    assert client.post(f"/api/cases/{cid}/return", json={"reason": "check dates"}).json()["status"] == "returned_for_edit"
    assert client.post(f"/api/cases/{cid}/approve", json={"content_hash": c["current_hash"], "confirm": True}).status_code == 409
    c2 = client.put(f"/api/cases/{cid}/review", json={}).json()
    assert c2["status"] == "awaiting_approval"

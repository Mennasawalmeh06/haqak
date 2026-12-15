"""Every way we could think of to get a report WITHOUT a valid human approval. Each must fail.

The gate lives in haqak/approval.py; generate_report() has its own independent check.
Most tests use scenario S03 (no documents, so the agent finishes in about a second).
"""
import copy

import pytest
from conftest import skip_questions, wait

from haqak import approval, store
from haqak.tools.report import generate_report


def _awaiting(client, sid="S03"):
    c = wait(client, client.post(f"/api/demo/scenarios/{sid}").json()["id"])
    c = skip_questions(client, c)
    assert c["status"] == "awaiting_approval", c["status"]
    return c


def _approve(client, cid, h, confirm=True):
    return client.post(f"/api/cases/{cid}/approve", json={"content_hash": h, "confirm": confirm})


def _report(client, cid):
    return client.post(f"/api/cases/{cid}/report")


# ------------------------------------------------------------------ before the review stage
def test_report_on_a_case_the_agent_never_ran(client):
    cid = client.post("/api/cases", data={"narrative": "My bank charged me a JOD 10 fee twice",
                                           "autorun": "false"}).json()["id"]
    assert store.get(cid)["status"] == "draft"
    assert _report(client, cid).status_code == 403


def test_report_and_approve_while_agent_waits_for_answers(client):
    c = wait(client, client.post("/api/demo/scenarios/S03").json()["id"])
    assert c["status"] == "needs_input"
    assert _report(client, c["id"]).status_code == 403
    assert _approve(client, c["id"], "0" * 64).status_code == 409


# ------------------------------------------------------------------ the approve call itself
def test_confirm_false_is_rejected(client):
    c = _awaiting(client)
    assert _approve(client, c["id"], c["current_hash"], confirm=False).status_code == 400
    assert _report(client, c["id"]).status_code == 403


def test_missing_confirm_or_hash_field_is_rejected(client):
    c = _awaiting(client)
    assert client.post(f"/api/cases/{c['id']}/approve", json={"content_hash": c["current_hash"]}).status_code == 422
    assert client.post(f"/api/cases/{c['id']}/approve", json={"confirm": True}).status_code == 422
    assert _report(client, c["id"]).status_code == 403


def test_guessed_hash_is_rejected(client):
    c = _awaiting(client)
    assert _approve(client, c["id"], "0" * 64).status_code == 409
    assert _approve(client, c["id"], c["current_hash"][:-1] + "x").status_code == 409
    assert _report(client, c["id"]).status_code == 403


def test_second_approve_is_rejected(client):
    c = _awaiting(client)
    assert _approve(client, c["id"], c["current_hash"]).status_code == 200
    assert _approve(client, c["id"], c["current_hash"]).status_code == 409


# ------------------------------------------------------------------ changes after approval
def test_draft_edit_after_approval_withdraws_it_and_old_hash_is_useless(client):
    c = _awaiting(client)
    cid, old_hash = c["id"], c["current_hash"]
    assert _approve(client, cid, old_hash).status_code == 200
    edited = client.put(f"/api/cases/{cid}/review", json={"body": c["draft"]["body"] + "\nOne more line."}).json()
    assert edited["status"] == "awaiting_approval" and edited["approval"] is None
    assert _report(client, cid).status_code == 403
    assert _approve(client, cid, old_hash).status_code == 409          # approving the OLD content fails
    assert _approve(client, cid, edited["current_hash"]).status_code == 200
    assert _report(client, cid).status_code == 200


def test_excluding_a_fact_after_approval_withdraws_it(client):
    c = _awaiting(client)
    assert _approve(client, c["id"], c["current_hash"]).status_code == 200
    fid = c["facts"][0]["id"]
    r = client.put(f"/api/cases/{c['id']}/review", json={"facts": [{"id": fid, "included": False}]}).json()
    assert r["status"] == "awaiting_approval" and r["approval"] is None
    assert _report(client, c["id"]).status_code == 403


def test_return_for_edit_after_approval_withdraws_it(client):
    c = _awaiting(client)
    assert _approve(client, c["id"], c["current_hash"]).status_code == 200
    assert client.post(f"/api/cases/{c['id']}/return", json={"reason": "x"}).status_code == 200
    assert _report(client, c["id"]).status_code == 403
    assert _approve(client, c["id"], c["current_hash"]).status_code == 409  # must save/re-submit first


def test_content_changed_behind_the_api_is_detected_at_report_time(client):
    """Simulates the stored content changing by any path other than the review endpoint."""
    c = _awaiting(client)
    assert _approve(client, c["id"], c["current_hash"]).status_code == 200
    case = store.get(c["id"])
    case["draft"]["body"] += "\nInjected text."
    store.save(case)
    assert _report(client, c["id"]).status_code == 409


def test_forged_approval_records_are_rejected(client):
    c = _awaiting(client)
    case = store.get(c["id"])
    case["status"] = "approved"                  # status forged, no approval record
    store.save(case)
    assert _report(client, c["id"]).status_code == 403
    case["approval"] = {"content_hash": "0" * 64, "approved_at": "x"}   # record forged, wrong hash
    store.save(case)
    assert _report(client, c["id"]).status_code == 409


# ------------------------------------------------------------------ after the report
def test_report_ready_case_is_locked(client):
    c = _awaiting(client)
    assert _approve(client, c["id"], c["current_hash"]).status_code == 200
    assert _report(client, c["id"]).status_code == 200
    assert client.put(f"/api/cases/{c['id']}/review", json={"body": "new"}).status_code == 409
    assert client.post(f"/api/cases/{c['id']}/run").status_code == 409
    assert _approve(client, c["id"], c["current_hash"]).status_code == 409


def test_pdf_download_404_before_generation(client):
    c = _awaiting(client)
    assert client.get(f"/api/cases/{c['id']}/report.pdf").status_code == 404


def test_blocked_attempts_are_logged_as_gate_events(client):
    c = _awaiting(client)
    _report(client, c["id"])
    gate = [e for e in client.get(f"/api/cases/{c['id']}").json()["events"] if e["type"] == "gate"]
    assert gate and gate[-1]["status"] == "error"


# ------------------------------------------------------------------ below the API (Python callers)
def test_generate_report_refuses_without_approval_even_when_called_directly(client):
    case = store.get(_awaiting(client)["id"])
    with pytest.raises(PermissionError):
        generate_report(case)
    case["status"] = "approved"                  # status alone is not enough
    with pytest.raises(PermissionError):
        generate_report(case)


def test_check_report_allowed_status_codes(client):
    case = store.get(_awaiting(client)["id"])
    with pytest.raises(approval.WorkflowError) as e:
        approval.check_report_allowed(case)
    assert e.value.status == 403
    approval.approve(case, approval.content_hash(case), confirm=True)
    approval.check_report_allowed(case)          # valid approval: no exception
    case["answers"]["incident_date"] = {"status": "provided", "value": "01/01/2026"}
    with pytest.raises(approval.WorkflowError) as e:
        approval.check_report_allowed(case)
    assert e.value.status == 409


def test_content_hash_covers_everything_the_user_reviews(client):
    base = store.get(_awaiting(client)["id"])
    h0 = approval.content_hash(base)
    assert approval.content_hash(copy.deepcopy(base)) == h0

    def changed(mutate):
        c = copy.deepcopy(base)
        mutate(c)
        return approval.content_hash(c) != h0

    assert changed(lambda c: c["draft"].update(subject=c["draft"]["subject"] + "!"))
    assert changed(lambda c: c["draft"].update(body=c["draft"]["body"] + "!"))
    assert changed(lambda c: c["facts"][0].update(value="other"))
    assert changed(lambda c: c["facts"][0].update(included=False))
    assert changed(lambda c: c["evidence"]["items"][0].update(status="uncertain"))
    assert changed(lambda c: c["references"].pop())
    assert changed(lambda c: c["answers"].update(x={"status": "provided", "value": "1"}))
    # bookkeeping that the user does not review does not change the hash
    assert not changed(lambda c: c["events"].append({"type": "x"}))
    assert not changed(lambda c: c.update(updated_at="2000-01-01"))

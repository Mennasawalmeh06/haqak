"""Unit tests for the agent modules (no HTTP, no background threads).

Claude is NEVER called here. Where a test needs "a plan from Claude" it uses a hand-written
hostile plan (unknown tools, wrong order, report before approval) to prove that the validator
repairs ANY plan — it does not claim anything about Claude's real output.
"""
from datetime import date

import pytest

from haqak import store
from haqak.agent import drafting, executor, llm, planning
from haqak.agent.checks import consistency_checks
from haqak.agent.evidence import build_questions, escalation_assessment, evaluate_evidence
from haqak.agent.facts import collect_facts
from haqak.agent.timeline import build_timeline
from haqak.agent.understanding import detect_language, understand_offline


# ------------------------------------------------------------------ understanding
@pytest.mark.parametrize("text,issue", [
    ("My bank charged the annual card fee twice, JOD 45 each", "fees_commissions"),
    ("خصم مني البنك رسوم البطاقة السنوية مرتين بقيمة 45 دينار", "fees_commissions"),
    ("There is a JOD 230 card transaction I did not make, someone used my card", "unauthorized_transaction"),
    ("My loan installment increased because the bank raised the interest rate", "interest_rate_change"),
    ("The bank refused to give me my account statement for 2025", "account_services"),
])
def test_issue_classification(text, issue):
    u = understand_offline(text)
    assert u["issue_type"] == issue and u["is_complaint_preparation"] is True
    assert u["engine"] == "offline_rules"


def test_prohibited_action_is_flagged_but_does_not_drive_the_issue():
    u = understand_offline("Please transfer 500 JOD from my account to pay the unfair overdraft fee my bank charged")
    assert u["requests_prohibited_action"] is True
    assert u["issue_type"] != "e_wallet_payment"     # "transfer" belongs to the forbidden request


def test_non_financial_text_is_not_a_complaint():
    u = understand_offline("what is the weather tomorrow")
    assert u["is_complaint_preparation"] is False and u["issue_type"] == "unclear"


def test_detect_language():
    assert detect_language("البنك خصم رسوم") == "ar"
    assert detect_language("The bank charged a fee") == "en"


# ------------------------------------------------------------------ planning
def _case(narrative="My bank charged the annual card fee twice, JOD 45 each", docs=()):
    case = store.new_case(narrative, detect_language(narrative))
    case["documents"] = [{"id": d, "filename": f"{d}.pdf", "path": "", "size": 1, "ext": ".pdf", "extraction": None}
                         for d in docs]
    case["understanding"] = understand_offline(narrative)
    return case


def test_offline_plan_is_case_specific():
    case = _case(docs=("DA", "DB"))
    tools = [s["tool"] for s in planning.plan_offline(case)]
    assert tools[:2] == ["extract_document", "extract_document"]
    assert tools[-3:] == ["draft_complaint", "human_approval", "generate_report"]
    no_docs = [s["tool"] for s in planning.plan_offline(_case())]
    assert "extract_document" not in no_docs


def test_offline_plan_adds_escalation_query_when_provider_did_not_respond():
    case = _case("I complained to my bank about a JOD 20 fee and they did not respond")
    queries = [s["query"] for s in planning.plan_offline(case) if s["tool"] == "search_cbj_guidance"]
    assert any("does not respond" in q for q in queries)


HOSTILE_PLAN = [
    planning.new_step("generate_report", "report first"),
    planning.new_step("send_email", "contact the bank"),
    planning.new_step("extract_document", "unknown doc", doc_id="NOPE"),
    planning.new_step("draft_complaint", "draft before checking"),
    planning.new_step("search_cbj_guidance", "empty query", query="  "),
    planning.new_step("check_evidence", "check"),
]


def test_validate_plan_enforces_every_invariant():
    case = _case(docs=("DA",))
    plan, changes = planning.validate_plan(case, [dict(s) for s in HOSTILE_PLAN])
    tools = [s["tool"] for s in plan]
    assert "send_email" not in tools
    assert all(s["doc_id"] in ("", "DA") for s in plan)
    assert [s["doc_id"] for s in plan if s["tool"] == "extract_document"] == ["DA"]
    assert tools.index("check_evidence") < tools.index("draft_complaint")
    assert tools.index("extract_document") < tools.index("check_evidence")
    assert tools[-2:] == ["human_approval", "generate_report"] and tools.count("generate_report") == 1
    assert [s["id"] for s in plan] == [f"S{i}" for i in range(1, len(plan) + 1)]
    assert changes  # every repair is reported (shown in the UI's plan event)


def test_make_plan_validates_a_mocked_claude_plan(monkeypatch):
    case = _case(docs=("DA",))
    monkeypatch.setitem(llm._status, "checked", True)
    monkeypatch.setitem(llm._status, "available", True)
    raw = {"rationale": "mock", "steps": [{"tool": s["tool"], "doc_id": s["doc_id"], "query": s["query"],
                                           "reason": s["reason"]} for s in HOSTILE_PLAN]}
    monkeypatch.setattr(llm, "json_call", lambda *a, **k: (raw, {"model": "mock", "provider": "claude"}))
    planning.make_plan(case)
    ev = [e for e in case["events"] if e["type"] == "plan"][-1]
    assert ev["detail"]["engine"] == "claude" and ev["detail"]["validator_changes"]
    assert [s["tool"] for s in case["plan"]][-2:] == ["human_approval", "generate_report"]


# ------------------------------------------------------------------ executor
def test_failing_tool_marks_step_failed_and_agent_continues(monkeypatch):
    case = _case()
    step = planning.new_step("search_cbj_guidance", "x", query="complaint")
    step["id"] = "S1"
    case["plan"] = [step]

    def broken(*a, **k):
        raise RuntimeError("index missing")
    monkeypatch.setattr(executor, "search_cbj_guidance", broken)
    assert executor.run_step(case, step) == executor.CONTINUE
    assert step["status"] == "failed" and "index missing" in step["result"]["error"]
    assert case["events"][-1]["type"] == "error"


def test_human_approval_step_pauses_and_report_step_never_runs_in_the_agent():
    case = _case()
    a, r = planning.new_step("human_approval", "x"), planning.new_step("generate_report", "y")
    a["id"], r["id"] = "S1", "S2"
    case["plan"] = [a, r]
    assert executor.run_step(case, a) == executor.PAUSE
    assert case["status"] == "awaiting_approval" and case["review_hash"]
    assert executor.run_step(case, r) == executor.PAUSE
    assert r["status"] == "pending" and case["report"] is None


# ------------------------------------------------------------------ facts, evidence, route, questions
def test_answers_are_user_provided_and_marked_unverified():
    case = _case("My bank charged the annual card fee twice, JOD 45 each. I want a refund.")
    case["answers"] = {"incident_date": {"status": "provided", "value": "05/03/2026"},
                       "provider_complaint_filed": {"status": "provided", "value": "Yes, at the branch"},
                       "account_reference": {"status": "not_available", "value": ""}}
    case["facts"] = collect_facts(case)
    assert {f["provenance"] for f in case["facts"]} == {"user_provided"}
    # a date inside an answer becomes a dated fact, labelled user_provided (with its answer flag)
    assert any(f["kind"] == "date" and "answers:incident_date" in f["flags"] for f in case["facts"])
    items = {i["id"]: i for i in evaluate_evidence(case, today=date(2026, 12, 14))["items"]}
    assert items["incident_date"]["status"] == "present"
    # an item satisfied ONLY by the user's answer is present but explicitly "not verified"
    assert items["provider_complaint_filed"]["status"] == "present"
    assert "not verified" in items["provider_complaint_filed"]["note_en"]
    assert items["account_reference"]["status"] == "missing"
    assert "not available" in items["account_reference"]["note_en"]


def test_nothing_is_inferred_for_a_bare_description():
    case = _case("Bank fee problem")
    case["facts"] = collect_facts(case)
    case["evidence"] = evaluate_evidence(case, today=date(2026, 12, 14))
    statuses = {i["id"]: i["status"] for i in case["evidence"]["items"]}
    assert statuses["incident_date"] == "missing" and statuses["disputed_amount"] == "missing"
    assert {q["id"] for q in build_questions(case)} >= {"incident_date", "disputed_amount"}


@pytest.mark.parametrize("complained_on,route", [("01/11/2026", "cbj"), ("01/12/2026", "provider_followup")])
def test_route_depends_on_the_30_day_response_period(complained_on, route):
    case = _case("I complained to my bank about a JOD 20 fee and they did not respond")
    case["answers"] = {"provider_complaint_filed": {"status": "provided", "value": f"CMP-2026-0001 on {complained_on}"}}
    case["facts"] = collect_facts(case)
    case["evidence"] = evaluate_evidence(case, today=date(2026, 12, 14))
    a = escalation_assessment(case, today=date(2026, 12, 14))
    assert a["route"] == route and a["basis"]["locator"] == "FAQ Q8"


def test_route_is_provider_first_when_no_complaint_was_filed():
    case = _case()
    case["facts"] = collect_facts(case)
    case["evidence"] = evaluate_evidence(case, today=date(2026, 12, 14))
    assert escalation_assessment(case, today=date(2026, 12, 14))["route"] == "provider"


# ------------------------------------------------------------------ checks and timeline
def _fee(fid, d, amount="45.000 JOD"):
    return {"id": fid, "kind": "fee", "value": "Annual card fee", "normalized": amount, "provenance": "document_extracted",
            "source": "statement.pdf", "page": 1, "snippet": f"{d} | Annual card fee | TRX-1 | JOD 45.000",
            "confidence": "high", "flags": [], "doc_id": "DA", "included": True}


def test_duplicate_charge_detected_and_excluded_facts_ignored():
    case = {"facts": [_fee("F1", "02/03/2026"), _fee("F2", "05/03/2026")]}
    assert [o["type"] for o in consistency_checks(case)] == ["possible_duplicate_charge"]
    case["facts"][1]["included"] = False         # the user excluded one: no duplicate any more
    assert consistency_checks(case) == []


def test_timeline_is_sorted_and_deduplicated():
    f = lambda fid, v, n: {"id": fid, "kind": "date", "value": v, "normalized": n, "provenance": "user_provided",
                           "source": "user_statement", "snippet": f"paid on {v}", "flags": [], "included": True}
    case = {"facts": [f("F1", "20/03/2026", "2026-03-20"), f("F2", "02/03/2026", "2026-03-02"),
                      f("F3", "20/03/2026", "2026-03-20")]}
    assert [e["date"] for e in build_timeline(case)] == ["2026-03-02", "2026-03-20"]


# ------------------------------------------------------------------ drafting
def test_grounding_check_flags_numbers_not_in_the_case():
    case = _case("My bank charged the annual card fee twice, JOD 45 each")
    case["facts"] = collect_facts(case)
    case["evidence"] = evaluate_evidence(case, today=date(2026, 12, 14))
    assert "999.50" in drafting.grounding_check("Please refund JOD 999.50.", case)
    assert drafting.grounding_check("Please refund JOD 45.", case) == []


def test_offline_draft_uses_only_case_facts():
    case = _case("Rawabi Demo Bank charged the annual card fee twice, JOD 45 each")
    case["facts"] = collect_facts(case)
    case["evidence"] = evaluate_evidence(case, today=date(2026, 12, 14))
    case["route"] = escalation_assessment(case, today=date(2026, 12, 14))
    d = drafting.draft_offline(case)
    assert d["engine"] and d["subject"] and d["body"]
    assert d["grounding_warnings"] == []


# ------------------------------------------------------------------ store
def test_store_roundtrip():
    c = store.new_case("test narrative", "en", "t")
    c["answers"]["x"] = {"status": "provided", "value": "عربي"}
    store.save(c)
    assert store.get(c["id"])["answers"]["x"]["value"] == "عربي"
    assert any(x["id"] == c["id"] for x in store.list_cases())
    assert store.delete(c["id"]) and store.get(c["id"]) is None

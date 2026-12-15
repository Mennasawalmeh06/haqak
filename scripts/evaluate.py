"""HAQAK evaluation harness — produces MEASURED results (docs/evaluation_results.json).

Measures:
  1. Planted evidence-gap detection over the 10 synthetic scenarios (target from the proposal: >= 8/10).
  2. Issue-type classification accuracy.
  3. Extraction accuracy (precision / recall of dates, amounts, references vs hand-written ground truth).
  4. Human-approval gate: report generation must be refused before approval, with a stale hash and after edits.
  5. Source traceability: every reference / requirement basis in the case has a title, URL and locator.
  6. Stability: the same scenario run 3 times gives identical evidence statuses.
  7. End-to-end: every scenario reaches awaiting_approval (after answering/skipping questions) and a report
     is generated and verified for each.

Run:  python scripts/evaluate.py            (uses a separate temporary storage folder)
Env:  HAQAK_TODAY=2026-12-14 is set by default so time-based rules are reproducible.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("HAQAK_TODAY", "2026-12-14")
os.environ.setdefault("HAQAK_STORAGE_DIR", tempfile.mkdtemp(prefix="haqak_eval_"))

from fastapi.testclient import TestClient  # noqa: E402

from haqak.agent import llm  # noqa: E402
from haqak.api import app  # noqa: E402
from haqak.tools.extraction import extract_document  # noqa: E402

client = TestClient(app)


def wait(cid: str, timeout: float = 120) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        c = client.get(f"/api/cases/{cid}").json()
        if not c["running"] and c["status"] not in ("running", "draft"):
            return c
        time.sleep(0.25)
    raise TimeoutError(cid)


def gap_status(case: dict, gap: str) -> str | None:
    for it in (case.get("evidence") or {}).get("items", []):
        if it["id"] == gap or it["id"].startswith(gap + ":"):
            return it["status"]
    return None


def run_scenario(s: dict) -> dict:
    t0 = time.time()
    c = wait(client.post(f"/api/demo/scenarios/{s['id']}").json()["id"])
    first_pass = c
    status = gap_status(c, s["planted_gap"])
    detected = status in s["planted_gap_status"]
    # complete the flow: decline every question (we never invent answers), then approve and report
    if c["status"] == "needs_input":
        ans = {q["id"]: {"status": "not_available", "value": ""} for q in c["questions"] if q["id"] != "scope"}
        client.post(f"/api/cases/{c['id']}/answers", json={"answers": ans})
        c = wait(c["id"])
    gate_before = client.post(f"/api/cases/{c['id']}/report").status_code
    stale = client.post(f"/api/cases/{c['id']}/approve", json={"content_hash": "0" * 64, "confirm": True}).status_code
    appr = client.post(f"/api/cases/{c['id']}/approve", json={"content_hash": c["current_hash"], "confirm": True})
    # edit after approval must withdraw it
    edit = client.put(f"/api/cases/{c['id']}/review", json={"body": c["draft"]["body"] + "\n(edited)"}).json()
    gate_after_edit = client.post(f"/api/cases/{c['id']}/report").status_code
    appr2 = client.post(f"/api/cases/{c['id']}/approve", json={"content_hash": edit["current_hash"], "confirm": True})
    rep = client.post(f"/api/cases/{c['id']}/report")
    final = rep.json() if rep.status_code == 200 else {}
    refs = first_pass.get("references", [])
    basis = [i["basis"] for i in (first_pass.get("evidence") or {}).get("items", []) if i.get("basis")]
    traceable = all(r.get("url", "").startswith("https://www.cbj.gov.jo") and r.get("locator") and r.get("title")
                    for r in refs + basis)
    return {
        "id": s["id"], "title": s["title_en"], "language": s["language"],
        "planted_gap": s["planted_gap"], "gap_status_found": status, "gap_detected": detected,
        "expected_issue": s["expected_issue_type"],
        "issue_found": (first_pass.get("understanding") or {}).get("issue_type"),
        "status_after_first_run": first_pass["status"],
        "questions_asked": [q["id"] for q in first_pass.get("questions", [])],
        "evidence_counts": (first_pass.get("evidence") or {}).get("counts"),
        "observations": [o["type"] for o in first_pass.get("observations", [])],
        "route": (first_pass.get("route") or {}).get("route"),
        "tool_calls": sum(1 for e in first_pass["events"] if e["type"] == "tool_call"),
        "plan_steps": len(first_pass.get("plan", [])),
        "replans": sum(1 for e in first_pass["events"] if e["type"] == "plan_revised"),
        "gate": {"report_before_approval": gate_before, "stale_hash_approve": stale,
                 "approve": appr.status_code, "report_after_edit_without_reapproval": gate_after_edit,
                 "reapprove": appr2.status_code, "report": rep.status_code},
        "report_verification": (final.get("report") or {}).get("verification"),
        "references": len(refs), "traceable_sources": traceable,
        "seconds": round(time.time() - t0, 2),
    }


def extraction_accuracy() -> dict:
    gt = json.loads((ROOT / "data/sample_docs/ground_truth.json").read_text(encoding="utf-8"))["documents"]
    out, tot = {}, {"tp": 0, "fp": 0, "fn": 0}
    for name, truth in gt.items():
        res = extract_document(ROOT / "data/sample_docs" / name)
        got = {"dates": {f["normalized"] for f in res["fields"] if f["kind"] == "date" and f["normalized"]},
               "amounts": {f["normalized"].replace(" JOD", "") for f in res["fields"] if f["kind"] == "amount"},
               "references": {f["normalized"] for f in res["fields"] if f["kind"] == "reference"}}
        doc = {"doc_type_correct": res["doc_type"] == truth["doc_type"], "doc_type": res["doc_type"],
               "methods": res["methods"]}
        for k in ("dates", "amounts", "references"):
            exp = set(truth[k])
            tp, fp, fn = len(exp & got[k]), len(got[k] - exp), len(exp - got[k])
            tot["tp"] += tp
            tot["fp"] += fp
            tot["fn"] += fn
            doc[k] = {"tp": tp, "fp": fp, "fn": fn, "false_positives": sorted(got[k] - exp),
                      "missed": sorted(exp - got[k])}
        out[name] = doc
    p = tot["tp"] / max(tot["tp"] + tot["fp"], 1)
    r = tot["tp"] / max(tot["tp"] + tot["fn"], 1)
    return {"per_document": out, "totals": tot, "precision": round(p, 3), "recall": round(r, 3),
            "doc_type_accuracy": f"{sum(d['doc_type_correct'] for d in out.values())}/{len(out)}"}


def stability(sid: str = "S01", runs: int = 3) -> dict:
    snaps = []
    for _ in range(runs):
        c = wait(client.post(f"/api/demo/scenarios/{sid}").json()["id"])
        snaps.append(json.dumps([(i["id"], i["status"]) for i in c["evidence"]["items"]] +
                                sorted(o["type"] for o in c["observations"])))
    return {"scenario": sid, "runs": runs, "identical": len(set(snaps)) == 1}


def main():
    scenarios = json.loads((ROOT / "data/scenarios/scenarios.json").read_text(encoding="utf-8"))["scenarios"]
    t0 = time.time()
    results = [run_scenario(s) for s in scenarios]
    detected = sum(r["gap_detected"] for r in results)
    issue_ok = sum(r["issue_found"] == r["expected_issue"] for r in results)
    gate_ok = all(r["gate"]["report_before_approval"] == 403 and r["gate"]["stale_hash_approve"] == 409
                  and r["gate"]["report_after_edit_without_reapproval"] == 403 and r["gate"]["report"] == 200
                  for r in results)
    summary = {
        "run_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "engine": llm.status()["mode"], "fixed_today": os.environ.get("HAQAK_TODAY"),
        "planted_gaps_detected": f"{detected}/{len(results)}",
        "target_met": detected >= 8,
        "issue_classification": f"{issue_ok}/{len(results)}",
        "approval_gate_enforced_all_cases": gate_ok,
        "reports_generated_and_verified": sum(bool(r["report_verification"] and r["report_verification"]["valid"])
                                              for r in results),
        "all_sources_traceable": all(r["traceable_sources"] for r in results),
        "extraction": extraction_accuracy(),
        "stability": stability(),
        "total_seconds": round(time.time() - t0, 1),
    }
    out = {"summary": summary, "scenarios": results}
    path = ROOT / "docs" / "evaluation_results.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2)[:3000])
    for r in results:
        print(f"{r['id']} gap={r['planted_gap']:<26} found={str(r['gap_status_found']):<10} "
              f"{'OK ' if r['gap_detected'] else 'MISS'} issue={r['issue_found']} (exp {r['expected_issue']}) "
              f"report={r['gate']['report']} {r['seconds']}s")
    print("written:", path)


if __name__ == "__main__":
    main()

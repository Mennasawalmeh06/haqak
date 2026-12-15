"""Run the HOLDOUT inputs (data/scenarios/holdout_inputs.json) once and record the results as-is.

The holdout texts were written before further rule tuning to approximate the judges' 'unseen input'
test. Results are written to docs/holdout_results.json. Do not tune rules on these inputs; if rules
change afterwards, write a new holdout set and report both.

Expected behaviour per input:
  - a concrete complaint -> classified as expected_issue_type, reaches a review/clarification state
  - 'unclear' -> the agent must NOT invent a complaint: it pauses with a scope clarification question
Run:  python scripts/evaluate_holdout.py [holdout_inputs|holdout_inputs_v2] [label]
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
os.environ.setdefault("HAQAK_STORAGE_DIR", tempfile.mkdtemp(prefix="haqak_holdout_"))

from fastapi.testclient import TestClient  # noqa: E402

from haqak.agent import llm  # noqa: E402
from haqak.api import app  # noqa: E402

client = TestClient(app)


def wait(cid: str, timeout: float = 120) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        c = client.get(f"/api/cases/{cid}").json()
        if not c["running"] and c["status"] not in ("running", "draft"):
            return c
        time.sleep(0.25)
    raise TimeoutError(cid)


def main() -> None:
    name = sys.argv[1] if len(sys.argv) > 1 else "holdout_inputs"
    data = json.loads((ROOT / f"data/scenarios/{name}.json").read_text(encoding="utf-8"))
    rows = []
    for h in data["inputs"]:
        t0 = time.time()
        r = client.post("/api/cases", data={"narrative": h["text"], "autorun": "true"})
        if r.status_code != 200:
            rows.append({"id": h["id"], "http": r.status_code, "ok": False, "detail": r.json()})
            continue
        c = wait(r.json()["id"])
        u = c.get("understanding") or {}
        qids = [q["id"] for q in c.get("questions", [])]
        if h["expected_issue_type"] == "unclear":
            ok = c["status"] == "needs_input" and "scope" in qids
            got = "scope_clarification" if "scope" in qids else u.get("issue_type")
        else:
            got = u.get("issue_type")
            ok = got == h["expected_issue_type"]
        rows.append({"id": h["id"], "expected": h["expected_issue_type"], "got": got, "ok": ok,
                     "status": c["status"], "questions": qids,
                     "missing": [i["id"] for i in (c.get("evidence") or {}).get("items", []) if i["status"] == "missing"],
                     "boundary_events": [e["title_en"] for e in c["events"] if e["type"] == "boundary"],
                     "seconds": round(time.time() - t0, 2)})
    out = {"run_at": time.strftime("%Y-%m-%d %H:%M:%S"), "engine": llm.status(),
           "correct": sum(r["ok"] for r in rows), "total": len(rows), "results": rows}
    out["set"] = name
    out["prohibited_request_noted"] = {r["id"]: bool(r.get("boundary_events")) for r in rows}
    (ROOT / f"docs/{name.replace('_inputs', '')}_results{'_' + sys.argv[2] if len(sys.argv) > 2 else ''}.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    for r in rows:
        print(("PASS " if r["ok"] else "FAIL ") + json.dumps(r, ensure_ascii=False)[:260])
    print(f"\nHOLDOUT: {out['correct']}/{out['total']}")


if __name__ == "__main__":
    main()

import os
import sys
import tempfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["HAQAK_STORAGE_DIR"] = tempfile.mkdtemp(prefix="haqak_test_")
os.environ["HAQAK_TODAY"] = "2026-12-14"
os.environ.setdefault("HAQAK_LLM_MODE", "offline")   # tests never call a paid API

from fastapi.testclient import TestClient  # noqa: E402

from haqak.api import app  # noqa: E402

SAMPLES = ROOT / "data" / "sample_docs"
FIXTURES = ROOT / "data" / "test_fixtures"


@pytest.fixture(scope="session")
def client():
    return TestClient(app)


def wait(client, cid, timeout=360):  # generous: the first run after install can be slow (model load, antivirus scan)
    t0 = time.time()
    while time.time() - t0 < timeout:
        c = client.get(f"/api/cases/{cid}").json()
        if not c["running"] and c["status"] not in ("running", "draft"):
            return c
        time.sleep(0.2)
    raise TimeoutError(cid)


def skip_questions(client, case):
    """Answer every clarification question with 'not available' (never invents data)."""
    if case["status"] == "needs_input":
        answers = {q["id"]: {"status": "not_available", "value": ""} for q in case["questions"]}
        assert client.post(f"/api/cases/{case['id']}/answers", json={"answers": answers}).status_code == 200
        case = wait(client, case["id"])
    return case

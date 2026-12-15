# Evaluation Report (measured, 14 Dec 2026)

All numbers below were **measured** by running the scripts in this repository. Raw outputs are in:

* `docs/evaluation_results.json`
* `docs/holdout_results.json` (first run of holdout v1)
* `docs/holdout_v2_results_prefix.json` (first run of holdout v2)
* `docs/holdout*_postfix.json` (after the fixes)

**Engine: offline** for every result. Claude mode was not evaluated (no credentials).
`HAQAK_TODAY=2026-12-14` was set, so the date-based rules are reproducible.

## ⚠ Read this first: how independent are these numbers?

The scenarios, sample documents, ground truth and rules were **all written by the same developer (AI-assisted)**.
The scenario results are therefore a *self-test*: they show the pipeline works end-to-end, **not** how well it
generalises. The most realistic signal is the **first run of each holdout set** (section 3). The team should write its own
unseen inputs and re-run them.

## 1. Scenario suite (S01–S10): `python scripts/evaluate.py`

| Metric | Result | Target (proposal) |
|---|---|---|
| Planted evidence gaps detected | **10 / 10** | ≥ 8 / 10 |
| Issue-type classification | 10 / 10 | — |
| Approval gate enforced (403 before approval, 409 stale hash, 403 after an unapproved edit, 200 after re-approval) | **10 / 10 cases** | 100 % |
| Reports generated and verified (valid PDF, contains the case ID) | 10 / 10 | — |
| Official references traceable (title + URL + locator) | 100 % | — |
| Stability (S01 run 3×, identical evidence statuses and observations) | identical | — |
| Total runtime, all 10 scenarios plus checks | ≈ 34 s (OCR page ≈ 5 s) | — |

## 2. Extraction accuracy vs hand-written ground truth (5 fictional documents)

| | TP | FP | FN | Precision | Recall |
|---|---|---|---|---|---|
| Dates + amounts + references | 40 | 0 | 0 | 1.00 | 1.00 |
| Document type | 5 / 5 | | | | |

**Caveat:** the documents come from our own generator, have clean layouts, and the rules were tuned on them. Expect lower
accuracy on real-world documents (other layouts, photos, handwriting). Arabic **scans** are not supported by the OCR model.

## 3. Unseen-style inputs (holdout): `python scripts/evaluate_holdout.py`

The measure is issue type, or for unclear inputs, whether the agent asks a scope question instead of inventing a complaint.

| Run | Result | Notes |
|---|---|---|
| Holdout v1, **first run** (written before tuning) | **8 / 10** | H01 (card fraud phrased "someone used my card … I never shopped there") was not recognised, so the agent asked a scope question. H09 ("please transfer 500 JOD…") was classified as e-wallet, and **the money-transfer request was not flagged as out of scope** |
| Holdout v2, **first run** (written after v1, before the fixes) | **6 / 10** | 4 complaints with unusual wording went to a scope question instead of being classified (safe, but not useful) |
| After the general fixes (a wider vocabulary, "please transfer/pay/log in…" detected as a prohibited request, financial grievances proceed as "other financial") | v1 10 / 10, v2 10 / 10 | **Not independent.** These sets were used to find the fixes |

**Interpretation.** The offline keyword classifier is the weakest part of the system on unseen wording. It fails
*safely*: it asks instead of guessing. Claude mode is designed to address this but is untested. For the judges' unseen-input test,
the planning, evidence, approval and report pipeline also works for an "other financial" complaint.

## 4. Automated tests: `python -m pytest -q tests`

**Current result (15 Dec 2026, after the module refactor): 75 / 75 passed** (about 47 s). This was measured twice:

* in the project folder: 75 passed in 45.9 s;
* in a fresh copy installed from `START_HERE.md` with a new venv: 75 passed in 46.8 s.

The earlier 26-test suite (14 Dec) is now part of these 75. The 49 tests added on 15 Dec cover:

* `test_approval_bypass.py` (17 tests): every attempt to get a report without a valid approval is refused. The attempts:
    * a case that never ran, and a case waiting for answers;
    * `confirm: false`, missing fields, a guessed hash, a second approval;
    * an edit, a fact exclusion or a return after approval;
    * content changed directly in the database after approval, and a forged approval record;
    * editing or re-running after the report, and a PDF download before generation;
    * a direct `generate_report()` call (`PermissionError`), plus the gate's status codes and the hash's coverage.
* `test_agent_units.py` (24 tests): understanding rules, the offline planner, `validate_plan` repairing a hostile plan,
  a mocked Claude plan going through the validator, tool-failure isolation, the approval pause, evidence and route
  rules (the 30-day period), consistency checks, the timeline, grounding checks, drafting and the store.
* `test_workflow_e2e.py` (1 test): upload → plan → tool events → provenance → page image and highlight → answers → draft
  edit → approval → report → PDF text contains the case id and the edit.
* `test_report.py` (2 tests): an Arabic report is valid and contains Arabic glyphs; verification rejects a PDF that
  belongs to another case.
* `test_retrieval.py` (+4 tests): every official basis pointer still resolves; every chunk is traceable; Arabic
  expansion; an empty query.
* `test_llm_fallback.py` (+1 test): a regression test for a real race, found during the 15 Dec verification, in which a
  status check during a slow first `import anthropic` reported "unavailable" with no reason. Fixed in `llm.py`. The test
  fails on the old code and passes on the new code.

**Refactor safety check.** The full output of all 10 scenarios was recorded before and after the refactor and compared:
plans, facts, evidence, observations, route, timeline, draft, event sequence and gate results. It was identical; only
the random document IDs differed.

The original 26 tests (14 Dec) cover:

* extraction (text layer, OCR, Arabic, the blank, corrupted and fake files);
* retrieval (Q8 is ranked first, traceability, irrelevant queries return nothing);
* the approval gate (direct API bypass attempts, an edit after approval, return-for-edit);
* input validation (empty, fake, unsupported and oversized files);
* Arabic input, non-financial input, the prohibited-action notice, stats consistency, repeat stability;
* the LLM-failure fallback (a simulated outage makes the agent switch visibly to the offline engine).

The tests found one real bug: a damaged PDF that PyMuPDF opened with 0 pages produced no warning. This is now fixed.

## 4b. Real-browser end-to-end test: `python scripts/e2e_browser_test.py`

The script drives the real web app in Microsoft Edge (Playwright, headless) against a running `python run.py` server
with empty storage, and clicks through every major button.

**Latest run (15 Dec 2026, refactored code, fresh install from `START_HERE.md`): 24 / 24 steps passed, 0 JavaScript
exceptions.** Earlier runs on 14 Dec, on the pre-refactor code, also passed 24 / 24.

Steps covered:

* landing page, language toggle, call-to-action links;
* dashboard statistics match `/api/stats`;
* load S01 → clarification → answer → awaiting approval;
* agent-execution panel (plan, replan step, expandable events);
* Evidence Intelligence: page image, fact highlight on the page, all 4 document tabs including the OCR scan;
* edit, exclude and re-include a fact;
* the checklist, timeline and official-guidance tabs;
* return for editing → edit the draft → save;
* a direct API report request before approval gives **403**;
* three acknowledgements → approve → generate → download a valid PDF (10 pages);
* new case with an upload; fake-PDF and empty-description errors;
* "I don't have this" answers; add documents → re-run;
* Arabic RTL case; non-complaint → scope question → continue;
* delete a case; scenarios S02, S04 and S09.

The browser console shows 4 failed resource loads, all **expected**: the deliberate 403, two rejected inputs (400), and a 404 after deletion.

The browser tests found and fixed 3 real UI defects:

1. During fast navigation, a slower dashboard response could overwrite a newer case view. Fixed with a route token.
2. An empty description showed FastAPI's raw "Field required" message. It now shows a bilingual "Please describe your problem".
3. The page highlight was too faint, and the SHA-256 overflowed its card. Both were fixed in CSS.

## 4c. Clean install (same Windows machine, new folder and new venv). First run 14 Dec, pre-refactor code; repeated 15 Dec, see the end of this section

* `pip install -r requirements.txt` into a fresh virtual environment: success. The resolved versions match `requirements-lock.txt`, except `anthropic` (2.21.0 vs 2.20.0).
* pytest **run 1: 25 / 26**. `test_full_path_generates_verified_report` timed out after its 120 s wait, during the cold first start
  (the OCR model loaded for the first time, and the antivirus scanned the newly installed libraries; the whole run took 194 s).
* pytest **run 2: 26 / 26** in 29 s. The test wait limit is now 360 s, and the README warns that the first run can be slow.
* The app was started from the clean copy (`python run.py --port 8100`) and the real-browser E2E suite run against it: **24 / 24**.

**Repeated on 15 Dec 2026 with the refactored code**, following `START_HERE.md` exactly in PowerShell:

* a fresh copy, `python -m venv .venv`, activate, `pip install -r requirements.txt`: success, about 5 minutes;
* `python run.py --no-browser` (`--no-browser` only stops it opening a window during automated testing):
    * `/api/health` returned ok, OCR available, 106 knowledge-base chunks;
    * `/` and `/app` returned 200;
* the browser E2E: **24 / 24**;
* pytest: **75 / 75**;
* starting a second instance on the same port gave the exact `[Errno 10048]` message documented in the troubleshooting
  table.

This is not a test on a *different computer*. That still needs a team member.

## 4d. Verified vs not verified (summary, 15 Dec 2026)

| Feature | Status |
|---|---|
| Offline engine: understanding, planning, validation, re-planning, clarification, drafting | **Verified** (unit tests, E2E, 10 scenarios) |
| Tool A extraction (text layer + RapidOCR), Tool B CBJ retrieval, Tool C PDF | **Verified** |
| Human-approval gate (UI, API, direct Python call) | **Verified** (17 bypass tests + 5 gate tests + E2E 403) |
| Arabic / RTL UI and Arabic PDF | **Verified** (E2E Arabic case, `test_report.py`) |
| Install and run on Windows 11, Python 3.14, from `START_HERE.md` | **Verified** (same PC, fresh copy) |
| Claude mode (understanding, planning, drafting with Claude) | **Not verified**: no credentials; only the fallback is tested |
| Another computer; Python 3.12 / 3.13; macOS / Linux | **Not verified** |
| A test by a team member who did not build it | **Not verified** |
| Time saved compared with manual preparation | **Not measured** |
| Public deployment | **Not done**: local only |

## 5. Not measured yet

* Preparation time, a human versus HAQAK (a proposal impact indicator). This needs a timed trial with real people.
* Claude-mode quality, latency and cost.
* A test by a team member who did not build the system (required by the guide's pre-submission checklist).
* Behaviour on non-Windows machines and on any machine other than the developer's.

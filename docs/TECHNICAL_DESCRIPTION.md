# HAQAK — Technical Description (max. 2 pages)

**Project:** HAQAK · حقك, Financial Rights Agent · **Track:** Finance & Microfinance · **Status date:** 14 Dec 2026

## 1. Architecture

```
Browser (landing + SPA, Arabic RTL / English)  ──REST/JSON──►  FastAPI backend (haqak/api/)   
                                                                 │  approval gate · validation · SQLite case store
                                                                 ▼
                                         Agent engine (haqak/agent/, background thread)        
     understand goal ─► make plan ─► validate plan ─► execute tool steps ─► observe ─► (replan) ─►
     check evidence ─► timeline ─► pause for clarification ─► draft ─► STOP: human approval ─► report
         │ LLM: Claude (optional)          │ Tool A extract_document   │ Tool B search_cbj_guidance │ Tool C generate_report
         └ offline rules fallback          └ PyMuPDF + RapidOCR         └ TF-IDF over CBJ sources    └ ReportLab + PyMuPDF verify
```

Every step writes a timestamped event (type, tool, input summary, result, duration). The UI shows these events
and the live plan as they happen, so nothing is simulated.

## 2. Agent behaviour (autonomy)

* **Goal → plan.** The plan depends on the case. It has one extraction step per uploaded file, retrieval queries chosen
  for the detected issue type, and optional steps. With Claude, the model writes the plan as JSON. Offline, rules write it.

* **Plan validation.** Code drops unknown tools and documents, adds missing mandatory steps, and always appends
  `human_approval` before `generate_report`. Each change is logged as `validator`.

* **Observation-driven replanning.** For example, if extraction finds a *provider response letter*, the agent adds an
  escalation-conditions search (`replan` in the log).

* **Clarification.** The agent asks only about missing or uncertain items. "I don't have this" is recorded as such
  and never invented.

* **Boundaries.** Requests to move money, log in, or submit for the user are noted as out of scope and never performed.

## 3. External tools and their roles

| Tool | Implementation | Role | Verifiable output |
|---|---|---|---|
| A · `extract_document` | PyMuPDF text layer; RapidOCR (ONNX) for scanned pages and images | Dates, amounts, fees, references, clauses with page, snippet and confidence; document type; warnings for unreadable files | Facts with page locations; highlight-on-page in the UI |
| B · `search_cbj_guidance` | scikit-learn TF-IDF (1–2-grams), cosine similarity; Arabic→English glossary expansion | Retrieves passages from 106 chunks of 6 official CBJ publications | Each hit carries title, URL, locator (e.g. *FAQ Q8*, *p. 9*) and the verbatim text |
| C · `generate_report` | ReportLab (Arabic shaping via arabic-reshaper + python-bidi); PyMuPDF re-opens the file to verify it | Bilingual complaint-preparation PDF | A PDF file outside the chat (download); SHA-256, page count, case ID check |
| LLM (optional) | Claude via the official `anthropic` SDK, structured JSON outputs | Goal understanding, planning, drafting | Model, request ID and token usage logged per call |

Tool A uses local libraries, Tool B a local index of official documents, and Tool C a PDF library. These are the
techniques named in the approved proposal (PyMuPDF + OCR, retrieval over curated CBJ documents, ReportLab).
None of them returns hard-coded results: the outputs depend on the uploaded files and the query.

## 4. LLM choice and why

* **Claude Opus 5.5** (`claude-opus-5-5`, configurable with `HAQAK_MODEL`). Reasons: it is strong at bilingual Arabic/English understanding,
  its structured JSON outputs let code validate the plan and draft, and a server-side refusal fallback is available.

* **The offline engine is a first-class path.** The workflow is the same with transparent rules and a template. It
  keeps the demo and the judges' runs working without keys, internet or cost.

* **Grounding check.** Any number or reference in a draft that is not among the case facts is flagged for the reviewer.
* **Honesty note.** Claude mode is implemented but was **not tested end-to-end** (no credentials during development).
  The measured results in `EVALUATION_REPORT.md` all come from the offline engine.

## 5. Human approval point

* **Where.** After drafting, the agent sets the status to `awaiting_approval` and stops. The `generate_report` tool is never run by
  the agent itself.

* **What the reviewer sees.**
    * The extracted facts with provenance (official / user / document / system interpretation), page and confidence.
    * Missing and uncertain evidence, and system observations.
    * The official references with quotes.
    * The timeline and the editable draft.
    * The content fingerprint.
* **Enforced by the backend, not the UI.**
    * `POST /approve` requires `confirm=true` and the SHA-256 hash of the exact content reviewed (draft, facts, evidence,
    references, answers).
    * `POST /report` returns **403** without approval and **409** if the content changed after approval.
    * Any edit withdraws the approval.
    * Tests cover direct API bypass attempts.

## 6. Done / not done (honest status)

**Done and tested.**

* The full path: input → extraction (text and OCR) → retrieval → evidence check → clarification → draft → approval → verified PDF.
* Arabic and English UI and reports.
* Ten scenarios.
* Approval gate.
* Error handling for fake, corrupted, oversized and unsupported files.
* 26 automated tests, plus a 24-step real-browser end-to-end test (all pass).

**Not done or limited.**

* Claude mode is untested.
* OCR reads Latin script only: Arabic **scans** are not supported (Arabic text-layer PDFs are).
* The knowledge base is English-only (Arabic CBJ pages were not reachable) and is a dated snapshot.
* Instructions No. 56/2012 are not included (the official link was dead).
* Not deployed: it runs locally.
* The evaluation was written by the builders themselves (see the caveats).
* No user accounts or authentication: this is a single-user local prototype.

## 7. Estimated monthly cost (estimate, not a quotation)

| Item | USD / month |
|---|---|
| Offline engine, local run | 0 |
| Claude Opus 5.5 (≈3 calls per case; ~6k input + ~3k output tokens; at $4 / $20 per MTok ≈ **$0.08–0.15 per case**). 100 cases/month | ≈ 8–15 |
| Optional small VPS for a hosted pilot | 0–5 |
| **Total** | **≈ $0–20**, in line with the proposal's $5–20 |

The tokens per case are an **estimate**. They were not measured, because Claude mode was not run.

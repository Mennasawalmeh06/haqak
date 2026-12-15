# HAQAK — Architecture

This document describes the code as it is (refactored 15 Dec 2026). Every box and arrow below maps to a real
module or function; the names are given so you can open the file and check. Diagrams use Mermaid (GitHub,
VS Code with a Mermaid extension, and most Markdown viewers render them). Each one is followed by a short
plain-text explanation.

Contents:

1. Components and module map
2. The case record (the main data structure)
3. Request flow (what happens when the user clicks)
4. Agent decisions
5. Tool calls
6. Data flow and provenance
7. Approval enforcement
8. PDF generation
9. Concurrency, storage and configuration
10. What is real and what is not

---

## 1. Components and module map

```mermaid
flowchart LR
    subgraph Browser["Browser (web/)"]
        LP[index.html<br/>landing page]
        SPA[app.html + js/app.js<br/>single-page app]
        I18N[js/i18n.js<br/>AR / EN strings]
    end
    subgraph API["FastAPI (haqak/api/)"]
        RS[routes_system<br/>health, stats, kb]
        RC[routes_cases<br/>create, run, answers]
        RR[routes_review<br/>review, approve, report]
        RD[routes_documents<br/>page image, find]
        RM[routes_demo<br/>scenarios]
    end
    subgraph Agent["Agent (haqak/agent/)"]
        ENG[engine.py<br/>run / resume / threads]
        UND[understanding.py]
        PLN[planning.py]
        EXE[executor.py]
        EVI[facts · evidence · checks<br/>timeline · requirements]
        DRF[drafting.py]
        LLM[llm.py<br/>Claude client]
        EVT[events.py]
    end
    subgraph Tools["Tools (haqak/tools/)"]
        EXT[extraction.py<br/>Tool A]
        RET[retrieval.py<br/>Tool B]
        REP[report.py<br/>Tool C]
        KB[knowledge_base.py<br/>KB builder]
    end
    APR[approval.py<br/>THE GATE]
    STORE[(store.py<br/>SQLite)]
    FILES[(storage/<br/>uploads, reports)]
    DATA[(data/kb<br/>official CBJ text)]
    CLAUDE{{Claude API<br/>optional}}

    SPA -- REST/JSON --> API
    RC --> ENG
    RR --> APR
    APR --> REP
    ENG --> UND & PLN & EXE
    EXE --> EXT & RET & EVI & DRF
    UND & PLN & DRF --> LLM --> CLAUDE
    EXE --> EVT --> STORE
    API --> STORE
    EXT --> FILES
    REP --> FILES
    RET --> DATA
    KB --> DATA
```

| Layer | Module | Responsibility |
|---|---|---|
| Web | `web/js/app.js` | Router, views, polling, rendering of the real case JSON |
| API | `haqak/api/app.py` | Creates the FastAPI app, includes the routers, generic 500 handler, static files |
| API | `haqak/api/common.py` | Bilingual errors `err()`, `case_or_404`, `public()` (case JSON for the UI), upload validation |
| API | `haqak/api/routes_*.py` | Thin HTTP handlers, one module per area |
| Gate | `haqak/approval.py` | `content_hash`, review edits, return, approve, gated `produce_report` |
| Agent | `haqak/agent/engine.py` | Lifecycle: `run_agent`, `resume_agent`, one background thread per case |
| Agent | `haqak/agent/understanding.py` | Goal understanding (Claude or offline rules), `ISSUE_TYPES` |
| Agent | `haqak/agent/planning.py` | `TOOLS`, `plan_offline`, `plan_with_claude`, `validate_plan`, `make_plan` |
| Agent | `haqak/agent/executor.py` | `run_step`: one handler per tool |
| Agent | `haqak/agent/facts.py` | Facts with provenance |
| Agent | `haqak/agent/requirements.py` | Requirement table with official CBJ basis |
| Agent | `haqak/agent/evidence.py` | Checklist, complaint route, clarification questions |
| Agent | `haqak/agent/checks.py`, `timeline.py` | Consistency observations, chronological timeline |
| Agent | `haqak/agent/drafting.py` | Fact sheet, offline/Claude draft, grounding check |
| Agent | `haqak/agent/llm.py` | Claude client: structured JSON, typed `LLMError` |
| Agent | `haqak/agent/events.py` | `emit()`: the event log |
| Tools | `haqak/tools/extraction.py` | PDF text layer + RapidOCR, field extraction |
| Tools | `haqak/tools/retrieval.py` | TF-IDF search over official CBJ chunks |
| Tools | `haqak/tools/report.py` | ReportLab PDF, Arabic shaping, verification |
| Tools | `haqak/tools/knowledge_base.py` | Builds `data/kb/chunks.json` from source snapshots |
| Core | `haqak/store.py` | SQLite case store, one JSON document per case |
| Core | `haqak/config.py` | Paths, environment variables, `.env` loading, `today()` |

Dependency rule: `api → approval / agent → tools → config/store`. Tools never import the API. `report.py`
imports nothing from the agent at module level (one local import of `ISSUE_TYPES` for labels).

---

## 2. The case record

Everything about a case is one JSON document in SQLite (`store.new_case` creates it). The UI receives it through
`api.common.public()`, which removes server file paths and adds two live fields: `running` and `current_hash`.

| Key | Written by | Content |
|---|---|---|
| `id`, `title`, `narrative`, `language`, `demo_data` | API (create) | `HQ-YYMMDD-XXXXX`; `language` is `ar` or `en` |
| `status` | engine, approval | The lifecycle state (section 7) |
| `documents[]` | API (upload) | `{id, filename, path, size, ext, sha256, extraction}` |
| `documents[].extraction` | Tool A | `{doc_type, pages[], fields[], warnings[], methods, field_counts, page_count}` |
| `understanding` | understanding | `{is_complaint_preparation, issue_type, institution_type, institution_name, desired_outcomes, prior_complaint_to_provider, provider_responded, requests_prohibited_action, engine, …}` |
| `plan[]` | planning, executor | Steps `{id, tool, doc_id, query, reason, reason_ar, status, origin, result}` |
| `events[]` | `events.emit` | `{seq, ts, type, title_en, title_ar, detail, status, duration_ms}` |
| `retrievals[]`, `references[]` | Tool B | Raw search results; deduplicated official passages with `provenance: official_source` |
| `facts[]` | facts | `{id, kind, value, normalized, provenance, source, page, snippet, confidence, flags, doc_id, included, edited}` |
| `evidence` | evidence | `{items[], counts{present, missing, uncertain}}`; an item is `{id, status, evidence[], note_en/ar, basis, basis_type, question_en/ar}` |
| `observations[]` | checks | `{type, severity, en, ar, facts[]}`, always AI interpretation |
| `route` | evidence | `{route: provider \| provider_followup \| cbj, en, ar, basis, complaint_date}` |
| `timeline[]` | timeline | `{date, description, provenance, source, page, fact_id}` |
| `questions[]`, `answers{}` | evidence, API | Answers are `{status: provided \| not_available, value}` |
| `draft` | drafting, review | `{subject, body, engine, grounding_warnings, edited_by_user?}` |
| `review_hash`, `approval` | executor, approval | `approval = {approved_at, content_hash, statement}` |
| `report` | approval → Tool C | `{path, filename, sha256, generated_at, verification{is_pdf, pages, contains_case_id, size_bytes, valid}}` |

Event `type` values: `phase`, `llm_call`, `fallback`, `boundary`, `plan`, `plan_revised`, `tool_call`, `tool_result`,
`pause`, `user_input`, `review_edit`, `approval`, `gate`, `error`.

---

## 3. Request flow

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant B as Browser (app.js)
    participant A as API (routes_cases)
    participant E as engine (thread)
    participant T as executor + tools
    participant S as SQLite store

    U->>B: describe problem, attach PDFs, "Start agent"
    B->>A: POST /api/cases (multipart)
    A->>A: validate narrative, extension, size, magic bytes
    A->>S: new_case + documents
    A->>E: start_background(run_agent, id)
    A-->>B: 200 case JSON (status draft)
    B->>B: location.hash = #/case/<id>
    loop every 900 ms while the case view is open
        B->>A: GET /api/cases/<id>
        A->>S: get
        A-->>B: case JSON (+ running, current_hash)
        B->>B: re-render only if status|events|running|updated_at changed
    end
    E->>T: understand → plan → run_step × N
    T->>S: save after every step and event
    E-->>S: status needs_input (questions) or awaiting_approval
    U->>B: answer / "I don't have this"
    B->>A: POST /api/cases/<id>/answers
    A->>E: start_background(resume_agent, id)
    E->>T: re-run check_evidence → timeline → clarification → draft → human_approval
    U->>B: review, edit, tick 3 confirmations, Approve
    B->>A: POST /approve {content_hash: current_hash, confirm: true}
    U->>B: Generate report
    B->>A: POST /report → approval.produce_report → Tool C
    B->>A: GET /report.pdf
```

How it works:

* The API never waits for the agent. The agent runs in a daemon thread (`engine.start_background`), and the UI polls.
* All progress shown in the UI (plan, live events, counters) comes from `case.events` and `case.plan`, which the
  thread writes to SQLite after each step. Nothing is animated on a timer.
* `S.routeTok` in `app.js` discards the result of an older, slower navigation, so it cannot overwrite a newer view.

---

## 4. Agent decisions

```mermaid
flowchart TD
    START([run_agent]) --> RESET[reset plan/facts/draft/approval/report<br/>clear document extractions]
    RESET --> U{Claude available?}
    U -- yes --> UC[understand with Claude<br/>structured JSON]
    UC -- LLMError --> FB1[event: fallback] --> UO
    U -- no --> UO[understand_offline<br/>keyword rules]
    UC --> PA
    UO --> PA{requests_prohibited_action?}
    PA -- yes --> BND[event: boundary<br/>HAQAK will not do it] --> SC
    PA -- no --> SC{is_complaint_preparation?}
    SC -- no --> SCOPE([PAUSE needs_input<br/>single 'scope' question])
    SC -- yes --> P{Claude available?}
    P -- yes --> PC[plan_with_claude] -- LLMError --> FB2[event: fallback] --> PO
    P -- no --> PO[plan_offline]
    PC --> V[validate_plan<br/>repair + reorder + append approval/report]
    PO --> V
    V --> X[execute pending steps in order]
    X --> X1[extract_document per file]
    X1 -- doc_type = provider_response --> RP[REPLAN: insert escalation search<br/>event plan_revised]
    X1 -- unreadable --> RW[event plan_revised: ask for clearer copy]
    X1 --> X2[search_cbj_guidance per query]
    RP --> X2
    X2 --> X3[check_evidence → build_timeline]
    X3 --> Q{questions and not clarification_done?}
    Q -- yes --> ASK([PAUSE needs_input])
    ASK -- answers --> RES[resume_agent: clarification_done = true<br/>re-run check → timeline → clarification → draft]
    RES --> X3
    Q -- no --> D{Claude available?}
    D -- yes --> DC[draft_with_claude] -- LLMError --> FB3[event: fallback] --> DO
    D -- no --> DO[draft_offline template]
    DC --> HA
    DO --> HA([PAUSE awaiting_approval<br/>review_hash = content_hash])
    HA -. never automatic .-> GR[generate_report step stays pending<br/>only approval.produce_report runs it]
```

The decisions that matter:

* **Understanding.** `understanding.understand()` tries Claude first. Any `LLMError` produces a visible `fallback` event, then
  `understand_offline` runs. Both return the same dictionary shape.
* **Boundary.** A request to transfer money, log in, pay or submit is logged as a `boundary` event and is never performed.
  The words of that request are removed before issue scoring.
* **Scope.** A non-financial message (e.g. "what is the weather tomorrow") stops with one `scope` question; no plan is made.
* **Plan validation.** `planning.validate_plan()` applies the same rules to a Claude plan and to the offline plan:
    * drop unknown tools, unknown documents and empty queries;
    * add an extraction for every uploaded document;
    * guarantee at least one official-procedure search and the check, timeline, clarification and draft steps;
    * sort so that extraction comes before retrieval, then the evidence check, then the draft;
    * always end with `human_approval` and then `generate_report`, once each;
    * report every change in the `plan` event (`validator_changes`).
* **Re-planning.** In `executor._extract_document`, an uploaded provider response adds an escalation search right after the
  last search step (`origin: replan`).
* **Clarification.** Questions come only from `missing` or `uncertain` checklist items that were not already answered. They
  are asked once per run; after the answers, `resume_agent` re-checks the evidence with the new information.

---

## 5. Tool calls

```mermaid
sequenceDiagram
    participant E as engine._execute_pending
    participant X as executor.run_step
    participant H as HANDLERS[tool]
    participant T as real module
    participant L as events.emit → store

    E->>X: step (status pending)
    X->>L: step.status = running (saved)
    X->>H: handler(case, step, t0)
    H->>L: tool_call event {tool, args}
    H->>T: e.g. extract_document(path) / search_cbj_guidance(query)
    T-->>H: result dict
    H->>H: write into case (extraction, references, facts, …) and step.result
    H->>L: tool_result event {tool, summary, duration_ms}
    alt handler returns PAUSE
        X-->>E: PAUSE (status needs_input / awaiting_approval)
    else exception
        X->>L: step.status = failed + error event (trace)
        X-->>E: CONTINUE (the agent keeps going)
    else
        X->>L: step.status = done (saved)
        X-->>E: CONTINUE
    end
```

| Tool (`planning.TOOLS`) | Handler (`executor.py`) | Real call | Writes |
|---|---|---|---|
| `extract_document` | `_extract_document` | `tools.extraction.extract_document` | `documents[].extraction` |
| `search_cbj_guidance` | `_search_cbj_guidance` | `tools.retrieval.search_cbj_guidance(query, k=3)` | `retrievals`, `references` |
| `check_evidence` | `_check_evidence` | `collect_facts`, `evaluate_evidence`, `escalation_assessment`, `consistency_checks` | `facts`, `evidence`, `route`, `observations` |
| `build_timeline` | `_build_timeline` | `timeline.build_timeline` | `timeline` |
| `request_clarification` | `_request_clarification` | `evidence.build_questions` | `questions`; may PAUSE |
| `draft_complaint` | `_draft_complaint` | `drafting.draft_with_claude` or `draft_offline` | `draft` |
| `human_approval` | `_human_approval` | none: always PAUSES | `status`, `review_hash` |
| `generate_report` | `_generate_report` | none: returns PAUSE, stays pending | none (see section 8) |

---

## 6. Data flow and provenance

```mermaid
flowchart LR
    N[narrative<br/>user_provided] --> F
    ANS[answers<br/>user_provided] --> F
    PDF[uploaded PDF / image] --> EX[extraction<br/>text layer or OCR] --> FLD[fields with page,<br/>snippet, confidence, flags] --> F[facts.collect_facts<br/>F1..Fn + provenance]
    KBD[(data/kb/chunks.json<br/>official CBJ)] --> RT[retrieval] --> REF[references<br/>official_source]
    KBD --> REQ[requirements.REQUIREMENTS<br/>basis pointers]
    F --> EV[evidence.evaluate_evidence<br/>present / missing / uncertain]
    REQ --> EV
    F --> CK[checks.consistency_checks<br/>ai_interpretation]
    F --> TL[timeline.build_timeline]
    EV --> RTE[escalation_assessment<br/>route + FAQ Q8 basis]
    EV --> QS[build_questions]
    EV & F & RTE & REF --> FS[drafting.fact_sheet] --> DR[draft + grounding_check]
    DR & F & EV & REF & ANS --> H[approval.content_hash]
    H --> AP[approval] --> PDFR[PDF report]
```

The four provenance labels are attached at the source and carried into the UI and the PDF:

| Label | Meaning | Set in |
|---|---|---|
| `official_source` | quoted from an official CBJ document | `executor._search_cbj_guidance`, `requirements.official` |
| `user_provided` | stated by the user; not verified | `facts.collect_facts` (narrative, answers) |
| `document_extracted` | found in an uploaded file, with page | `facts.collect_facts` (extraction fields) |
| `ai_interpretation` | computed by HAQAK; the user must review it | `checks.consistency_checks`, `evidence.escalation_assessment` |

An evidence item is `present` only with concrete evidence: a fact, a document of the right type, or a user answer. An
item satisfied only by an answer gets the note "Provided by the user (not verified)". The grounding check flags any
number or reference in the draft that does not appear in the case material.

---

## 7. Approval enforcement

```mermaid
stateDiagram-v2
    [*] --> draft: POST /api/cases
    draft --> running: run_agent
    running --> needs_input: questions / scope
    needs_input --> running: POST /answers
    running --> awaiting_approval: human_approval step
    running --> failed: unexpected error
    awaiting_approval --> returned_for_edit: POST /return
    returned_for_edit --> awaiting_approval: PUT /review (with or without changes)
    awaiting_approval --> awaiting_approval: PUT /review with changes (new hash)
    awaiting_approval --> approved: POST /approve (confirm + matching hash)
    approved --> awaiting_approval: PUT /review with changes (approval withdrawn)
    approved --> returned_for_edit: POST /return (approval withdrawn)
    approved --> report_ready: POST /report (gate passes)
    report_ready --> report_ready: POST /report (regenerate the same approved content)
```

```mermaid
flowchart TD
    R[POST /api/cases/id/report] --> G1{status approved or report_ready<br/>AND approval record?}
    G1 -- no --> E403[event gate error → 403]
    G1 -- yes --> G2{approval.content_hash ==<br/>content_hash now?}
    G2 -- no --> E409[event gate error → 409]
    G2 -- yes --> GEN[generate_report]
    GEN --> G3{status approved AND approval?<br/>independent check in report.py}
    G3 -- no --> PE[PermissionError → 500, no file]
    G3 -- yes --> PDF[build + verify PDF → report_ready]
```

The layers of protection:

1. **UI convenience.** The Approve button stays disabled until all three confirmations are ticked. This is not a security
   control.
2. **`approval.approve`.** It requires status `awaiting_approval`, `confirm: true` and a reviewed hash equal to
   `content_hash(case)` now. The responses are 409 (wrong state), 400 (no confirmation), 409 (stale or guessed hash) and
   422 (missing field, from FastAPI validation).
3. **`approval.check_report_allowed`.** It returns 403 without an approval record and 409 if the content changed after
   approval. This includes changes that bypassed the review endpoint, because the hash is recomputed from the stored case.
4. **`tools.report.generate_report`.** It raises `PermissionError` if a Python caller skips the module above.
5. **Edits withdraw approval.** `approval.apply_review` and `return_for_edit` set `approval = None`.

**The hash.** SHA-256 over JSON with sorted keys, covering the draft, the facts
`(id, value, normalized, included)`, the evidence statuses, the reference chunk ids and the answers. Events and
timestamps are excluded.

**Tests.** `tests/test_approval_bypass.py` (17 attempts) and `tests/test_approval_gate.py`. The browser E2E also makes a
direct 403 call.

---

## 8. PDF generation

```mermaid
flowchart TD
    A[approval.produce_report] --> B[check_report_allowed]
    B --> C[event tool_call generate_report]
    C --> D[report.generate_report]
    D --> D0{approved?}
    D0 -- no --> X[PermissionError]
    D0 -- yes --> E[ReportBuilder case<br/>language from case, fonts registered]
    E --> F["story(): sections 1–10<br/>summary · route · timeline · evidence · observations<br/>facts · draft · official references · execution record · limitations"]
    F --> G[BaseDocTemplate.build → HAQAK_id.tmp.pdf<br/>_on_page: header, FICTIONAL banner for demo data, footer]
    G --> H[_stamp_page_numbers: second pass with PyMuPDF<br/>'Page X of Y' → HAQAK_id.pdf]
    H --> I[verify_report: re-open file<br/>is_pdf, pages ≥ 1, contains case id, size, sha256]
    I --> J[case.report = result, status report_ready<br/>plan step done, event tool_result]
    J --> K[GET /report.pdf → FileResponse]
```

Arabic text is shaped with `arabic_reshaper` and reordered with `bidi.algorithm.get_display` (`report.vis()`), then
drawn right-aligned by `RTLParagraph`. The English and Arabic labels live in the `T` dictionary in `report.py`, and the
disclaimer text in `LIMITS`. Fonts come from `haqak/fonts/`. The output goes to `storage/reports/HAQAK_<case id>.pdf`.

---

## 9. Concurrency, storage and configuration

* **One agent thread per case.** `engine._running`, guarded by a lock, prevents a second concurrent run of the same case.
  The API refuses delete, run, answers and add-documents with 409 while it is running.
* **Storage.** SQLite at `storage/haqak.sqlite3`, with one JSON document per case and writes serialised with an `RLock`.
  Uploads go to `storage/uploads/<case>/`, reports to `storage/reports/`. Set `HAQAK_STORAGE_DIR` to use another folder
  (the tests use a temporary one).
* **Configuration.** Environment variables or a git-ignored `.env`, read by `haqak/config.py`:

| Variable | Default | Effect |
|---|---|---|
| `HAQAK_LLM_MODE` | `auto` | `auto` uses Claude when credentials exist; `offline` never calls Claude; `claude` |
| `HAQAK_MODEL` | `claude-opus-5-5` | Claude model id |
| `HAQAK_EFFORT` | `medium` | Claude effort |
| `HAQAK_LLM_TIMEOUT` | `90` | Seconds per Claude call |
| `HAQAK_TODAY` | unset | Fixed date for reproducible tests (`YYYY-MM-DD`) |
| `HAQAK_STORAGE_DIR` | `storage/` | Where cases, uploads and reports go |
| `HAQAK_MAX_UPLOAD_MB` | `15` | Per-file upload limit |
| `ANTHROPIC_API_KEY` | unset | Claude credentials (or an `ant auth login` profile) |

---

## 10. What is real and what is not

* **Real and tested on Windows 11 (Python 3.14):**
    * the whole offline path: rules, planner, validator, all tools, draft, approval gate and PDF;
    * OCR with RapidOCR on the scanned sample;
    * 75 automated tests (pytest, 75 passed on 15 Dec 2026, including in a fresh install);
    * a 24-step real-browser E2E test.
* **Implemented but never run against the real API:** Claude mode (`llm.py`, and the Claude branches of understanding,
  planning and drafting). No credentials were available. Its fallback path is tested by simulating an `LLMError`.
* **Not built, by design:** submitting complaints, contacting institutions, accessing accounts, moving money.

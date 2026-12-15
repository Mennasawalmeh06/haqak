# Decision Log

None of these change the approved **problem**: preparing a financial complaint in Jordan, with human approval. Several
change the **technology** named in the proposal. They are listed so the judges and the team can see each reason.

| # | Decision | Proposal said | Why | Risk / note |
|---|---|---|---|---|
| D1 | **FastAPI + static HTML/JS** instead of Streamlit | Streamlit UI | Streamlit cannot easily give: an RTL-first bilingual UI, live agent-event streaming, highlighting facts on the page, and a backend-enforced approval gate that the UI cannot bypass. A single command (`python run.py`) still runs everything | A technology change, not a problem change. Mention it in the technical Q&A |
| D2 | **TF-IDF retrieval (scikit-learn)** instead of FAISS/ChromaDB | FAISS or ChromaDB | The KB is small (106 chunks). TF-IDF is deterministic, explainable, needs no embedding model or download, and runs offline | Weaker on synonyms. Arabic→English glossary expansion helps. Swappable behind `search_cbj_guidance` |
| D3 | **RapidOCR (ONNX)** for OCR | "PyMuPDF + OCR" | Pip-installable with bundled models: no Tesseract system install for the judges | Latin script only (see L3) |
| D4 | **SQLite (stdlib)** case store | "local prototype storage" | Zero setup | Single user |
| D5 | **Two engines**: Claude plus an offline rules/template engine, with automatic visible fallback | "LLM API" | Judges must be able to run it without keys. A stable demonstration. The guide penalises systems that only run on one machine | The offline engine is less flexible (L2) |
| D6 | Default model **`claude-opus-5-5`**, configurable (`HAQAK_MODEL`), effort `medium`, structured JSON outputs, server-side refusal fallback | — | The current Opus model. Validated JSON lets code check the plan and draft | Untested (L1) |
| D7 | **Approval bound to a SHA-256 content hash** and enforced in the API (403/409) | "human approval" | A UI-only checkbox could be bypassed with a direct request. Binding to content means "approve" refers to what was actually reviewed | — |
| D8 | **Provenance labels** on every fact: official source / user provided / document extracted / system interpretation | Distinguish sources | Required by the directive. Supports trust | — |
| D9 | The evidence checklist marks each requirement as **official basis** (with a locator) or **HAQAK practice** | — | Avoids presenting our own evidence advice as CBJ rules | — |
| D10 | `HAQAK_TODAY` env setting | — | Reproducible 30-day-window checks for evaluation and demos | Leave unset in normal use |
| D11 | Classifier fixes after holdout v1 and v2; both pre-fix scores are reported | — | Honest evaluation: the first-run numbers stay the headline unseen-input figures | — |
| D12 | **No live web retrieval** at run time: snapshots of official pages | Curated CBJ collection | The proposal itself specifies a curated collection. It works offline and the citations are stable | Snapshot ageing (L7) |

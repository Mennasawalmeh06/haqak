# Known Limitations (be ready to say these out loud)

| # | Limitation | Impact | Mitigation / talking point |
|---|---|---|---|
| L1 | **Claude mode is untested end-to-end.** No credentials were available during development | Every measured result uses the offline engine | Enable it with `ant auth login` or `ANTHROPIC_API_KEY` and **test it before the demo**. The fallback is automatic and visible |
| L2 | The offline classifier is keyword-based | Unseen wording can be misclassified. First-run holdout scores were 8/10 and 6/10 | It fails safely (asks a scope question). The type is shown and can be corrected. Claude mode targets this |
| L3 | OCR (RapidOCR default model) reads **Latin script only** | Arabic **scanned** documents are not read. Arabic text-layer PDFs work | The document is flagged "uncertain: upload a clearer copy". Say so honestly |
| L4 | The knowledge base is **English-only**. The Arabic CBJ FAQ URL redirected to the homepage | Arabic queries rely on glossary expansion. Quotes in Arabic reports stay in English | Quotes are verbatim, never machine-translated as if official |
| L5 | **Response-period discrepancy.** The live CBJ FAQ Q8 says the provider must respond within "**up to 30 days**". The proposal says "10–30 working days" | The proposal wording is not supported by the source we verified | HAQAK quotes the source exactly (30 days). Mention this as a correction found during verification |
| L6 | CBJ Instructions No. 56/2012: the official PDF link was dead (it returned HTML) | Not in the knowledge base | Listed in the manifest notes. Add it if a working link is found |
| L7 | The knowledge base is a snapshot taken on 14 Dec 2026 | Guidance may change | `python scripts/fetch_sources.py` refreshes it |
| L8 | The evaluation was written by the builders (AI-assisted) | Overfitting risk. The scenario scores are a self-test | See `EVALUATION_REPORT.md`. The team must run its own unseen inputs |
| L9 | **Not deployed.** Runs locally only | Judges must install it from the README | README steps were tested on Windows 11. A judge-machine test is still pending |
| L10 | Single-user prototype with no authentication | Not for multi-user or production use | Out of scope for the MVP |
| L11 | Date parsing assumes DD/MM/YYYY (Jordanian convention) | 03/04 could be misread for US-format documents | Such dates carry an `assumed_day_month_order` flag in the UI and timeline |
| L12 | The tokens-per-case cost is estimated, not measured | The cost figure is a planning estimate | Measure it once Claude mode is enabled |
| L13 | Synthetic documents have clean layouts | Real statements vary a lot | Do not claim real-world accuracy |
| L14 | Tested on Windows 11 only | Linux and macOS are untested | Ask a team member with another OS to run the README |

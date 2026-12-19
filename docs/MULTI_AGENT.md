# HAQAK — Multi-agent upgrade (RoboCraft final phase)

HAQAK is now a **team of 9 agents** coordinated by an orchestrator. Every agent's work is a real
tool call written to the case event log; the **Agents board** in the UI is drawn only from that log.

| Agent | Module | What it does |
|---|---|---|
| 🧭 Orchestrator | `agent/engine.py`, `planning.py` | Understands the goal, plans, hands steps to agents, asks the user |
| 🔒 Privacy Guard | `haqak/privacy.py`, `llm.json_call` | Masks names, card numbers, phones, e-mails, IBANs, national IDs **before** any text reaches an AI provider; restores them locally |
| 📄 Document Reader | `tools/extraction.py` | PDF text layer + OCR, fields with page and snippet |
| ⚖️ Regulations Expert | `tools/retrieval.py` | Search over official CBJ consumer-protection texts |
| 🔍 Financial Auditor | `agent/audit.py` | Recalculates charged vs due with `Decimal` → **"How much are you owed?"** with the proof row for every number |
| 🏦 Bank's Advocate | `agent/debate.py` | Raises the objections a bank would use (rules from THIS case's data + up to 2 AI objections) |
| 🛡️ Haqak Defender | `agent/debate.py` | Answers each objection citing case items only (fact ids, CBJ passages, audit lines) |
| 🧑‍⚖️ Judge | `agent/debate.py::_judge` | Checks every citation: document / official / recalculation → *rebutted*; user's word only → *partial*; nothing valid → *conceded* (weak point + fix). Produces the **complaint-strength score** |
| ✍️ Drafter | `agent/drafting.py` | Draft from verified facts + an annex of prepared answers to the bank's likely objections |

## Flow

```
understand → plan → extract (×docs) → CBJ search → check evidence → timeline
          → audit_amounts → bank_debate → [questions] → draft → HUMAN APPROVAL → report
```

The score is recomputed after the user answers questions or uploads documents, so the UI shows the
improvement (e.g. 80% → 100% after the user states the desired outcome in S01).

## AI providers (free options)

`HAQAK_LLM_PROVIDER=auto` tries **Gemini** (free tier, `GEMINI_API_KEY`) → **Groq** (free tier,
`GROQ_API_KEY`) → **Claude** (`ANTHROPIC_API_KEY`). A failing provider (quota, network, bad JSON,
schema mismatch) hands over to the next one; with no key at all the offline engine runs. Every AI
answer is checked against the JSON schema before the agent may use it.

## MCP server

`python -m haqak.mcp_server` exposes `analyze_document`, `search_cbj_guidance`,
`prepare_complaint` and `get_case` to any MCP client (e.g. Claude Desktop). No MCP tool can approve
a case or generate the report — approval stays in the web app.

```json
{"mcpServers": {"haqak": {"command": "python", "args": ["-m", "haqak.mcp_server"], "cwd": "C:/path/to/haqak"}}}
```

Requires `pip install mcp` (works with MCP SDK 1.x and 2.x).

## Live demo pacing

`HAQAK_DEMO_PACE_MS=700` adds a short pause after each agent message so the board can be followed
during a recording. Results are identical with or without it.

## Tests

`tests/test_multi_agent.py`: privacy round-trip, Gemini→Groq fallback with masking verified on the
outgoing request, schema check, S01 auditor total (60.000 JOD), debate verdicts, score rising after
answers, and the Judge rejecting invented citations.

# Workflow / Configuration Export: Statement

The RoboCraft 2.0 Phase Two guide (deliverable 2, "the code or workflow file") asks for **a link to the complete code,
or the workflow export file for teams that used automation platforms**.

HAQAK is **not** built on an automation platform such as n8n, Make or Zapier. The whole agent workflow is implemented
in Python source code, so **no platform workflow export exists or is required**. The equivalent material is:

| What a workflow export would contain | Where it is in HAQAK |
|---|---|
| The workflow steps / nodes | `haqak/agent/planning.py`: `TOOLS` catalogue, `plan_offline`, `plan_with_claude`, `validate_plan`; `executor.py`: `run_step`; `engine.py`: `run_agent` |
| Tool / node configuration | `haqak/tools/extraction.py`, `haqak/tools/retrieval.py`, `haqak/tools/report.py` |
| Run-time configuration | `.env.example` (all settings, no secrets) and `haqak/config.py` |
| The human-approval node | `haqak/approval.py` via `haqak/api/routes_review.py`: `POST /api/cases/{id}/approve` and `POST /api/cases/{id}/report` (403/409 gate) |
| An example execution trace | Every case keeps its full event log (`GET /api/cases/{id}`, field `events`). The generated PDF report includes the agent log (section 9) |

Deliverable 2 is therefore satisfied by the complete source code: the repository link, plus the source package `HAQAK_source_code.zip`.

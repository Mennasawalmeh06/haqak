"""INSAF as an MCP server — use INSAF's agents from any MCP-capable AI assistant.

MCP (Model Context Protocol) is the open standard AI assistants use to call external tools.
Running this file exposes INSAF's real tools (the same code the web app uses), so an assistant
such as Claude Desktop can read a bank statement, look up official CBJ texts, recalculate the
amount owed and stress-test a complaint — while the human-approval gate stays in the web app:
no MCP tool can approve a case or generate the final report.

Run:   python -m haqak.mcp_server            (stdio transport)
Claude Desktop config (claude_desktop_config.json):
  {"mcpServers": {"haqak": {"command": "python", "args": ["-m", "haqak.mcp_server"],
                            "cwd": "C:/path/to/haqak"}}}
"""
from __future__ import annotations

from pathlib import Path

try:  # MCP Python SDK 2.x
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # MCP Python SDK 1.x
    from mcp.server.fastmcp import FastMCP as _Server

from haqak import config, store
from haqak.agent import engine
from haqak.api.common import store_document
from haqak.tools.extraction import extract_document
from haqak.tools.retrieval import search_cbj_guidance as _search

mcp = _Server("haqak", instructions=(
    "INSAF prepares financial-consumer complaint files for Jordan. Tools never submit complaints, contact "
    "banks, move money or approve anything: the user reviews and approves in the INSAF web app."))

MAX_BYTES = config.MAX_UPLOAD_MB * 1024 * 1024


def _check_file(file_path: str) -> Path:
    p = Path(file_path).expanduser().resolve()
    if not p.is_file():
        raise ValueError(f"File not found: {file_path}")
    if p.suffix.lower() not in config.ALLOWED_UPLOAD_EXT:
        raise ValueError(f"Unsupported file type {p.suffix}; allowed: {sorted(config.ALLOWED_UPLOAD_EXT)}")
    if p.stat().st_size > MAX_BYTES:
        raise ValueError(f"File larger than {config.MAX_UPLOAD_MB} MB")
    return p


@mcp.tool(description="Read a bank document (PDF or image: statement, contract, bank letter, receipt) and "
                      "return its type and the extracted dates, amounts, references, fees and clauses with pages.")
def analyze_document(file_path: str) -> dict:
    p = _check_file(file_path)
    res = extract_document(str(p), p.name)
    return {"file": p.name, "doc_type": res["doc_type"], "pages": res["page_count"], "warnings": res["warnings"],
            "fields": [{k: f.get(k) for k in ("kind", "value", "normalized", "page", "confidence")}
                       for f in res["fields"]][:80]}


@mcp.tool(description="Search official Central Bank of Jordan financial-consumer-protection texts. "
                      "Returns passages with source title, locator and URL.")
def search_cbj_guidance(query: str, k: int = 3) -> dict:
    res = _search(query, k=min(max(k, 1), 8))
    return {"query": query, "hits": [{"title": h["title"], "locator": h["locator"], "url": h["url"],
                                      "text": h["text"][:600], "score": h["score"]} for h in res["hits"]]}


def _summary(case: dict) -> dict:
    d = case.get("debate") or {}
    a = case.get("audit") or {}
    lang = "ar" if case.get("language") == "ar" else "en"
    return {
        "case_id": case["id"], "status": case["status"],
        "open_in_web_app": f"http://127.0.0.1:8000/app#/case/{case['id']}",
        "amount_owed": {"total": a.get("total_owed"), "currency": a.get("currency"),
                        "calculations": [i[f"calculation_{lang}"] for i in a.get("items", [])]},
        "complaint_strength": {"score": d.get("score"), "label": d.get(f"label_{lang}")},
        "debate": [{"objection": r[f"objection_{lang}"], "answer": r[f"rebuttal_{lang}"], "verdict": r["verdict"]}
                   for r in d.get("rounds", [])],
        "weak_points_to_fix": [w[f"fix_{lang}"] for w in d.get("weak_points", [])],
        "questions_for_user": [q.get("question") or q.get(f"question_{lang}") for q in case.get("questions") or []],
        "route": (case.get("route") or {}).get(lang),
        "note": "Review, edit and approve in the INSAF web app; nothing is final before the user's approval.",
    }


@mcp.tool(description="Run the full INSAF agent team on a complaint: reads the documents, finds official CBJ texts, "
                      "recalculates how much the customer is owed, and lets the Bank's Advocate attack the file. "
                      "Returns the amount owed, the debate, the complaint-strength score and what is missing. "
                      "Stops before approval (the user approves in the web app).")
def prepare_complaint(description: str, file_paths: list[str], language: str = "ar") -> dict:
    if not description.strip():
        raise ValueError("Describe the problem (what happened, when, amount, what you want).")
    files = [_check_file(f) for f in file_paths]
    case = store.new_case(description, "ar" if language == "ar" else "en", description[:60])
    for p in files:
        case["documents"].append(store_document(case, p.name, p.read_bytes(), p.suffix.lower()))
    store.save(case)
    engine.run_agent(case["id"])
    return _summary(store.get(case["id"]))


@mcp.tool(description="Get the current state of a INSAF case by id (amount owed, strength score, debate, questions).")
def get_case(case_id: str) -> dict:
    case = store.get(case_id)
    if not case:
        raise ValueError(f"Unknown case {case_id}")
    return _summary(case)


if __name__ == "__main__":
    mcp.run("stdio")

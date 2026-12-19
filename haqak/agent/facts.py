"""Fact collection with provenance.

A *fact* is one value (date, amount, reference, institution, fee, clause, answer…) with WHERE it
came from. Provenance labels used everywhere (UI, draft fact sheet, PDF report):
  official_source     — quoted from an official CBJ document in the knowledge base
  user_provided       — stated by the user (narrative or answers); not verified
  document_extracted  — found by the extraction tool in an uploaded document (with page)
  ai_interpretation   — an observation computed by INSAF; must be reviewed by the user
"""
from __future__ import annotations

from haqak.tools.extraction import extract_fields

# ------------------------------------------------------------------ fact collection
def new_fact(fid, kind, value, normalized, provenance, source_label, page=None, snippet=None, confidence="high",
          flags=None, doc_id=None):
    return {"id": fid, "kind": kind, "value": value, "normalized": normalized, "provenance": provenance,
            "source": source_label, "page": page, "snippet": snippet, "confidence": confidence,
            "flags": flags or [], "doc_id": doc_id, "included": True, "edited": False}


def collect_facts(case: dict) -> list[dict]:
    """Merge document-extracted fields, facts in the user's narrative and user answers."""
    facts: list[dict] = []
    n = 0
    for doc in case.get("documents", []):
        ex = doc.get("extraction") or {}
        for f in ex.get("fields", []):
            n += 1
            facts.append(new_fact(f"F{n}", f["kind"], f["value"], f.get("normalized"), "document_extracted",
                               doc["filename"], f.get("page"), f.get("snippet"), f.get("confidence", "high"),
                               f.get("flags"), doc["id"]))
    for f in extract_fields(case.get("narrative", ""), 0, "user_statement"):
        n += 1
        facts.append(new_fact(f"F{n}", f.kind, f.value, f.normalized, "user_provided", "user_statement",
                           None, f.snippet, "medium", f.flags))
    for req_id, ans in (case.get("answers") or {}).items():
        if ans.get("status") == "provided" and ans.get("value"):
            n += 1
            facts.append(new_fact(f"F{n}", "answer", ans["value"], None, "user_provided", f"answer:{req_id}",
                               None, None, "medium", [f"answers:{req_id}"]))
            for f in extract_fields(ans["value"], 0, "user_statement"):
                n += 1
                facts.append(new_fact(f"F{n}", f.kind, f.value, f.normalized, "user_provided", f"answer:{req_id}",
                                   None, f.snippet, "medium", f.flags + [f"answers:{req_id}"]))
    # carry over user edits / exclusions made during review (matched by id + value)
    prev = {f["id"]: f for f in case.get("facts", []) if f.get("edited") or not f.get("included", True)}
    for f in facts:
        p = prev.get(f["id"])
        if p and p.get("kind") == f["kind"]:
            f.update(value=p["value"], normalized=p.get("normalized"), included=p.get("included", True),
                     edited=p.get("edited", False))
    return facts


# ------------------------------------------------------------------ evaluation
def docs_of_type(case: dict, *types: str) -> list[dict]:
    return [d for d in case.get("documents", []) if (d.get("extraction") or {}).get("doc_type") in types]


def get_answer(case: dict, req_id: str) -> dict | None:
    return (case.get("answers") or {}).get(req_id)


def active_facts(facts, kind=None, provenance=None):
    return [f for f in facts if f.get("included", True) and (kind is None or f["kind"] == kind)
            and (provenance is None or f["provenance"] == provenance)]
_fact = new_fact  # backward-compatible name

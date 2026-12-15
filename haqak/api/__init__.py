"""HAQAK HTTP API (FastAPI) + the static web app.

    haqak.api.app              the FastAPI instance: routers, error handlers, static files
    haqak.api.common           shared helpers: bilingual errors, case lookup, public JSON, uploads
    haqak.api.routes_system    /api/health, /api/stats, /api/kb/*
    haqak.api.routes_cases     case create/list/get/delete, uploads, run, clarification answers
    haqak.api.routes_review    review edits, return, approve, report (THE HUMAN-APPROVAL GATE)
    haqak.api.routes_documents original files, rendered pages, source highlighting
    haqak.api.routes_demo      fictional demo scenarios and sample documents

``from haqak.api import app`` is the entry point used by run.py, the tests and the scripts.
"""
from haqak.api.app import app  # noqa: F401

__all__ = ["app"]

"""The FastAPI application: routers, the generic error handler and the static web app.

Order matters: API routers first, then ``/app``, then the static mount at "/" (catch-all).
"""
from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from haqak import __version__, config
from haqak.api import routes_cases, routes_demo, routes_documents, routes_followup, routes_review, routes_system, routes_tools

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
app = FastAPI(title="HAQAK — Financial Rights Agent", version=__version__)

for module in (routes_system, routes_cases, routes_review, routes_documents, routes_demo, routes_followup, routes_tools):
    app.include_router(module.router)


@app.exception_handler(Exception)
async def unhandled(request, exc):  # never leak a stack trace to the browser
    logging.getLogger("haqak.api").exception("unhandled error")
    return JSONResponse(status_code=500, content={"detail": {"en": "Unexpected server error.",
                                                             "ar": "خطأ غير متوقع في الخادم."}})


@app.get("/app")
def app_page():
    return FileResponse(config.WEB_DIR / "app.html")


app.mount("/", StaticFiles(directory=config.WEB_DIR, html=True), name="web")

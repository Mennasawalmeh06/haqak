"""Helpers shared by the route modules."""
from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile

from haqak import config, store
from haqak.agent import engine
from haqak.approval import content_hash

# The first bytes every accepted file type must start with (the extension alone is not trusted).
MAGIC = {".pdf": [b"%PDF-"], ".png": [b"\x89PNG"], ".jpg": [b"\xff\xd8\xff"], ".jpeg": [b"\xff\xd8\xff"]}


def err(status: int, en: str, ar: str):
    """Raise an HTTP error whose ``detail`` carries both languages: {"en": ..., "ar": ...}."""
    raise HTTPException(status_code=status, detail={"en": en, "ar": ar})


def case_or_404(cid: str) -> dict:
    case = store.get(cid)
    if not case:
        err(404, "Case not found.", "الحالة غير موجودة.")
    return case


def find_document(case: dict, doc_id: str) -> dict:
    d = next((x for x in case["documents"] if x["id"] == doc_id), None)
    if not d:
        err(404, "Document not found.", "المستند غير موجود.")
    return d


def public(case: dict) -> dict:
    """Case JSON for the UI: drop server paths and very long page text; add live fields.

    ``running``      — whether an agent thread is working on the case right now
    ``current_hash`` — content hash of what the UI shows; the UI sends it back on approve
    """
    c = json.loads(json.dumps(case))
    for d in c.get("documents", []):
        d.pop("path", None)
        ex = d.get("extraction")
        if ex:
            for p in ex.get("pages", []):
                p["text"] = p["text"][:6000]
    if c.get("report"):
        c["report"].pop("path", None)
    c["running"] = engine.is_running(case["id"])
    c["current_hash"] = content_hash(case) if case.get("draft") else None
    if case.get("followup"):
        from haqak.agent.followup import state
        c["followup"] = state(case)
    return c


def store_document(case: dict, filename: str, data: bytes, ext: str) -> dict:
    """Write the bytes under storage/uploads/<case id>/ and return the document record."""
    doc_id = "D" + uuid.uuid4().hex[:6].upper()
    folder = config.UPLOAD_DIR / case["id"]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{doc_id}{ext}"
    path.write_bytes(data)
    return {"id": doc_id, "filename": filename, "path": str(path), "size": len(data), "ext": ext,
            "sha256": hashlib.sha256(data).hexdigest(), "uploaded_at": store.now(), "extraction": None}


async def save_upload(case: dict, up: UploadFile) -> dict:
    """Validate one upload (extension, size, non-empty, magic bytes) and store it."""
    name = Path(up.filename or "file").name
    ext = Path(name).suffix.lower()
    if ext not in config.ALLOWED_UPLOAD_EXT:
        err(400, f"'{name}': only PDF, PNG and JPG files are accepted.", f"'{name}': يُقبل فقط PDF وPNG وJPG.")
    data = await up.read()
    if len(data) == 0:
        err(400, f"'{name}' is empty.", f"الملف '{name}' فارغ.")
    if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
        err(400, f"'{name}' is larger than {config.MAX_UPLOAD_MB} MB.", f"حجم '{name}' أكبر من {config.MAX_UPLOAD_MB} ميغابايت.")
    if not any(data.startswith(m) for m in MAGIC[ext]):
        err(400, f"'{name}' is not a valid {ext[1:].upper()} file.", f"'{name}' ليس ملف {ext[1:].upper()} صالحاً.")
    return store_document(case, name, data, ext)

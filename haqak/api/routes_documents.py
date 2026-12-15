"""Uploaded-document endpoints used by the review screen's source viewer."""
from __future__ import annotations

import pymupdf
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response

from haqak.api.common import case_or_404, err, find_document

router = APIRouter()


@router.get("/api/cases/{cid}/documents/{doc_id}/page/{page}.png")
def page_image(cid: str, doc_id: str, page: int, zoom: float = 1.4):
    """Render one page of the original file as PNG (zoom capped at 3x)."""
    d = find_document(case_or_404(cid), doc_id)
    try:
        doc = pymupdf.open(d["path"])
        if page < 1 or page > doc.page_count:
            err(404, "Page not found.", "الصفحة غير موجودة.")
        pix = doc[page - 1].get_pixmap(matrix=pymupdf.Matrix(min(zoom, 3), min(zoom, 3)))
        return Response(pix.tobytes("png"), media_type="image/png", headers={"Cache-Control": "max-age=3600"})
    except HTTPException:
        raise
    except Exception:
        err(422, "This file cannot be rendered.", "تعذّر عرض هذا الملف.")


@router.get("/api/cases/{cid}/documents/{doc_id}/page/{page}/find")
def find_on_page(cid: str, doc_id: str, page: int, q: str):
    """Locate an extracted value on the original page so the UI can highlight its source.
    Scanned pages have no text layer: ``rects`` is then empty and the UI says so."""
    d = find_document(case_or_404(cid), doc_id)
    try:
        doc = pymupdf.open(d["path"])
        pg = doc[page - 1]
        rects = []
        for needle in dict.fromkeys([q.strip(), q.strip()[:40]]):
            if needle:
                rects = pg.search_for(needle)
                if rects:
                    break
        return {"width": pg.rect.width, "height": pg.rect.height, "text_layer": bool(pg.get_text().strip()),
                "rects": [[round(r.x0, 1), round(r.y0, 1), round(r.x1, 1), round(r.y1, 1)] for r in rects[:6]]}
    except Exception:
        return {"width": 0, "height": 0, "text_layer": False, "rects": []}


@router.get("/api/cases/{cid}/documents/{doc_id}/file")
def original_file(cid: str, doc_id: str):
    d = find_document(case_or_404(cid), doc_id)
    media = "application/pdf" if d["ext"] == ".pdf" else f"image/{d['ext'][1:].replace('jpg', 'jpeg')}"
    return FileResponse(d["path"], media_type=media, filename=d["filename"])

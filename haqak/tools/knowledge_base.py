"""Builds the curated CBJ knowledge base from the official source snapshots in data/kb/sources.

Every chunk keeps: source id, title, official URL, and (for PDFs) the printed page number,
so every retrieved passage is traceable back to the official document.
Run:  python -m haqak.tools.knowledge_base
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

import pymupdf

from haqak.config import KB_CHUNKS_FILE, KB_MANIFEST_FILE, KB_SOURCES_DIR

MAX_CHARS = 900


def _html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style|noscript).*?</\1>", "", raw)
    text = html.unescape(re.sub(r"<[^>]+>", "\n", raw))
    text = re.sub(r"[ \t ]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text


def _slice(text: str, start: str | None, end: str | None) -> str:
    if start:
        idx = text.find(start)
        if idx >= 0:
            text = text[idx:]
    if end:
        # end marker must appear after some content
        idx = text.find(end, 200)
        if idx >= 0:
            text = text[:idx]
    return text.strip()


def _pack(parts: list[str], max_chars: int = MAX_CHARS) -> list[str]:
    out, buf = [], ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if buf and len(buf) + len(p) + 1 > max_chars:
            out.append(buf)
            buf = p
        else:
            buf = f"{buf}\n{p}" if buf else p
    if buf:
        out.append(buf)
    return out


def _split_faq(text: str) -> list[str]:
    # Questions are numbered "1- ...", "2- ..." at line start.
    pieces = re.split(r"\n\s*(?=\d{1,2}-\s)", "\n" + text)
    chunks = []
    for piece in pieces:
        piece = re.sub(r"\s*\n\s*", " ", piece).strip()
        if len(piece) < 40:
            continue
        # keep long answers whole up to 2x limit; split beyond that
        if len(piece) <= 2 * MAX_CHARS:
            chunks.append(piece)
        else:
            chunks.extend(_pack(re.split(r"(?<=[.!?])\s+", piece)))
    return chunks


def build() -> list[dict]:
    manifest = json.loads(KB_MANIFEST_FILE.read_text(encoding="utf-8"))
    chunks: list[dict] = []
    for src in manifest["sources"]:
        if src.get("index_only"):
            continue
        path: Path = KB_SOURCES_DIR / src["file"]
        if not path.exists():
            raise FileNotFoundError(f"Missing source snapshot {path}. Run scripts/fetch_sources.py")
        base = {"source_id": src["id"], "title": src["title"], "title_ar": src.get("title_ar", ""),
                "url": src["url"]}
        if src["type"] == "pdf":
            doc = pymupdf.open(path)
            offset = src.get("printed_page_offset", 0)
            for i, page in enumerate(doc):
                text = re.sub(r"[ \t ]+", " ", page.get_text())
                text = text.replace("�", "'")
                paras = re.split(r"\n\s*\n", text)
                for j, part in enumerate(_pack([re.sub(r"\s*\n\s*", " ", p) for p in paras])):
                    if len(part) < 60:
                        continue
                    chunks.append({**base, "pdf_page": i + 1, "printed_page": i + 1 - offset,
                                   "locator": f"p. {i + 1 - offset} (PDF page {i + 1})", "text": part})
        else:
            text = _slice(_html_to_text(path.read_text(encoding="utf-8", errors="ignore")),
                          src.get("start_marker"), src.get("end_marker"))
            parts = _split_faq(text) if src.get("split") == "faq" else _pack(text.split("\n"))
            for n, part in enumerate(parts, 1):
                locator = "section"
                m = re.match(r"(\d{1,2})-\s", part)
                if m:
                    locator = f"FAQ Q{m.group(1)}"
                else:
                    locator = f"passage {n}"
                chunks.append({**base, "locator": locator, "text": part})
    for k, c in enumerate(chunks):
        c["chunk_id"] = f"{c['source_id']}#{k}"
    KB_CHUNKS_FILE.write_text(json.dumps(chunks, ensure_ascii=False, indent=1), encoding="utf-8")
    return chunks


if __name__ == "__main__":
    built = build()
    by_src: dict[str, int] = {}
    for c in built:
        by_src[c["source_id"]] = by_src.get(c["source_id"], 0) + 1
    print(f"Built {len(built)} chunks -> {KB_CHUNKS_FILE}")
    for k, v in by_src.items():
        print(f"  {k}: {v}")

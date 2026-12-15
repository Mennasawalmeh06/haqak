"""Persistent case storage (SQLite, Python standard library — no server to install).
Each case is one JSON document; writes are serialised with a lock."""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime

from haqak.config import DB_FILE

_lock = threading.RLock()


def _conn() -> sqlite3.Connection:
    con = sqlite3.connect(DB_FILE, timeout=10)
    con.execute("CREATE TABLE IF NOT EXISTS cases (id TEXT PRIMARY KEY, data TEXT NOT NULL, "
                "created_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
    return con


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def new_case(narrative: str, language: str, title: str | None = None, demo: bool = False) -> dict:
    cid = "HQ-" + datetime.now().strftime("%y%m%d") + "-" + uuid.uuid4().hex[:5].upper()
    case = {"id": cid, "title": title, "narrative": narrative, "language": language, "status": "draft",
            "demo_data": demo, "created_at": now(), "updated_at": now(), "documents": [], "events": [],
            "plan": [], "understanding": None, "facts": [], "evidence": None, "observations": [],
            "timeline": [], "retrievals": [], "references": [], "questions": [], "answers": {},
            "draft": None, "approval": None, "report": None, "history": []}
    save(case)
    return case


def save(case: dict) -> dict:
    with _lock:
        case["updated_at"] = now()
        with _conn() as con:
            con.execute("INSERT INTO cases (id, data, created_at, updated_at) VALUES (?,?,?,?) "
                        "ON CONFLICT(id) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                        (case["id"], json.dumps(case, ensure_ascii=False), case["created_at"], case["updated_at"]))
    return case


def get(cid: str) -> dict | None:
    with _lock, _conn() as con:
        row = con.execute("SELECT data FROM cases WHERE id=?", (cid,)).fetchone()
    return json.loads(row[0]) if row else None


def list_cases() -> list[dict]:
    with _lock, _conn() as con:
        rows = con.execute("SELECT data FROM cases ORDER BY updated_at DESC").fetchall()
    return [json.loads(r[0]) for r in rows]


def delete(cid: str) -> bool:
    with _lock, _conn() as con:
        cur = con.execute("DELETE FROM cases WHERE id=?", (cid,))
    return cur.rowcount > 0

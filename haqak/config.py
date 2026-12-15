"""Central configuration. All secrets come from environment variables (or a local .env file
that is git-ignored). Nothing secret is ever hard-coded here."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
KB_DIR = DATA_DIR / "kb"
KB_SOURCES_DIR = KB_DIR / "sources"
KB_CHUNKS_FILE = KB_DIR / "chunks.json"
KB_MANIFEST_FILE = KB_DIR / "sources_manifest.json"
SCENARIOS_DIR = DATA_DIR / "scenarios"
SAMPLE_DOCS_DIR = DATA_DIR / "sample_docs"
WEB_DIR = ROOT / "web"
FONTS_DIR = ROOT / "haqak" / "fonts"

STORAGE_DIR = Path(os.environ.get("HAQAK_STORAGE_DIR", ROOT / "storage"))
UPLOAD_DIR = STORAGE_DIR / "uploads"
REPORT_DIR = STORAGE_DIR / "reports"
DB_FILE = STORAGE_DIR / "haqak.sqlite3"


def _load_dotenv() -> None:
    """Minimal .env loader (KEY=VALUE lines) so judges can configure without exporting."""
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()

# LLM settings. "auto" = use Claude when credentials exist, otherwise the offline engine.
LLM_MODE = os.environ.get("HAQAK_LLM_MODE", "auto").lower()  # auto | claude | offline
LLM_MODEL = os.environ.get("HAQAK_MODEL", "claude-opus-5-5")
LLM_EFFORT = os.environ.get("HAQAK_EFFORT", "medium")
LLM_TIMEOUT_S = float(os.environ.get("HAQAK_LLM_TIMEOUT", "90"))

# Optional fixed "today" (YYYY-MM-DD) for reproducible evaluation of time-based rules.
FIXED_TODAY = os.environ.get("HAQAK_TODAY", "").strip() or None


def today():
    from datetime import date
    return date.fromisoformat(FIXED_TODAY) if FIXED_TODAY else date.today()


MAX_UPLOAD_MB = int(os.environ.get("HAQAK_MAX_UPLOAD_MB", "15"))
ALLOWED_UPLOAD_EXT = {".pdf", ".png", ".jpg", ".jpeg"}

for d in (STORAGE_DIR, UPLOAD_DIR, REPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)

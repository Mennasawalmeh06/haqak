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

# Which AI provider(s) to use. "auto" tries every provider that has a key, in this order:
# Gemini (free tier, Google AI Studio) -> Groq (free tier) -> DeepSeek (paid, low cost) -> Claude. One failing provider hands
# over to the next one automatically; with no key at all HAQAK runs its offline engine.
LLM_PROVIDER = os.environ.get("HAQAK_LLM_PROVIDER", "auto").lower()  # auto | gemini | groq | deepseek | claude
GEMINI_MODEL = os.environ.get("HAQAK_GEMINI_MODEL", "gemini-2.5-flash")
GROQ_MODEL = os.environ.get("HAQAK_GROQ_MODEL", "llama-3.3-70b-versatile")
GEMINI_BASE_URL = os.environ.get("HAQAK_GEMINI_BASE_URL",
                                 "https://generativelanguage.googleapis.com/v1beta/openai")
GROQ_BASE_URL = os.environ.get("HAQAK_GROQ_BASE_URL", "https://api.groq.com/openai/v1")
DEEPSEEK_MODEL = os.environ.get("HAQAK_DEEPSEEK_MODEL", "deepseek-flash")
DEEPSEEK_BASE_URL = os.environ.get("HAQAK_DEEPSEEK_BASE_URL", "https://api.deepseek.com")
# Privacy guard: mask personal identifiers before any text is sent to an AI provider.
# Optional pause (ms) after each agent-to-agent message, so a live demo / screen recording can follow
# the conversation. 0 = no pause (default). Nothing else changes: the results are identical.
DEMO_PACE_MS = int(os.environ.get("HAQAK_DEMO_PACE_MS", "0"))
PII_MASKING = os.environ.get("HAQAK_PII_MASKING", "on").lower() != "off"

# Optional fixed "today" (YYYY-MM-DD) for reproducible evaluation of time-based rules.
FIXED_TODAY = os.environ.get("HAQAK_TODAY", "").strip() or None


def today():
    from datetime import date
    return date.fromisoformat(FIXED_TODAY) if FIXED_TODAY else date.today()


MAX_UPLOAD_MB = int(os.environ.get("HAQAK_MAX_UPLOAD_MB", "15"))
ALLOWED_UPLOAD_EXT = {".pdf", ".png", ".jpg", ".jpeg"}

for d in (STORAGE_DIR, UPLOAD_DIR, REPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)

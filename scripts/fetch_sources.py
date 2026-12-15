"""Re-download the official CBJ source snapshots listed in data/kb/sources_manifest.json,
then rebuild the knowledge base chunks.

The repository already ships the snapshots taken on the manifest's `retrieved_on` date, so this is
only needed to refresh them. Pages can change: re-check the knowledge base after refreshing
(python -m haqak.tools.knowledge_base prints chunk counts per source).

Run:  python scripts/fetch_sources.py [--dry-run]
"""
from __future__ import annotations

import json
import sys
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "data" / "kb" / "sources_manifest.json"
DEST = ROOT / "data" / "kb" / "sources"
UA = "HAQAK-source-snapshot/1.0 (RoboCraft 2.0 student project)"


def main(dry: bool) -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    failures = 0
    for src in manifest["sources"]:
        print(f"- {src['id']}: {src['url']}")
        if dry:
            continue
        try:
            req = urllib.request.Request(src["url"], headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
            if src["type"] == "pdf" and not data.startswith(b"%PDF"):
                raise ValueError("expected a PDF but received something else (link may be dead)")
            (DEST / src["file"]).write_bytes(data)
            print(f"  saved {len(data):,} bytes -> {src['file']}")
        except Exception as exc:  # keep the existing snapshot
            failures += 1
            print(f"  FAILED ({exc}); kept the existing snapshot")
    if not dry:
        if failures < len(manifest["sources"]):
            manifest["retrieved_on"] = date.today().isoformat()
            MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        import subprocess
        subprocess.run([sys.executable, "-m", "haqak.tools.knowledge_base"], cwd=ROOT, check=False)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    sys.exit(main("--dry-run" in sys.argv))

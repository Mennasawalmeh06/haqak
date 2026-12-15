"""Build the source-code package for submission: HAQAK_source_code.zip.

Excludes local/private material: .venv, .git, storage (user cases), .env, caches, test output,
the SUBMISSION_READY folder itself, and the competition's own PDFs.
Usage: python scripts/build_submission_zip.py <output.zip>
"""
import hashlib
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_DIRS = {".venv", ".git", "storage", "__pycache__", ".pytest_cache", "e2e_output", "SUBMISSION_READY", "backups",
                "demo_storage"}
EXCLUDE_FILES = {".env", "RoboCraft_2.0.0_Guide_Phase Two.pdf", "Haqak_Financial_Rights_Agent_Proposal_Final.pdf"}


def files():
    for p in sorted(ROOT.rglob("*")):
        rel = p.relative_to(ROOT)
        if p.is_file() and not (set(rel.parts) & EXCLUDE_DIRS) and rel.name not in EXCLUDE_FILES \
                and not rel.name.endswith(".pyc"):
            yield p, rel


def main(out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    listing = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p, rel in files():
            z.write(p, Path("HAQAK") / rel)
            listing.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()[:16]}  {p.stat().st_size:>9}  {rel.as_posix()}")
    (out.parent / "SOURCE_CODE_CONTENTS.txt").write_text(
        f"HAQAK source package: {out.name}\nsha256 of zip: {hashlib.sha256(out.read_bytes()).hexdigest()}\n"
        f"{len(listing)} files (sha256-prefix, bytes, path):\n\n" + "\n".join(listing) + "\n", encoding="utf-8")
    print(f"{out}  ({out.stat().st_size:,} bytes, {len(listing)} files)")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())

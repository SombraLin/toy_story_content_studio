#!/usr/bin/env python3
"""Build a clean, secret-free release archive for toy_story_content_studio."""
import hashlib
import json
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

EXCLUDED_DIRS = {
    ".git",
    ".secrets",
    ".runtime",
    ".venv",
    "__pycache__",
    "docs",
    "tests",
    "dist",
    "release",
    "secrets.example",
}
EXCLUDED_SUFFIXES = (
    ".sqlite3",
    ".sqlite3-wal",
    ".sqlite3-shm",
    ".pyc",
    ".log",
    ".tar",
    ".tar.gz",
    ".tgz",
    ".tar.bz2",
    ".tbz2",
    ".tar.xz",
    ".zip",
    ".7z",
    ".rar",
)
FORBIDDEN_SECRET_NAMES = {
    "qwen.json",
    "volc.json",
    "oss.json",
    "access-code",
    ".access-code",
    ".env",
}


def _included(path: Path) -> bool:
    if not path.is_file():
        return False
    rel = path.relative_to(ROOT)
    parts = rel.parts
    if any(part.startswith(".") or part in EXCLUDED_DIRS for part in parts):
        return False
    if path.name == "release-manifest.json":
        return False
    if path.name.endswith(EXCLUDED_SUFFIXES):
        return False
    if path.name in FORBIDDEN_SECRET_NAMES:
        raise RuntimeError(f"Refusing to package secret file: {rel}")
    return True


def package(destination: str) -> None:
    dest = Path(destination)
    dest.parent.mkdir(parents=True, exist_ok=True)
    paths = sorted(p for p in ROOT.rglob("*") if _included(p))
    files = {
        str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in paths
    }
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    manifest = {"release_id": "studio-" + digest[:16], "sha256": digest, "files": files}
    manifest_path = ROOT / "release-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
    with tarfile.open(dest, "w:gz") as tar:
        for p in paths + [manifest_path]:
            tar.add(p, arcname=str(p.relative_to(ROOT)), recursive=False)
    print(
        json.dumps(
            {
                "release_id": manifest["release_id"],
                "sha256": manifest["sha256"],
                "files": len(files),
                "archive_bytes": dest.stat().st_size,
            }
        )
    )


if __name__ == "__main__":
    package(sys.argv[1])

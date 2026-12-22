"""Verify a stored page by repository and digest without modifying the corpus."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3

from .collector import git_marker


def verify(root, repo_id, sha):
    if not Path(root).is_absolute() or repo_id < 1 or len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
        raise ValueError("Invalid evidence reference")
    root = Path(root).resolve(strict=True)
    if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise ValueError("Private corpus required")
    if any(git_marker(p) for p in (root, *root.parents)):
        raise ValueError("Corpus must be outside Git")
    db_path = root / "evidence.sqlite3"
    if db_path.is_symlink() or not db_path.is_file() or db_path.stat().st_uid != os.getuid() or db_path.stat().st_mode & 0o077:
        raise ValueError("Invalid corpus database")
    db = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
    try:
        row = db.execute("SELECT b.raw FROM blobs b WHERE b.sha=? AND EXISTS "
                         "(SELECT 1 FROM pages p WHERE p.repo=? AND p.sha=b.sha)", (sha, repo_id)).fetchone()
        if not row:
            raise ValueError("Evidence not found for repository")
        raw = bytes(row[0])
        if hashlib.sha256(raw).hexdigest() != sha:
            raise ValueError("Evidence digest mismatch")
        pages = db.execute("SELECT DISTINCT source,observed FROM pages WHERE repo=? AND sha=? ORDER BY observed", (repo_id, sha)).fetchall()
        return {"sha256": sha, "integrity": "match", "repositoryId": repo_id,
                "observations": [{"source": s, "observedAt": t} for s, t in pages]}, raw
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--repo-id", required=True, type=int)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--show", action="store_true", help="Print private stored bytes explicitly")
    args = parser.parse_args()
    try:
        result, raw = verify(args.corpus, args.repo_id, args.sha256)
        if args.show:
            result["content"] = raw.decode("utf-8")
        print(json.dumps(result, ensure_ascii=False))
    except (ValueError, OSError, sqlite3.Error):
        parser.exit(2, "Evidence unavailable or invalid\n")


if __name__ == "__main__":
    main()

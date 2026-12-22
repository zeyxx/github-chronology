"""Measure Git acquisition strategies and inventory native GitHub archives.

No network mutations; only read-only Git clones. No archive extraction and no
member names or payloads are printed. JSON results stay on stdout. Run on a
trusted workstation with Git authentication already configured.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import time
from collections import Counter

REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def git(*args, cwd=None):
    result = subprocess.run(
        ["git", "-c", "gc.auto=0", *args], cwd=cwd,
        env=dict(os.environ, GIT_TERMINAL_PROMPT="0"),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=1800,
    )
    if result.returncode:
        lines = result.stderr.decode("utf-8", "replace").strip().splitlines()
        detail = lines[-1][:300] if lines else "no stderr"
        raise RuntimeError("Git failed: " + detail)
    return result.stdout


def graph(path):
    return set(git("rev-list", "--all", "--parents", cwd=path).splitlines())


def refs(path):
    return set(git("for-each-ref", "--format=%(refname)%09%(objectname)", cwd=path).splitlines())


def measure(repo, rounds, root):
    if (not isinstance(repo, str) or not REPO.fullmatch(repo)
            or any(part in (".", "..") for part in repo.split("/"))):
        raise ValueError("Expected OWNER/NAME")
    if type(rounds) is not int or not 1 <= rounds <= 5:
        raise ValueError("rounds must be in [1,5]")
    url = "https://github.com/" + repo + ".git"
    root = Path(root).expanduser().resolve()
    if any((p / ".git").exists() for p in (root, *root.parents)):
        raise ValueError("Use a directory outside a Git worktree")
    if root.exists():
        if not root.is_dir() or root.stat().st_uid != os.getuid():
            raise ValueError("Benchmark directory must be a directory owned by the current user")
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise ValueError("Benchmark directory must have mode 700 and be owned by the current user")

    results = []
    for index in range(rounds):
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            acquired = {}
            # Alternate order to reduce systematic cache bias.
            modes = ["full", "blobless"] if index % 2 == 0 else ["blobless", "full"]
            for mode in modes:
                dest = Path(tmp) / (mode + ".git")
                flags = ["--filter=blob:none"] if mode == "blobless" else []
                start = time.perf_counter()
                git("clone", "--mirror", *flags, "--", url, str(dest))
                elapsed = time.perf_counter() - start
                objects = sum(p.stat().st_size for p in (dest / "objects").rglob("*") if p.is_file())
                commits, references = graph(dest), refs(dest)
                acquired[mode] = (commits, references, {
                    "seconds": elapsed,
                    "object_bytes": objects,
                    "commits": len(commits),
                    "refs": len(references),
                    "promisor_packs": len(list((dest / "objects" / "pack").glob("*.promisor"))),
                })
            results.append({
                "round": index + 1,
                "repo": repo,
                "full": acquired["full"][2],
                "blobless": acquired["blobless"][2],
                "graph_equal": acquired["full"][0] == acquired["blobless"][0],
                "refs_equal": acquired["full"][1] == acquired["blobless"][1],
            })
            # A live repository may change between acquisitions; report, never silently dismiss.
            # Temporary private clones are removed automatically.
    return results


def archive_inventory(path):
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise ValueError("Archive must be a regular file")
    start = time.perf_counter()
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            sha.update(chunk)
    counts, sizes = Counter(), Counter()
    with tarfile.open(path, "r|*") as archive:
        for member in archive:
            # No extraction, no member payload printed. Category by basename prefix
            # or extension is only an inventory heuristic, not proof of semantics.
            if not member.isfile():
                counts["non_regular"] += 1
                continue
            name = Path(member.name).name
            category = (re.sub(r"[-_]?\d+(?=\.[^.]+$)", "", name)
                        if name.endswith(".json") else (Path(name).suffix or "(no extension)"))
            counts[category] += 1
            sizes[category] += member.size
    return {
        "archive_sha256": sha.hexdigest(),
        "compressed_bytes": path.stat().st_size,
        "seconds": time.perf_counter() - start,
        "category_counts": dict(sorted(counts.items())),
        "category_uncompressed_bytes": dict(sorted(sizes.items())),
    }


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    git_parser = sub.add_parser("git")
    git_parser.add_argument("repo")
    git_parser.add_argument("--rounds", type=int, choices=range(1, 6), default=3)
    git_parser.add_argument("--output", required=True)
    archive_parser = sub.add_parser("archive")
    archive_parser.add_argument("path")
    args = parser.parse_args()
    try:
        if args.command == "git":
            for result in measure(args.repo, args.rounds, args.output):
                print(json.dumps(result))
        else:
            print(json.dumps(archive_inventory(args.path)))
        return 0
    except (ValueError, RuntimeError, OSError, tarfile.TarError) as exc:
        print("Benchmark failed: " + str(exc)[:300], file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

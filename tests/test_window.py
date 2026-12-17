import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from chronology.collector import safe_root, scan
from chronology.evidence import verify
from chronology.window import BridgeClient, WindowStore


class WindowTests(unittest.TestCase):
    def test_corpus_rejects_git_and_linked_database(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            repo = root / "repo"
            (repo / ".git").mkdir(parents=True)
            (repo / ".git" / "HEAD").write_text("ref: refs/heads/main")
            with self.assertRaises(ValueError):
                safe_root(repo / "corpus")
            corpus = root / "corpus"
            corpus.mkdir(mode=0o700)
            (corpus / "evidence.sqlite3").symlink_to(root / "elsewhere")
            with self.assertRaises(ValueError):
                safe_root(corpus)

    def collect(self, root, replies, paginated=True, max_pages=2):
        config = {"pageSize": 1, "maxPages": max_pages, "paginated": paginated,
                  "path": "repos/example/repo/issues/comments?sort=updated", "key": "comments",
                  "startedAt": "2026-01-01T00:00:00Z"}
        client = BridgeClient(config)
        store = WindowStore(client, root)
        run = store.run({"fixture": True})
        with patch("chronology.window.send"), patch("chronology.window.receive", side_effect=replies):
            scan(store, client, run, 42, config["path"], config["key"])
        receipt = store.db.execute("SELECT status,pages,items,error FROM coverage").fetchone()
        pages = store.evidence
        store.close()
        return receipt, pages

    def test_partial_and_capped_windows_preserve_pages(self):
        one = {"ok": True, "body": [{"id": 1}], "observedAt": "2026-01-02T00:00:00Z"}
        fail = {"ok": False, "observedAt": "2026-01-03T00:00:00Z"}
        receipt, pages = self.collect(None, [one, fail])
        self.assertEqual(receipt, ("partial", 1, 1, "SourceUnavailable"))
        self.assertEqual(pages[0]["encoding"], "canonical-json-v1")
        receipt, _ = self.collect(None, [one], max_pages=1)
        self.assertEqual(receipt[-1], "PageCap")

    def test_private_corpus_replays_and_detects_tampering(self):
        old = os.umask(0o077)
        try:
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                reply = {"ok": True, "body": [{"id": 1, "body": "synthetic"}],
                         "observedAt": "2026-01-02T00:00:00Z"}
                _, pages = self.collect(root, [reply], paginated=False)
                sha = pages[0]["sha256"]
                result, raw = verify(root, 42, sha)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(json.loads(raw), reply["body"])
                self.assertEqual(result["integrity"], "match")
                with self.assertRaises(ValueError):
                    verify(root, 43, sha)
                with sqlite3.connect(root / "evidence.sqlite3") as db:
                    db.execute("UPDATE blobs SET raw=? WHERE sha=?", (b"changed", sha))
                with self.assertRaisesRegex(ValueError, "digest mismatch"):
                    verify(root, 42, sha)
        finally:
            os.umask(old)


if __name__ == "__main__":
    unittest.main()

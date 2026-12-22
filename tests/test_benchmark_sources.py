import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from tools import benchmark_sources


class BenchmarkSourcesTest(unittest.TestCase):
    def test_archive_inventory_hashes_and_counts_without_extraction(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "archive.tar.gz"
            files = {
                "nested/series-1.json": b'{"one": 1}',
                "nested/series-2.json": b'{"two": 2}',
                "nested/notes.md": b"# Notes\n",
                "nested/blob.bin": b"\x00\x01\x02",
            }
            with tarfile.open(archive, "w:gz") as bundle:
                folder_entry = tarfile.TarInfo("nested")
                folder_entry.type = tarfile.DIRTYPE
                bundle.addfile(folder_entry)
                for name, content in files.items():
                    info = tarfile.TarInfo(name)
                    info.size = len(content)
                    bundle.addfile(info, fileobj=io.BytesIO(content))
            before = set(root.iterdir())
            result = benchmark_sources.archive_inventory(archive)
            self.assertEqual(set(root.iterdir()), before)  # no extraction
            self.assertEqual(result["archive_sha256"], hashlib.sha256(archive.read_bytes()).hexdigest())
            self.assertEqual(result["compressed_bytes"], archive.stat().st_size)
            self.assertEqual(result["category_counts"], {
                "non_regular": 1, "series.json": 2, ".md": 1, ".bin": 1,
            })
            self.assertEqual(result["category_uncompressed_bytes"], {
                "series.json": 20, ".md": 8, ".bin": 3,
            })

    def test_measure_alternates_modes_and_checks_equality_without_network(self):
        calls = []

        def fake_git(*args, cwd=None):
            calls.append(args)
            if args[0] == "clone":
                dest = Path(args[-1])
                (dest / "objects" / "pack").mkdir(parents=True)
                (dest / "objects" / "pack" / "pack-1.pack").write_bytes(b"x" * 10)
                if "--filter=blob:none" in args:
                    (dest / "objects" / "pack" / "pack-1.promisor").write_bytes(b"promisor")
                return b""
            if args[0] == "rev-list":
                return b"a b\nb\n"
            if args[0] == "for-each-ref":
                return b"refs/heads/main\ta\nrefs/tags/v1\tb\n"
            raise AssertionError(args)

        with tempfile.TemporaryDirectory() as folder:
            with patch.object(benchmark_sources, "git", side_effect=fake_git):
                rows = benchmark_sources.measure("example/repo", 2, folder)
            self.assertEqual([row["round"] for row in rows], [1, 2])
            self.assertTrue(all(row["graph_equal"] and row["refs_equal"] for row in rows))
            self.assertTrue(all(row["full"]["commits"] == 2 and row["blobless"]["commits"] == 2 for row in rows))
            self.assertTrue(all(row["blobless"]["promisor_packs"] == 1 for row in rows))
            self.assertTrue(all(row["full"]["promisor_packs"] == 0 for row in rows))
        clones = [args for args in calls if args[0] == "clone"]
        self.assertEqual(len(clones), 4)
        self.assertEqual([("--filter=blob:none" in args) for args in clones],
                         [False, True, True, False])

    def test_measure_guards_and_bounds(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / ".git").mkdir()
            with self.assertRaisesRegex(ValueError, "outside a Git worktree"):
                benchmark_sources.measure("example/repo", 1, root / "bench")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaisesRegex(ValueError, "Expected OWNER/NAME"):
                benchmark_sources.measure("../escape", 1, root / "bench")
            with self.assertRaisesRegex(ValueError, "rounds"):
                benchmark_sources.measure("example/repo", 6, root / "bench")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "bench"
            root.mkdir()
            os.chmod(root, 0o755)
            with self.assertRaisesRegex(ValueError, "mode 700"):
                benchmark_sources.measure("example/repo", 1, root)

    def test_git_failure_keeps_stderr_last_line(self):
        failed = SimpleNamespace(returncode=1, stdout=b"", stderr=b"first\nfatal: not found\n")
        with patch.object(benchmark_sources.subprocess, "run", return_value=failed):
            with self.assertRaisesRegex(RuntimeError, "fatal: not found"):
                benchmark_sources.git("rev-parse", "HEAD")

    def test_cli_archive_and_invalid_repo(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive = root / "input.tar"
            with tarfile.open(archive, "w") as bundle:
                info = tarfile.TarInfo("item.json")
                content = b"{}"
                info.size = len(content)
                bundle.addfile(info, fileobj=io.BytesIO(content))
            script = Path(__file__).resolve().parents[1] / "tools" / "benchmark_sources.py"
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
            completed = subprocess.run([sys.executable, str(script), "archive", str(archive)],
                                       capture_output=True, text=True, env=env, check=False)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            output = json.loads(completed.stdout)
            self.assertEqual(output["archive_sha256"], hashlib.sha256(archive.read_bytes()).hexdigest())
            bad = subprocess.run([sys.executable, str(script), "git", "bad/../repo",
                                  "--output", str(root / "bench")],
                                 capture_output=True, text=True, env=env, check=False)
            self.assertEqual(bad.returncode, 2)
            self.assertIn("Expected OWNER/NAME", bad.stderr)


if __name__ == "__main__":
    unittest.main()

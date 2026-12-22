import unittest
from chronology.domain import digest
from chronology.pr_inventory import collect_pr_inventory, project_pr_inventory


def repo(repository_id, full_name, fork):
    item = {"id": repository_id, "full_name": full_name, "owner": {"id": 7}}
    if fork != "missing":
        item["fork"] = fork
    return item


def pr(number, title="Change", body="Synthetic body", merged_at=None, state="closed"):
    return {
        "number": number, "title": title, "body": body, "state": state, "draft": False,
        "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-01-02T00:00:00Z",
        "closed_at": "2026-01-03T00:00:00Z", "merged_at": merged_at,
        "user": {"login": "alice"}, "author_association": "OWNER",
        "base": {"ref": "main"}, "head": {"ref": f"feature-{number}", "sha": "a" * 40},
        "merge_commit_sha": "b" * 40 if merged_at else None,
        "comments": 1, "review_comments": 0, "commits": 2,
        "additions": 3, "deletions": 1, "changed_files": 1,
        "labels": [{"name": "docs"}], "html_url": f"https://github.com/alice/alpha/pull/{number}",
    }


def fixture(calls):
    def read(path, paginated):
        calls.append((path, paginated))
        if path == "/user":
            return [{"id": 7, "login": "alice"}]
        if path.startswith("/user/repos?"):
            return [[repo(11, "alice/alpha", False), repo(22, "alice/beta", True),
                     repo(33, "alice/gamma", "missing")]]
        if path.startswith("/repos/alice/alpha/pulls?"):
            return [[pr(1, merged_at="2026-01-04T00:00:00Z"), pr(3, state="open", body="")]]
        raise AssertionError("unexpected endpoint: " + path)
    return read


class PrInventoryTest(unittest.TestCase):
    def test_owned_nonfork_descriptors_only(self):
        calls = []
        bundle = collect_pr_inventory(fixture(calls))
        self.assertEqual(bundle["records"]["account"]["status"], "complete")
        self.assertEqual(bundle["records"]["owned"]["status"], "complete")
        self.assertEqual(bundle["records"]["prs:11"]["status"], "complete")
        self.assertNotIn("prs:22", bundle["records"])
        self.assertNotIn("prs:33", bundle["records"])
        self.assertIn({"reason": "fork_status_unknown", "repository_id": 33}, bundle["warnings"])
        self.assertFalse(any("beta" in path or "gamma" in path for path, _ in calls))

        catalog = project_pr_inventory(bundle)
        self.assertFalse(catalog["partial"])
        self.assertEqual(catalog["counts"], {"repositories": 1, "prs": 2, "merged": 1,
                                             "open": 1, "closed_unmerged": 0, "with_body": 1})
        first = catalog["pull_requests"][0]
        self.assertEqual(first["number"], 1)
        self.assertEqual(first["body"], "Synthetic body")
        self.assertEqual(first["labels"], ["docs"])
        self.assertEqual(first["evidence"]["record"], "prs:11")
        self.assertEqual(first["evidence"]["sha256"], digest(bundle["records"]["prs:11"]["pages"]))

    def test_partial_pages_preserved(self):
        def read(path, paginated):
            if path == "/user":
                return [{"id": 7, "login": "alice"}]
            if path.startswith("/user/repos?"):
                return [[repo(11, "alice/alpha", False)]]
            if path.endswith("&page=1"):
                return [[pr(i) for i in range(1, 101)]]
            raise RuntimeError("unavailable")

        bundle = collect_pr_inventory(read, max_pr_pages=2)
        record = bundle["records"]["prs:11"]
        self.assertEqual(record["status"], "partial")
        self.assertEqual(record["error"], "RuntimeError")
        self.assertEqual(len(record["pages"]), 1)
        catalog = project_pr_inventory(bundle)
        self.assertTrue(catalog["partial"])
        self.assertEqual(catalog["counts"]["prs"], 100)

    def test_duplicate_and_conflict_are_explicit(self):
        def read(path, paginated):
            if path == "/user":
                return [{"id": 7, "login": "alice"}]
            if path.startswith("/user/repos?"):
                return [[repo(11, "alice/alpha", False)]]
            return [[pr(1, title="First"), pr(1, title="Second")]]

        bundle = collect_pr_inventory(read)
        record = bundle["records"]["prs:11"]
        self.assertEqual(record["status"], "partial")
        self.assertEqual(record["error"], "duplicate_pr_number")
        catalog = project_pr_inventory(bundle)
        self.assertTrue(catalog["partial"])
        self.assertEqual(catalog["counts"]["prs"], 1)
        self.assertTrue(any(w["reason"] == "conflicting_pr_descriptor"
                            for w in catalog["warnings"]))

    def test_repository_budget_truncation_is_partial(self):
        def read(path, paginated):
            if path == "/user":
                return [{"id": 7, "login": "alice"}]
            if path.startswith("/user/repos?"):
                return [[repo(11, "alice/alpha", False), repo(12, "alice/delta", False)]]
            return [[]]

        bundle = collect_pr_inventory(read, max_repos=1)
        self.assertTrue(bundle["scope_truncated"])
        self.assertEqual([r["repository_id"] for r in project_pr_inventory(bundle)["repositories"]], [11])
        catalog = project_pr_inventory(bundle)
        self.assertTrue(catalog["partial"])
        self.assertIn({"reason": "repository_budget_exhausted"}, catalog["warnings"])

    def test_tampering_and_unknown_account(self):
        bundle = collect_pr_inventory(fixture([]))
        bundle["records"]["prs:11"]["pages"][0][0]["title"] = "Tampered"
        with self.assertRaisesRegex(ValueError, "Evidence checksum mismatch"):
            project_pr_inventory(bundle)

        def failed(path, paginated):
            raise RuntimeError("unavailable")
        unavailable = collect_pr_inventory(failed)
        self.assertEqual(unavailable["records"]["account"]["status"], "failed")
        catalog = project_pr_inventory(unavailable)
        self.assertTrue(catalog["partial"])
        self.assertEqual(catalog["counts"]["prs"], 0)


if __name__ == "__main__":
    unittest.main()

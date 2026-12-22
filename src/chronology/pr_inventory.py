"""Bounded owned-repository PR descriptor inventory (read-only, private output)."""
from datetime import datetime, timezone
import re
import subprocess
from urllib.parse import urlencode

from .domain import digest, record

LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}")
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
ERRORS = (RuntimeError, ValueError, TypeError, KeyError, OSError, subprocess.TimeoutExpired)
LIMITS = [
    "Owned non-fork repositories only; fork status must be explicit false.",
    "Current PR descriptors only; comments, reviews, checks, diffs, issues and timelines are not collected.",
    "The provider PR list is not an atomic snapshot; state may change during collection.",
    "Page or repository budgets can stop before coverage is complete; partial pages stay visible.",
    "Digests cover canonical decoded JSON pages, not raw HTTP bytes or provider signatures.",
    "No ranking, skill, attribution or utility inference; review before selecting PRs.",
]


def collect_pr_inventory(read, max_owned_pages=10, max_repos=200, max_pr_pages=20):
    """Collect bounded PR descriptors for owned explicitly non-fork repositories."""
    if not 1 <= max_owned_pages <= 10:
        raise ValueError("max_owned_pages must be in [1,10]")
    if not 1 <= max_repos <= 500:
        raise ValueError("max_repos must be in [1,500]")
    if not 1 <= max_pr_pages <= 100:
        raise ValueError("max_pr_pages must be in [1,100]")

    records = {}
    warnings = []

    try:
        raw = read("/user", False)
        if len(raw) != 1 or not isinstance(raw[0], dict):
            raise ValueError("expected account object")
        account = raw[0]
        account_id, login = account.get("id"), account.get("login", "")
        if type(account_id) is not int or not LOGIN.fullmatch(login):
            raise ValueError("invalid account identity")
        records["account"] = record("/user", raw)
    except ERRORS as exc:
        records["account"] = record("/user", [], "failed", type(exc).__name__)
        return _bundle(records, warnings, False)

    def scan(key, base, id_field, max_pages, duplicate_reason, budget_reason):
        separator = "&" if "?" in base else "?"
        pages, seen, reason = [], set(), None
        for page_number in range(1, max_pages + 1):
            url = f"{base}{separator}per_page=100&page={page_number}"
            try:
                response = read(url, False)
                if len(response) != 1 or not isinstance(response[0], list):
                    raise ValueError("expected one array page")
                items = response[0]
                if len(items) > 100:
                    raise ValueError("unexpected page size")
                identities = []
                for item in items:
                    if not isinstance(item, dict):
                        raise ValueError("expected object item")
                    value = item.get(id_field)
                    if type(value) is not int or value < 1:
                        raise ValueError("invalid item identity")
                    identities.append(value)
                pages.append(items)
                if len(set(identities)) != len(identities) or seen.intersection(identities):
                    reason = duplicate_reason
                    break
                seen.update(identities)
                if len(items) < 100:
                    break
            except ERRORS as exc:
                reason = type(exc).__name__
                break
        else:
            reason = budget_reason
        status = "complete" if reason is None else "partial" if pages else "failed"
        records[key] = record(base, pages, status, reason)
        return pages, reason

    owned_base = "/user/repos?" + urlencode({
        "affiliation": "owner", "visibility": "all",
        "sort": "full_name", "direction": "asc",
    })
    owned_pages, _ = scan("owned", owned_base, "id", max_owned_pages,
                          "duplicate_repository_id", "repository_page_budget_exhausted")

    repositories = []
    seen_repositories = set()
    scope_truncated = False
    for page in owned_pages:
        for item in page:
            repository_id = item.get("id")
            if repository_id in seen_repositories:
                warnings.append({"reason": "duplicate_repository_record",
                                 "repository_id": repository_id})
                continue
            seen_repositories.add(repository_id)
            owner = item.get("owner")
            if not isinstance(owner, dict) or owner.get("id") != account_id:
                warnings.append({"reason": "repository_owner_mismatch",
                                 "repository_id": repository_id})
                continue
            full_name = item.get("full_name", "")
            if not isinstance(full_name, str) or not REPO.fullmatch(full_name):
                warnings.append({"reason": "invalid_repository_name",
                                 "repository_id": repository_id})
                continue
            fork = item.get("fork")
            if fork is True:
                continue
            if fork is not False:
                warnings.append({"reason": "fork_status_unknown",
                                 "repository_id": repository_id})
                continue
            if len(repositories) >= max_repos:
                warnings.append({"reason": "repository_budget_exhausted"})
                scope_truncated = True
                break
            repositories.append((repository_id, full_name))
        if scope_truncated:
            break

    for repository_id, full_name in repositories:
        base = f"/repos/{full_name}/pulls?state=all&sort=created&direction=asc"
        scan(f"prs:{repository_id}", base, "number", max_pr_pages,
             "duplicate_pr_number", "pr_page_budget_exhausted")

    return _bundle(records, warnings, scope_truncated)


def _bundle(records, warnings, scope_truncated):
    return {
        "schema": "g1-pr-inventory-v1",
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "records": records,
        "warnings": warnings,
        "scope_truncated": bool(scope_truncated),
        "limits": list(LIMITS),
    }


def project_pr_inventory(bundle):
    """Build a private descriptor catalog and coverage projection from a frozen bundle."""
    if bundle.get("schema") != "g1-pr-inventory-v1":
        raise ValueError("Unexpected PR inventory schema")
    records = bundle.get("records")
    if not isinstance(records, dict):
        raise ValueError("Missing records")
    for item in records.values():
        if not isinstance(item, dict) or digest(item.get("pages")) != item.get("sha256"):
            raise ValueError("Evidence checksum mismatch")

    warnings = list(bundle.get("warnings") or [])
    account_record = records.get("account")
    account = None
    if account_record and account_record.get("status") == "complete" and account_record.get("pages"):
        source = account_record["pages"][0]
        if isinstance(source, dict) and type(source.get("id")) is int:
            account = {"id": source["id"], "login": source.get("login")}

    owned = records.get("owned") or {"pages": [], "status": "missing", "error": "missing_owned_record"}
    repositories_by_id = {}
    for page in owned.get("pages") or []:
        for item in page:
            if isinstance(item, dict) and type(item.get("id")) is int:
                repositories_by_id.setdefault(item["id"], item)

    descriptors = []
    repositories = []
    for key in sorted(k for k in records if k.startswith("prs:")):
        try:
            repository_id = int(key.split(":", 1)[1])
        except ValueError:
            warnings.append({"reason": "invalid_pr_record_key", "record": key})
            continue
        repository = repositories_by_id.get(repository_id)
        if repository is None:
            warnings.append({"reason": "repository_metadata_missing", "record": key})
            continue
        source_record = records[key]
        versions = {}
        for page in source_record.get("pages") or []:
            for item in page:
                if not isinstance(item, dict) or type(item.get("number")) is not int or item["number"] < 1:
                    warnings.append({"reason": "invalid_pr_descriptor", "record": key})
                    continue
                number = item["number"]
                item_digest = digest(item)
                if number in versions:
                    if versions[number] != item_digest:
                        warnings.append({"reason": "conflicting_pr_descriptor",
                                         "repository_id": repository_id, "number": number})
                    continue
                versions[number] = item_digest
                descriptors.append(_descriptor(repository, repository_id, item, key, source_record))
        repositories.append({
            "repository_id": repository_id,
            "repository": repository.get("full_name"),
            "prs": len(versions),
            "evidence": {
                "record": key,
                "source": source_record.get("source"),
                "sha256": source_record.get("sha256"),
            },
        })

    descriptors.sort(key=lambda d: (d["repository_id"], d["number"]))
    repositories.sort(key=lambda r: r["repository_id"])
    unique_warnings = {digest(w): w for w in warnings}
    partial = (
        bool(bundle.get("scope_truncated"))
        or not account_record
        or account_record.get("status") != "complete"
        or owned.get("status") != "complete"
        or any(item.get("status") != "complete" for item in records.values())
    )
    counts = {
        "repositories": len(repositories),
        "prs": len(descriptors),
        "merged": sum(1 for d in descriptors if d["merged_at"]),
        "open": sum(1 for d in descriptors if d["state"] == "open"),
        "closed_unmerged": sum(1 for d in descriptors
                               if d["state"] == "closed" and not d["merged_at"]),
        "with_body": sum(1 for d in descriptors if isinstance(d["body"], str) and d["body"].strip()),
    }
    return {
        "schema": "g1-pr-inventory-catalog-v1",
        "observed_at": bundle.get("observed_at"),
        "account": account,
        "counts": counts,
        "repositories": repositories,
        "pull_requests": descriptors,
        "coverage": {
            key: {"status": item.get("status"), "error": item.get("error"),
                  "source": item.get("source"), "sha256": item.get("sha256")}
            for key, item in sorted(records.items())
        },
        "warnings": [unique_warnings[k] for k in sorted(unique_warnings)],
        "partial": partial,
        "limits": list(bundle.get("limits") or LIMITS),
    }


def _descriptor(repository, repository_id, item, record_key, source_record):
    user = item.get("user") if isinstance(item.get("user"), dict) else {}
    base = item.get("base") if isinstance(item.get("base"), dict) else {}
    head = item.get("head") if isinstance(item.get("head"), dict) else {}
    labels = item.get("labels") if isinstance(item.get("labels"), list) else []
    return {
        "repository": repository.get("full_name"),
        "repository_id": repository_id,
        "number": item["number"],
        "title": item.get("title"),
        "body": item.get("body"),
        "state": item.get("state"),
        "draft": item.get("draft"),
        "created_at": item.get("created_at"),
        "updated_at": item.get("updated_at"),
        "closed_at": item.get("closed_at"),
        "merged_at": item.get("merged_at"),
        "author_login": user.get("login"),
        "author_association": item.get("author_association"),
        "base_ref": base.get("ref"),
        "head_ref": head.get("ref"),
        "head_sha": head.get("sha"),
        "merge_commit_sha": item.get("merge_commit_sha"),
        "comments": item.get("comments"),
        "review_comments": item.get("review_comments"),
        "commits": item.get("commits"),
        "additions": item.get("additions"),
        "deletions": item.get("deletions"),
        "changed_files": item.get("changed_files"),
        "labels": [label.get("name") for label in labels if isinstance(label, dict)],
        "html_url": item.get("html_url"),
        "evidence": {
            "record": record_key,
            "source": source_record.get("source"),
            "sha256": source_record.get("sha256"),
        },
    }

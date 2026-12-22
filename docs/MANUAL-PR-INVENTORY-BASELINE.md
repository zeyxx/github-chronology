# Manual PR descriptor inventory — baseline (2026-12-21)

Status: dated observation and candidate manual method. Not an architecture decision, not a complete corpus, and not implementation validation. Private provider content stays outside Git; only generic code, synthetic fixtures and non-sensitive aggregate receipts may be committed.

## Scope observed

- Owner: `zeyxx`; owned non-fork repositories only (36 repositories, 21 with at least one pull request).
- Source: GitHub REST pull-request list endpoint, `state=all`, `per_page=100`, `sort=created`, `direction=asc`, paginated until a page has fewer than 100 items.
- Fields captured per PR: repository, number, title, body, state, draft flag, created/updated/closed/merged timestamps, author login/association, base/head refs, head/merge SHAs, comment/review/commit/file counts, labels, HTML URL.
- Result: 985 PRs (838 merged, 60 open, 87 closed unmerged; 977 with non-empty bodies), created from 2025-10-21 to 2026-12-21. 41 REST requests, 0 errors, rate usage 14 -> 55. Private raw pages: 41 files, 16,413,001 bytes; normalized JSONL: 2,281,957 bytes. The run is a manual baseline, not a provider-complete inventory.

## Manual method

1. Enumerate repositories with `gh repo list zeyxx --json ...`, keep `isFork=false`; forks are not treated as owned projects.
2. For each repository, fetch every page of the PR list endpoint above; stop on a short page. Use a hard page cap and record `partial` explicitly rather than guessing completeness.
3. Store every raw response page privately (`0700` directories, `0600` files) and record its SHA-256, byte count, page number and count. Never print or commit bodies.
4. Normalize one JSON object per PR into a private JSONL file; keep a manifest with snapshot time, scope, API budget, per-repository counts, page digests, error/partial status and aggregate totals.
5. Analyze structure programmatically (section headings, checkboxes, qualification/authority/test markers) over the private snapshot; publish only non-sensitive aggregate summaries.
6. Keep current state distinct from event history: one snapshot is not an edit/comment/review timeline.

Reproductory one-off scripts were kept with the private snapshot; they are not a substitute for the project's collector architecture.

## Non-sensitive aggregate findings

- 699 of 985 PRs had Markdown section headings (2,516 headings, 141 distinct headings occurring at least twice); 285 had checkboxes (1,234 total).
- Frequent headings: `summary` 379, `test plan` 229, `verification` 109, `what` 80, `why` 43, `scope` 34, `changes` 30, `problem` 30, `proof` 28, `gates` 23, `validation` 22.
- Literal qualification markers were much rarer than generic test/verification terms: `qualification` appeared in 65 bodies, `BLOCKED` in 65, read-back/relecture in 75, `NON EXÉCUTÉ` in 8. Generic test/verification vocabulary appears in most PR bodies.

## Limits and unknowns

- PR descriptors only: comments, reviews, thread resolution, check runs, workflow jobs, commits, file lists/diffs, deployments and issues were not collected.
- Current provider state, not full event history; edits and deletions before snapshot are invisible.
- Owned non-fork repositories only; external contributions, forks and other providers are unobserved.
- Pagination stability and provider caps cannot be proven transactionally; we stop on a short page and record a cap/error as partial. No signed receipts; SHA-256 covers received page bytes, not provider authenticity.
- The manual run used GitHub CLI authentication and a local private directory; it made no writes to GitHub and did not run the existing `github-chronology` branch collectors.
- Digest scope matters: existing branch probes hash canonical decoded JSON records, while this baseline hashes raw response page bytes; neither proves provider completeness or truth.

## Follow-up boundary

This baseline supplies one measured resource row for issue #2 (bulk PR-list coverage) and a privacy-safe manual procedure. It does not select acquisition architecture, satisfy the G0 archive/Git-DAG benchmark, or complete A01/A02 exit criteria. Integration candidate: adapt the method into the existing collector branches as a bounded, resumable descriptor pass with private manifest and explicit coverage; keep forks/external contributions and event timelines as separate scopes.

# GitHub Chronology — PoUW Observatory

A local-first, evidence-driven observatory of useful work across seven scales, from artifact to identity. It combines historical reconstruction and continuous event ingestion with transparent measurements, goal-relative gap analysis and reversible projections.

**North star:** maximize users' factual visibility into what they produce, its effects and evolution; reveal blind spots and gaps against explicit objectives, so effort can be directed toward useful improvement.

Start with [product](docs/specs/S00-product.md), [domain](docs/specs/S01-domain.md), [evidence](docs/specs/S02-evidence.md) and [first use case](docs/use-cases/UC-001-observe-pr.md). [Delivery method](docs/METHOD.md) and [architecture candidate](docs/adr/0001-architecture.md).

Status: proposed G0 foundations; no deployed observatory or verified complete acquisition. PR #1 is an acquisition experiment, not the product architecture. Issue #2 investigates acquisition strategies; archive availability does not block the first vertical slice.

Code and generic specifications may be public. Corpus, personal goals, private source material and third-party data stay private by default. GitHub and other providers remain source authorities. No judgment grants execution authority or rates intrinsic human worth.

## Local cockpit integration experiment

The `integration/cockpit-evidence` branch combines the G1 domain with the V0 acquisition store and scan in `chronology.collector`. `chronology.window` adapts bounded consumer reads to that store. Its JSONL transport accepts decoded provider responses, so its page hashes cover canonical JSON rather than original HTTP bytes. The original V0 HTTP collector can retain raw response bytes. Neither hash is a signed receipt.

The window uses memory by default. Set `TALARIA_CHRONOLOGY_CORPUS` to an absolute private directory outside Git to opt into SQLite persistence. The caller must supply the numeric repository ID. The corpus may contain full private comments and other source data; establish retention, backup and access policy before using it with real data. No corpus belongs in Git.

Verify a stored page without printing its content from this checkout.

```sh
PYTHONPATH=src python3 -m chronology.evidence --corpus /private/corpus --repo-id 42 --sha256 HASH
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

`--show` explicitly prints the private stored content. Verification checks the stored bytes against the digest and repository association. It does not authenticate GitHub or prove the claim true. G1 PR-specific projection remains separate from the cockpit presentation mapping.

## Bounded owned PR descriptor inventory

`chronology.cli pr-inventory` adapts the manual owned-repository PR baseline for reuse. It lists the authenticated account's owned repositories, keeps only repositories with `fork` explicitly `false`, and stores bounded current PR list pages plus a private descriptor catalog (titles, bodies, lifecycle metadata, coverage). Owned-list pages, repository count, per-repo pages and duplicate identities are bounded or flagged partial; exit 2 when coverage is partial. Digests cover canonical decoded JSON pages, not raw HTTP bytes. Repositories with unknown fork status are skipped with a warning. No comments, reviews, checks, diffs, issues, forks or timelines are collected; provider state is not an atomic snapshot. The catalog contains private bodies: keep it outside Git and never print or commit it. See `docs/use-cases/G1-RUN.md` and `docs/MANUAL-PR-INVENTORY-BASELINE.md`.

## Acquisition benchmark probe

`tools/benchmark_sources.py` is the read-only V0 acquisition probe ported for G0 measurements: alternate full and blobless Git mirror clones in a private directory outside Git, compare captured commit graphs and refs, or inventory a native tar archive by category and size without extracting it or printing member names. Results are JSON on stdout; temporary clones are removed. It needs authenticated `git` for clone measurements; archive inventory is offline. It is a measurement tool, not an archive downloader, architecture decision or proof of complete coverage. See `docs/use-cases/G1-RUN.md`.

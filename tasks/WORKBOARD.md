# bundlestore Workboard

> **Status:** Active Development
> **Last Sync:** 2026-12-04

## 0. Focus Queue

<!-- WORKBOARD:NOW:START -->
- **[`261204-replace-seq-with-timestamp-hash-ordering`]** Journal entries are ordered deterministically by `(timestamp, new_oid, entry_id)` (independent of local `seq` guesses). `Manifest` tracks `compacted_e...
<!-- WORKBOARD:NOW:END -->

## 1. Relationship Tree

<!-- WORKBOARD:RELATIONSHIP_ROOTS:START -->
`260923-storage-schema-journal`
`260923-compaction-consolidation-engine`
<!-- WORKBOARD:RELATIONSHIP_ROOTS:END -->

<!-- WORKBOARD:RELATIONSHIP_TREE:START -->
- Warning: root `260923-storage-schema-journal` not rendered (closed task).
- Warning: root `260923-compaction-consolidation-engine` not rendered (closed task).
<!-- WORKBOARD:RELATIONSHIP_TREE:END -->

## 2. Inbox

<!-- WORKBOARD:INBOX:START -->
- _Inbox is empty._
<!-- WORKBOARD:INBOX:END -->

## 3. Recent Closures

<!-- WORKBOARD:CLOSED:START -->
- **[`261204-disconnected-root-history-divergence`]** - `uv run pytest`: 53 passed with 100.00% statement and branch coverage (682 statements, 188 branches, 0 missing).
- **[`261204-concurrent-push-race-and-stress`]** - `uv run pytest`: 56 passed with 100.00% statement and branch coverage (693 statements, 192 branches, 0 missing).
- **[`261204-concurrent-compaction-worm-manifest`]** - `uv run pytest`: 63 passed with 100.00% statement and branch coverage (768 statements, 206 branches, 0 missing).
- **[`261204-cloud-sync-lag-partial-order`]** - `uv run pytest`: 60 passed with 100.00% statement and branch coverage (718 statements, 202 branches, 0 missing).
- **[`260923-storage-schema-journal`]** - `uv run pytest`: 17 passed in 0.38s with 100.00% statement and branch coverage (205 statements, 42 branches, 0 missing
- **[`260923-scaffold-project-disciplines`]** - `uvt run pytest`: 1 passed in 0.02s with 100.00% statement and branch coverage (`--cov-fail-under=100`).
- **[`260923-remote-helper-wire-protocol`]** - `uv run pytest`: 40 passed in 0.84s with 100.00% statement and branch coverage (534 statements, 140 branches, 0 missin
- **[`260923-multi-client-bdd-scenarios`]** - `uv run pytest tests/test_bdd_sync.py -v`: 4/4 scenarios passed.
- **[`260923-compaction-consolidation-engine`]** - `uv run pytest`: 51 passed in 3.70s with 100.00% statement and branch coverage (682 statements, 188 branches, 0 missin
- **[`260923-bundle-emission-ingress`]** - `uv run pytest`: 26 passed in 0.53s with 100.00% statement and branch coverage (302 statements, 76 branches, 0 missing
<!-- WORKBOARD:CLOSED:END -->

# bundlestore Workboard

> **Status:** Active Development
> **Last Sync:** 2026-12-14

## 0. Focus Queue

<!-- WORKBOARD:NOW:START -->
- **[`261214-incremental-deltas-and-auto-compact`]** `minor_compaction()` excludes both `base_snapshot` OIDs and existing active `deltas/` tips (`^base_oids ^delta_tips .. reconciled_refs`), producing st...
- **[`261214-no-software-drop-in-bundle-mode`]** A dedicated `drop/` directory in the store layout accepts raw `.bundle` files created with plain `git bundle create` (no `journal/*.json` required fro...
- **[`261214-store-capability-negotiation-and-upgrade`]** Clients can read and participate in both `schema_version = 1` stores (legacy-compatible mode) and `schema_version = 2` stores (capability-negotiated m...
- **[`261214-worm-compaction-and-grace-period-gc`]** Under the `worm-gc` capability (enabled via `bundlestore upgrade` / new v2 stores), compaction is strictly additive: `major_compaction()` writes `snap...
<!-- WORKBOARD:NOW:END -->

## 1. Relationship Tree

<!-- WORKBOARD:RELATIONSHIP_ROOTS:START -->
`261214-store-capability-negotiation-and-upgrade`
`261214-no-software-drop-in-bundle-mode`
<!-- WORKBOARD:RELATIONSHIP_ROOTS:END -->

<!-- WORKBOARD:RELATIONSHIP_TREE:START -->
- `261214-store-capability-negotiation-and-upgrade`: Clients can read and participate in both `schema_version = 1` stores (legacy-compatible mode) and `schema_version = 2` stores (capability-negotiated m... (blocks `261214-worm-compaction-and-grace-period-gc`, `261214-incremental-deltas-and-auto-compact`; related `261214-no-software-drop-in-bundle-mode`, `261204-replace-seq-with-timestamp-hash-ordering`)
- `261214-no-software-drop-in-bundle-mode`: A dedicated `drop/` directory in the store layout accepts raw `.bundle` files created with plain `git bundle create` (no `journal/*.json` required fro... (related `261214-store-capability-negotiation-and-upgrade`, `261214-worm-compaction-and-grace-period-gc`, `261214-incremental-deltas-and-auto-compact`)
<!-- WORKBOARD:RELATIONSHIP_TREE:END -->

## 2. Inbox

<!-- WORKBOARD:INBOX:START -->
- _Inbox is empty._
<!-- WORKBOARD:INBOX:END -->

## 3. Recent Closures

<!-- WORKBOARD:CLOSED:START -->
- **[`261204-replace-seq-with-timestamp-hash-ordering`]** - `env NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost uv run pytest`: 68 passed with 100.00% statement and br
- **[`261204-disconnected-root-history-divergence`]** - `uv run pytest`: 53 passed with 100.00% statement and branch coverage (682 statements, 188 branches, 0 missing).
- **[`261204-concurrent-push-race-and-stress`]** - `uv run pytest`: 56 passed with 100.00% statement and branch coverage (693 statements, 192 branches, 0 missing).
- **[`261204-concurrent-compaction-worm-manifest`]** - `uv run pytest`: 63 passed with 100.00% statement and branch coverage (768 statements, 206 branches, 0 missing).
- **[`261204-cloud-sync-lag-partial-order`]** - `uv run pytest`: 60 passed with 100.00% statement and branch coverage (718 statements, 202 branches, 0 missing).
- **[`260923-storage-schema-journal`]** - `uv run pytest`: 17 passed in 0.38s with 100.00% statement and branch coverage (205 statements, 42 branches, 0 missing
- **[`260923-scaffold-project-disciplines`]** - `uvt run pytest`: 1 passed in 0.02s with 100.00% statement and branch coverage (`--cov-fail-under=100`).
- **[`260923-remote-helper-wire-protocol`]** - `uv run pytest`: 40 passed in 0.84s with 100.00% statement and branch coverage (534 statements, 140 branches, 0 missin
- **[`260923-multi-client-bdd-scenarios`]** - `uv run pytest tests/test_bdd_sync.py -v`: 4/4 scenarios passed.
- **[`260923-compaction-consolidation-engine`]** - `uv run pytest`: 51 passed in 3.70s with 100.00% statement and branch coverage (682 statements, 188 branches, 0 missin
<!-- WORKBOARD:CLOSED:END -->

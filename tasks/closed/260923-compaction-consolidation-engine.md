Filed as: 260923-compaction-consolidation-engine
FKA:
AKA: compaction; consolidation; sstable squash
Legacy index:

keywords: store, compaction, implementation, active, performance

Parent:
Depends on: `260923-storage-schema-journal`; `260923-bundle-emission-ingress`
Blocks:
Blocked by:
Related:

# Minor & Major Compaction Consolidation Engine

Implement minor compaction (squashing incoming/ and linear deltas into consolidated delta files) and major compaction (consolidating into a single snapshot base bundle and updating manifest).

## Current Reality
Minor and major compaction engine implemented in `src/bundlestore/compaction.py`, exposed via `bundlestore compact [--major] <store-path>` CLI, and fully verified with 100% test coverage.

## Desired Reality
1. `src/bundlestore/compaction.py`:
   - `minor_compaction(store)`: consolidates pending items in `incoming/` into validated `deltas/` bundles, appends new journal entries, and safely retires ingress files.
   - `major_compaction(store)`: merges snapshot, all deltas, and incoming bundles into a unified `snapshots/base-<date>-<hash>.bundle` and updates `manifest.json`.
2. CLI command: `bundlestore compact [--major] <store-path>`.
3. 100% statement and branch test coverage in `tests/test_compaction.py` and across the repository.

## Gap Analysis
Complete. Both minor and major compaction algorithms are implemented, tested, and integrated with the CLI and storage layer.

## Known Facts / Assumptions / Unknowns
- Compaction runs lock-free against temporary bare Git repositories, writes bundles to `.tmp` files first, and atomically replaces targets.
- Major compaction atomically updates `manifest.json` with the new base snapshot, reconciled refs, and last journal sequence, then safely deletes retired deltas, incoming bundles, and prior base snapshots.

## Investigations
Ensured coverage of edge cases: empty incoming pools, missing base snapshot files, unreferenced stores, failed bundle repack cleanup, and direct major compaction with pending incoming bundles.

## Models / Forecasts / Risks
Compaction prevents unbounded accumulation of small bundle files over cloud storage while ensuring reader safety through immutable bundle generation and atomic file swaps.

## Transformations
- Created `src/bundlestore/compaction.py` implementing `minor_compaction` and `major_compaction`.
- Updated `src/bundlestore/cli.py` to add the `compact` sub-command with `--major` option.
- Created `tests/test_compaction.py` testing minor and major compaction workflows, error handling, atomic recovery, and CLI ergonomics.

## Evidence
- `uv run pytest`: 51 passed in 3.70s with 100.00% statement and branch coverage (682 statements, 188 branches, 0 missing).
- `uv run ruff check .`: All checks passed.
- `uv run ruff format --check .`: All files formatted.
- `uv run mypy src tests`: Success: no issues found in 13 source files.
- `python3 tasks/scripts/sync_workboard.py`: Synced workboard.

## Decisions
- Major compaction consolidates both deltas and any pending incoming bundles directly, updating the base snapshot in `snapshots/` and retiring squashed files.
- Minor compaction creates linear incremental delta bundles in `deltas/` and records compaction journal entries.

## Open Fronts
None. All roadmap slices (1 through 5) are complete.

## Next Actions
Project roadmap complete.

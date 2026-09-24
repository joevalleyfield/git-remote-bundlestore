Filed as: 260923-compaction-consolidation-engine
FKA:
AKA: compaction; consolidation; sstable squash
Legacy index:

keywords: store, compaction, implementation, active, performance

Parent:
Depends on: `260923-storage-schema-journal`; `260923-bundle-emission-ingress`
Blocks:
Blocked by: `260923-storage-schema-journal`; `260923-bundle-emission-ingress`
Related:

# Minor & Major Compaction Consolidation Engine

Implement minor compaction (squashing incoming/ and linear deltas into consolidated delta files) and major compaction (consolidating into a single snapshot base bundle and updating manifest).

## Current Reality
Store layout defines `incoming/`, `deltas/`, and `snapshots/`, but compaction logic is not yet implemented.

## Desired Reality
1. `src/bundlestore/compaction.py`:
   - `minor_compaction(store)`: consolidates pending items in `incoming/` into validated `deltas/` bundles, appends new journal entries, and safely retires ingress files.
   - `major_compaction(store)`: merges snapshot and all deltas into a unified `snapshots/base-<date>-<hash>.bundle` and updates `manifest.json`.
2. CLI command: `bundlestore compact [--major] <store-path>`.
3. 100% test coverage in `tests/test_compaction.py`.

## Gap Analysis
Implement bundle squashing using temporary bare repository unpack/repack steps.

## Known Facts / Assumptions / Unknowns
- Compaction must be safe for concurrent readers: old bundles are archived or retained until no longer needed.

## Investigations
None.

## Models / Forecasts / Risks
Compaction operations must maintain atomicity so an interrupted compaction never corrupts existing state.

## Transformations
Create `src/bundlestore/compaction.py`, add CLI subcommands, and tests in `tests/test_compaction.py`.

## Evidence
- `uv run pytest tests/test_compaction.py --cov=bundlestore.compaction` passes with 100% statement and branch coverage.

## Decisions
TBD.

## Open Fronts
None.

## Next Actions
Execute as Slice 5.

Filed as: 260923-storage-schema-journal
FKA:
AKA: storage schema; journal parser; manifest
Legacy index:

keywords: store, journal, implementation, active, contract

Parent:
Depends on:
Blocks: `260923-bundle-emission-ingress`; `260923-remote-helper-wire-protocol`
Blocked by:
Related: `260923-compaction-consolidation-engine`

# Storage Schema, Manifest & Journal Log Engine

Implement the core LSM-tree directory structure, atomic manifest reader/writer, and append-only journal record serialization/parsing for bundlestore.

## Current Reality
The repository contains initial scaffolding and test infrastructure, but no storage or journal models exist.

## Desired Reality
1. `src/bundlestore/store.py` provides:
   - `BundleStore`: directory manager initializing `<store>/` layout (`manifest.json`, `journal/`, `snapshots/`, `deltas/`, `incoming/`).
   - `Manifest`: typed model representing base snapshot, tip generations, and active ref mappings.
   - `JournalEntry`: append-only generation entry recording pushed bundles, base commit, target commit, ref name, client ID, and timestamp.
   - Atomic reader and writer functions adhering strictly to WORM invariants.
2. Full unit test coverage in `tests/test_store.py` maintaining 100% statement and branch coverage.

## Gap Analysis
Need to specify data structures in Python dataclasses, implement validation, directory initialization, and serialization routines.

## Known Facts / Assumptions / Unknowns
- Strictly Python 3.10+ standard library (`dataclasses`, `json`, `pathlib`, `uuid`, `datetime`).
- No mutation of existing journal files.

## Investigations
None.

## Models / Forecasts / Risks
Ensure JSON serialization is deterministic (`sort_keys=True`) for cross-platform consistency.

## Transformations
Create `src/bundlestore/store.py` and `tests/test_store.py`.

## Evidence
- `uv run pytest tests/test_store.py --cov=bundlestore.store` passes with 100% statement and branch coverage.
- Linter and type check pass cleanly.

## Decisions
- Manifest uses schema versioning (`schema_version: 1`).

## Open Fronts
None.

## Next Actions
Implement `BundleStore` and `JournalEntry` models and tests.

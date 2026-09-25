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
The storage layer in `src/bundlestore/store.py` is implemented and verified.

## Desired Reality
1. `src/bundlestore/store.py` provides:
   - `BundleStore`: directory manager initializing `<store>/` layout (`manifest.json`, `journal/`, `snapshots/`, `deltas/`, `incoming/`).
   - `Manifest`: typed model representing base snapshot, tip generations, and active ref mappings.
   - `JournalEntry`: append-only generation entry recording pushed bundles, base commit, target commit, ref name, client ID, and timestamp.
   - Atomic reader and writer functions adhering strictly to WORM invariants.
   - Deterministic ref reconciliation algorithm with divergent ref branching (`refs/heads/<ref>-diverged-<client>-<short-oid>`).
2. Full unit test coverage in `tests/test_store.py` maintaining 100% statement and branch coverage.

## Gap Analysis
Complete. All models, directory managers, and reconciliation mechanisms implemented and tested.

## Known Facts / Assumptions / Unknowns
- Strictly Python 3.10+ standard library (`dataclasses`, `json`, `pathlib`, `uuid`, `datetime`, `os`).
- No mutation of existing journal files (WORM enforced with overwrite prevention).

## Investigations
Verified that `os.replace` provides atomic updates for `manifest.json` and incoming bundles.

## Models / Forecasts / Risks
Deterministic sort order on journal files `(seq, timestamp, entry_id)` guarantees identical ref reconciliation across independent machines.

## Transformations
- Created `src/bundlestore/store.py` with `StoreError` hierarchy, `Manifest`, `JournalEntry`, and `BundleStore`.
- Created comprehensive test suite in `tests/test_store.py`.

## Evidence
- `uv run pytest`: 17 passed in 0.38s with 100.00% statement and branch coverage (205 statements, 42 branches, 0 missing).
- `uv run ruff check .`: All checks passed.
- `uv run ruff format --check .`: 16 files already formatted.
- `uv run mypy src tests`: Success: no issues found in 4 source files.
- `python3 tasks/scripts/sync_workboard.py`: Updated workboard.

## Decisions
- Used `schema_version = 1` for `Manifest`.
- Divergent pushes generate `f"{entry.ref_name}-diverged-{entry.client_id}-{entry.new_oid[:8]}"` to avoid overwriting conflicting heads and allow Git merge resolution.
- WORM invariant strictly enforced: `record_journal_entry` and `write_incoming_bundle` raise `StoreError` if target already exists.

## Open Fronts
None.

## Next Actions
Proceed to Slice 2: Git bundle generation & ingress unbundling (`260923-bundle-emission-ingress`).

Filed as: 260923-multi-client-bdd-scenarios
FKA:
AKA: bdd scenarios; multi-client acceptance; sync test suite
Legacy index:

keywords: remote-helper, store, implementation, active, usability

Parent:
Depends on: `260923-remote-helper-wire-protocol`
Blocks:
Blocked by:
Related: `260923-compaction-consolidation-engine`

# Multi-Client Concurrent Push & Fetch BDD Acceptance Suite

Implement BDD acceptance scenarios using `pytest-bdd` simulating multi-client concurrent pushes over cloud-synced folders, sync lag, and deterministic divergence resolution.

## Current Reality
The BDD acceptance test suite in `tests/features/multi_client_sync.feature` and step definitions in `tests/test_bdd_sync.py` are implemented and verified.

## Desired Reality
1. `tests/features/multi_client_sync.feature`:
   - Two clients pushing to the same remote folder.
   - Pushes from distinct branches syncing cleanly.
   - Concurrent pushes from the same base resolving without corruption or lost commits.
   - Clean branch divergence exposure and merge resolution.
2. Step definitions in `tests/test_bdd_sync.py` executing actual `git push` and `git pull` operations using the `bundlestore::` helper.
3. 100% test coverage and clean pass.

## Gap Analysis
Complete. All 4 BDD acceptance scenarios pass against real Git repositories and cloud storage folders.

## Known Facts / Assumptions / Unknowns
- Temporary test harness injects `git-remote-bundlestore` into `$PATH` so Git executes the remote helper binary natively.
- Concurrent pushes from the same base resolve to `refs/heads/<branch>-diverged-<client>-<oid>` which can be fetched and merged.

## Investigations
Discovered that during concurrent pushes where a client pushes without having fetched another client's tip, the local client creates a thin bundle relative to its local remote-tracking base, preserving thin bundle efficiency while preventing `bad object` errors.

## Models / Forecasts / Risks
Guarantees zero repository lock contention and zero corrupt ref overwrites across distributed cloud drives.

## Transformations
- Created `tests/features/multi_client_sync.feature`.
- Created `tests/test_bdd_sync.py` with multi-client test harness.
- Enhanced `src/bundlestore/remote_helper.py` to resolve tracking base during concurrent out-of-order pushes.

## Evidence
- `uv run pytest tests/test_bdd_sync.py -v`: 4/4 scenarios passed.
- `uv run pytest`: 45 passed in 2.97s with 100.00% statement and branch coverage (560 statements, 148 branches, 0 missing).
- `uv run ruff check .`: All checks passed.
- `uv run ruff format --check .`: 23 files already formatted.
- `uv run mypy src tests`: Success: no issues found in 11 source files.
- `python3 tasks/scripts/sync_workboard.py`: Updated workboard.

## Decisions
- When pushing concurrently without the remote's latest tip, remote helper checks the local tracking ref (`refs/remotes/<remote>/<branch>`) as the incremental base.

## Open Fronts
None.

## Next Actions
Proceed to Slice 5: Minor & Major Compaction Consolidation Engine (`260923-compaction-consolidation-engine`).

Filed as: 260923-multi-client-bdd-scenarios
FKA:
AKA: bdd scenarios; multi-client acceptance; sync test suite
Legacy index:

keywords: remote-helper, store, implementation, active, usability

Parent:
Depends on: `260923-remote-helper-wire-protocol`
Blocks:
Blocked by: `260923-remote-helper-wire-protocol`
Related: `260923-compaction-consolidation-engine`

# Multi-Client Concurrent Push & Fetch BDD Acceptance Suite

Implement BDD acceptance scenarios using `pytest-bdd` simulating multi-client concurrent pushes over cloud-synced folders, sync lag, and deterministic divergence resolution.

## Current Reality
No BDD scenarios or multi-client simulations exist.

## Desired Reality
1. `tests/features/multi_client_sync.feature`:
   - Two clients pushing to the same remote folder.
   - Pushes from distinct branches syncing cleanly.
   - Concurrent pushes from the same base resolving without corruption or lost commits.
   - Reconnection after sync delay / out-of-order file delivery.
2. Step definitions in `tests/test_bdd_sync.py` executing actual `git push` and `git pull` operations using the `bundlestore::` helper.
3. 100% test coverage and clean pass.

## Gap Analysis
Write Gherkin feature scenarios and test harnesses using temporary directories as cloud sync stores.

## Known Facts / Assumptions / Unknowns
- Simulates file arrival order and concurrency in test temp directories.

## Investigations
None.

## Models / Forecasts / Risks
Ensure subprocess execution uses the virtualenv `$PATH` so `git-remote-bundlestore` is resolvable by Git.

## Transformations
Create `tests/features/multi_client_sync.feature` and `tests/test_bdd_sync.py`.

## Evidence
- `uv run pytest tests/test_bdd_sync.py` passes all scenarios.

## Decisions
TBD.

## Open Fronts
None.

## Next Actions
Execute after wire protocol is complete.

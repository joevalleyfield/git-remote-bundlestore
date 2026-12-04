Filed as: 261204-concurrent-push-race-and-stress
FKA:
AKA: parallel push stress test; hostile concurrency; seq collision; compaction race
Legacy index:

keywords: store, journal, compaction, remote-helper, hardening, active, correctness

Parent:
Depends on:
Blocks:
Blocked by:
Related: `261204-cloud-sync-lag-partial-order`, `261204-disconnected-root-history-divergence`

# Parallel Push Races, Sequence Collisions, and Hostile Stress Tests

Add hostile/stress concurrency tests for simultaneous multi-client pushes and compaction, and harden sequence assignment, repeated divergence, and compaction safety under race conditions.

## Current Reality
- Existing tests in `tests/test_store.py` and `tests/test_bdd_sync.py` execute pushes sequentially in a single process.
- `next_journal_seq()` computes `max(e.seq) + 1`, so two clients pushing concurrently without syncing first will claim the same `seq`; `list_journal_entries()` breaks ties via `(seq, timestamp, entry_id)`.
- `minor_compaction()` and `major_compaction()` read `reconcile_refs()`, unbundle `incoming/`, and then unlink `incoming/` files without checking if new bundles arrived mid-compaction.
- Repeated divergent pushes from the same `client_id` or rapid multi-client races are not stress-tested.

## Desired Reality
- A hostile concurrency test suite exercises N-client parallel/interleaved pushes (using subprocesses/threads), `seq` collisions, repeated divergences, and concurrent compaction.
- `reconcile_refs()` and `compaction.py` are proven not to lose commits, corrupt refs, or delete uncompacted `incoming/` bundles under concurrent activity.

## Gap Analysis
- No multi-process / multi-thread stress tests exist.
- `minor_compaction()` / `major_compaction()` unlinks `store.list_bundles("incoming")` at the end—need to verify it only deletes the exact `incoming` list it actually unbundled, and that journal entries created mid-compaction are preserved.
- Need to verify repeated divergence from the same `client_id` on the same branch produces distinct, non-colliding `-diverged-` refs (since `<new_oid[:8]>` differentiates commits, though identical-prefix collisions or force-pushes should be checked).

## Known Facts / Assumptions / Unknowns
- **Fact**: `BundleStore.record_journal_entry()` writes `<seq>-<client>-<entry_id[:8]>.json`, so same-`seq` entries from different clients or pushes do not collide on filename.
- **Fact**: `minor_compaction` already iterates `incoming = store.list_bundles("incoming")` captured at the start and unlinks `for inc_path in incoming:` at the end, which avoids deleting newly-arrived files—but `major_compaction` calls `store.list_bundles("incoming")` *again* at line 175 when cleaning up, which could delete an `incoming` bundle written during `create_bundle()`!

## Investigations
- Fix `major_compaction()` cleanup at `src/bundlestore/compaction.py:175` so it only deletes the `incoming` and `deltas` snapshots captured before `create_bundle()`.
- Design randomized/interleaved multi-client stress tests (e.g., N clients pushing concurrently, asserting zero lost commits and deterministic final convergence after merge).

## Models / Forecasts / Risks
- **Risk**: `major_compaction()` calling `store.list_bundles("incoming")` a second time during cleanup is a real data-loss race if a client pushes while major compaction is running.

## Transformations
- Fix `major_compaction()` retired-bundle cleanup to track the exact files processed.
- Add parallel/hostile concurrency stress tests in `tests/`.

## Evidence
- `uv run pytest` passes with 100% statement and branch coverage.
- Stress tests pass across repeated runs without lost commits or ref corruption.

## Decisions

## Open Fronts

## Next Actions
- [ ] Fix `major_compaction()` in `src/bundlestore/compaction.py` so cleanup only unlinks the exact `deltas` and `incoming` files it actually unbundled.
- [ ] Add multi-process parallel push stress tests (including `seq` collisions and repeated divergences).
- [ ] Add concurrent push + compaction race tests.

Filed as: 261204-concurrent-compaction-worm-manifest
FKA:
AKA: concurrent major compaction; WORM manifest; peer compaction race; premature deletion
Legacy index:

keywords: store, compaction, hardening, active, correctness, contract

Parent:
Depends on:
Blocks:
Blocked by:
Related: `261204-cloud-sync-lag-partial-order`, `261204-concurrent-push-race-and-stress`

# Peer-Safe Concurrent Compaction and WORM Manifest

Eliminate the mutable `manifest.json` single-writer assumption so multiple peers can run `minor_compaction()` / `major_compaction()` concurrently or under cloud sync lag without conflicted copies, regressed `last_journal_seq`, or premature deletion of bundles still needed by lagged peers.

## Current Reality
- `incoming/`, `deltas/`, `snapshots/`, and `journal/` are WORM, but `manifest.json` is mutated in place via `os.replace()` (`BundleStore.write_manifest()`).
- In a peer-to-peer cloud-synced folder with no central coordinator, two peers running `major_compaction()` concurrently both overwrite `manifest.json`—risking cloud-sync conflict copies (`manifest (conflicted copy).json`), `last_journal_seq` regression if an older compaction overwrites a newer one, and orphaned `snapshots/*.bundle` files.
- `major_compaction()` immediately unlinks retired `deltas/`, `incoming/`, and old `snapshots/` bundles; if cloud sync propagates deletions before the new `snapshots/base-*.bundle` and `manifest.json` finish syncing, other peers see missing objects.
- `tests/test_concurrency_stress.py` does not yet test simultaneous multi-peer `major_compaction()` or compaction under sync lag.

## Desired Reality
- Manifest state is peer-safe under concurrent writes and cloud sync lag (e.g., append-only/WORM manifest generation records or monotonic mergeable manifest epochs where `read_manifest()` deterministically selects the highest `(last_journal_seq, timestamp, ...)` whose `base_snapshot` actually exists on disk).
- Concurrent `major_compaction()` runs from two peers converge deterministically without losing commits, regressing `last_journal_seq`, or breaking `fetch` when deletions/creations sync out of order.
- Stress tests exercise simultaneous multi-peer `major_compaction()` and compaction under simulated sync lag.

## Gap Analysis
- Decide whether to replace or supplement `manifest.json` with WORM manifest generations (e.g., `manifests/<seq>-<client>-<id>.json` or keeping `manifest.json` as a fallback/bootstrap while preferring WORM manifest records).
- Define safe retention/GC window or tombstone policy for retiring old `snapshots/`, `deltas/`, and `incoming/` bundles so lagged peers don't lose needed objects mid-sync (or fail/retry cleanly until the new snapshot arrives).
- Add multi-peer concurrent compaction + sync-lag stress tests.

## Known Facts / Assumptions / Unknowns
- **Fact**: There is no privileged server or storage-closer peer; every peer is equal and writes through async document sync.
- **Assumption**: Cloud sync engines preserve distinct WORM filenames cleanly, whereas mutating a single `manifest.json` from two peers produces conflicted copies or silent last-writer-wins overwrites.
- **Unknown**: Backward compatibility requirements with existing `manifest.json`-only stores (e.g., `BundleStore.load_store()` can read both `manifest.json` and `manifests/*.json`).

## Investigations
- Evaluate WORM `manifests/` generation log + monotonic selection (`max` over valid `base_snapshot` entries present on disk) vs. keeping `manifest.json` updated as a convenience pointer.
- Evaluate two-phase / grace-period retirement (or explicit `bundlestore gc`) vs. immediate deletion in `major_compaction()`.

## Models / Forecasts / Risks
- **Risk**: Immediate `unlink()` of `incoming/` / `deltas/` / old `snapshots/` by Peer A while Peer B hasn't synced `base_A.bundle` yet will transiently fail Peer B's `fetch` until `base_A.bundle` arrives (which `handle_fetch` already surfaces as `sync incomplete`, though `Base snapshot bundle missing` in `compaction.py` should also be clearly retryable).
- **Risk**: If Peer A compacts `seq 1..5` and Peer B simultaneously compacts `seq 1..3`, a WORM manifest selector that prefers highest `last_journal_seq` (whose `base_snapshot` exists on disk) prevents Peer B from regressing the store back to `seq 3`.

## Transformations
- Update `README.md` (RDD) with the peer-safe WORM manifest & compaction retention contract.
- Implement WORM manifest generations / monotonic selection in `store.py` and `compaction.py`.
- Add simultaneous multi-peer `major_compaction()` and compaction-under-sync-lag stress tests.

## Evidence
- `uv run pytest`: 63 passed with 100.00% statement and branch coverage (768 statements, 206 branches, 0 missing).
- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run mypy src tests` all pass with zero issues.
- Added `test_parallel_multi_peer_major_compaction_converges`, `test_worm_manifest_monotonic_and_lagged_snapshot_fallback`, and `test_worm_manifest_error_paths` in `tests/test_concurrency_stress.py`.

## Decisions
- Added immutable WORM manifest generations under `manifests/<seq:06d>-<client_id>-<uuid8>.json` written by `major_compaction()` alongside updating `manifest.json` as a convenience pointer.
- `BundleStore.read_manifest()` selects `max((last_journal_seq, created_at, base_snapshot or ""))` across `manifest.json` and `manifests/*.json` filtered to entries whose `base_snapshot` is `None` or exists in `snapshots/`, preventing stale-peer regression and lagged-snapshot failures.
- Extracted `_unbundle_ordered()` in `src/bundlestore/compaction.py` so both `minor_compaction()` and `major_compaction()` unbundle in multi-pass dependency order and raise `CompactionError` cleanly on concurrent retirement or sync lag.

## Open Fronts

## Next Actions
- [x] Design WORM manifest generation format and backward-compatible `read_manifest()` selection in `README.md`.
- [x] Implement WORM manifest writes/reads and safe snapshot fallback in `store.py` and `compaction.py`.
- [x] Add simultaneous multi-peer `major_compaction()` + sync-lag stress tests in `tests/test_concurrency_stress.py`.

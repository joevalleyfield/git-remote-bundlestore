Filed as: 261204-replace-seq-with-timestamp-hash-ordering
FKA:
AKA: remove seq fragility; timestamp content-hash ordering; compacted_entry_ids; eventual consistency
Legacy index:

keywords: store, journal, compaction, hardening, active, correctness, contract

Parent:
Depends on:
Blocks:
Blocked by:
Related: `261204-concurrent-compaction-worm-manifest`, `261204-cloud-sync-lag-partial-order`

# Replace Fragile Sequence Numbers with Timestamp + Content-Hash Ordering

Replace global `seq`-based journal ordering and `last_journal_seq` compaction watermarks with `(timestamp, new_oid, entry_id)` ordering and `compacted_entry_ids` tracking, and make `deltas/` filenames peer-unique.

## Current Reality
- `next_journal_seq()` computes `max(e.seq) + 1` locally; disjoint/offline peers routinely claim colliding or stale `seq` numbers.
- `list_journal_entries()` sorts by `(seq, timestamp, entry_id)`, and `reconcile_refs()` skips any entry with `entry.seq <= manifest.last_journal_seq`.
- If Peer A compacts `seq=5` before Peer B's offline `seq=5` (or `seq <= 5`) journal entry syncs, Peer B's entry is silently skipped by `reconcile_refs()`, stranding commits.
- `minor_compaction()` names delta bundles `delta-{seq_num:04d}-{first_ref_oid[:8]}.bundle`, which can collide if two peers run `minor_compaction()` concurrently.
- `README.md` does not explicitly call out that `main` winner selection is **eventually consistent** across disconnected peers (two offline peers can each temporarily see their own push as `main` until `journal/*.json` syncs).

## Desired Reality
- Journal entries are ordered deterministically by `(timestamp, new_oid, entry_id)` (independent of local `seq` guesses).
- `Manifest` tracks `compacted_entry_ids: list[str]` (or set) so `reconcile_refs()` skips only entries that were actually folded into the active `base_snapshot`, never dropping a delayed peer's commit due to `seq` collision.
- `minor_compaction()` writes peer-unique WORM delta filenames (`delta-<ts>-<client>-<uuid8>.bundle`).
- `README.md` documents the eventual-consistency model and deterministic `(timestamp, new_oid, entry_id)` tie-breaking clearly.

## Gap Analysis
- Add `compacted_entry_ids` (defaulting to `[]` for backward compatibility) to `Manifest` in `src/bundlestore/store.py`.
- Update `list_journal_entries()`, `reconcile_refs()`, `list_manifest_generations()` / `read_manifest()` selection key, and `major_compaction()` to use `(timestamp, new_oid, entry_id)` and `compacted_entry_ids`.
- Update `minor_compaction()` delta naming to include timestamp/client/uuid.
- Add unit + stress tests proving a delayed peer's push with `seq <= last_journal_seq` is NOT dropped after `major_compaction()`.

## Known Facts / Assumptions / Unknowns
- **Fact**: Over async cloud storage with no central coordinator, two offline peers can each temporarily believe their push is `main` until sync completes; `(timestamp, new_oid, entry_id)` guarantees they converge to the exact same state once synced.
- **Assumption**: Existing tests in `tests/test_store.py` that explicitly test `manifest.last_journal_seq` skipping can be updated/preserved for backward compatibility when `compacted_entry_ids` is empty, or migrated cleanly.

## Investigations
- Check `test_reconcile_refs_skips_manifest_seq` in `tests/test_store.py` and `test_worm_manifest_monotonic_and_lagged_snapshot_fallback` in `tests/test_concurrency_stress.py` for `last_journal_seq` expectations.

## Models / Forecasts / Risks
- **Risk**: If a peer runs `major_compaction()` while another peer's earlier-timestamped push is still offline, once that earlier push arrives it will reconcile against `manifest.refs` as `-diverged-` (zero data loss, though `main` stays on the compacted tip).

## Transformations
- Update `README.md`, `src/bundlestore/store.py`, and `src/bundlestore/compaction.py`.
- Add tests in `tests/test_store.py` and `tests/test_concurrency_stress.py`.

## Evidence
- `env NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost uv run pytest`: 68 passed with 100.00% statement and branch coverage (774 statements, 208 branches, 0 missing).
- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run mypy src tests` all pass with zero issues.
- Added unit tests in `tests/test_store.py` (`test_list_journal_entries_orders_by_timestamp_oid_entry_id`, `test_reconcile_refs_preserves_delayed_peer_low_seq_with_compacted_entry_ids`, `test_manifest_compacted_entry_ids_roundtrip_and_selection`), updated `tests/test_compaction.py`, and added stress tests in `tests/test_concurrency_stress.py` (`test_delayed_peer_low_seq_push_preserved_after_major_compaction`, `test_concurrent_minor_compaction_peer_unique_deltas`).

## Decisions
- Kept `last_journal_seq` on `Manifest` and fell back to `entry.seq <= manifest.last_journal_seq` only when `compacted_entry_ids` is empty and `last_journal_seq > 0`, preserving full backward compatibility with legacy manifests while ensuring modern manifests never drop a delayed peer's push due to a colliding or lower `seq`.
- Updated `BundleStore.read_manifest()` selection key to `(len(m.compacted_entry_ids), m.last_journal_seq, m.created_at, m.base_snapshot or "")` so manifests folding more journal entries win monotonically even when local `seq` numbers differ.
- Updated `BundleStore.list_journal_entries()` to sort by `(e.timestamp, e.new_oid, e.entry_id)` and `minor_compaction()` to emit peer-unique WORM delta filenames `delta-<ts>-<client>-<uuid8>.bundle` with unique `.tmp.<pid>.<uuid8>` staging paths.

## Open Fronts

## Next Actions
- [x] Update `README.md` with `(timestamp, new_oid, entry_id)` ordering and eventual-consistency semantics.
- [x] Add `compacted_entry_ids` to `Manifest` and update `reconcile_refs()` / `list_journal_entries()` in `store.py`.
- [x] Make `minor_compaction()` delta filenames peer-unique and record `compacted_entry_ids` in `major_compaction()`.
- [x] Add tests for delayed-peer `seq` collision after `major_compaction()` and concurrent `minor_compaction()`.

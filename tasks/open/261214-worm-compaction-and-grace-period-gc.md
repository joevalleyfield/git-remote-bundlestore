Filed as: 261214-worm-compaction-and-grace-period-gc
FKA:
AKA: bundlestore gc; deferred deletion; grace-period retirement; journal pruning; manifest pruning; worm compaction
Legacy index:

keywords: store, compaction, gc, worm, sync-lag, cli, active, correctness

Parent:
Depends on: `261214-store-capability-negotiation-and-upgrade`
Blocks: `261214-incremental-deltas-and-auto-compact`
Blocked by: `261214-store-capability-negotiation-and-upgrade`
Related: `261204-concurrent-compaction-worm-manifest`, `261204-replace-seq-with-timestamp-hash-ordering`

# WORM-Safe Compaction and Grace-Period Garbage Collection

Separate compaction (strictly additive WORM writes) from deletion (`bundlestore gc --older-than <duration>`) so lagged peers never race bundle deletions during cloud sync, while safely pruning old snapshots, deltas, incoming bundles, compacted journal entries, and superseded manifest generations.

## Current Reality
- `major_compaction()` and `minor_compaction()` in `src/bundlestore/compaction.py` immediately `unlink()` retired `incoming/`, `deltas/`, and old `snapshots/` bundles right after writing the new bundle.
- On async cloud storage (Dropbox, iCloud, Syncthing), file deletions can propagate faster than a large new `snapshots/base-*.bundle` upload, causing lagged peers to hit transient `sync incomplete` errors.
- Conversely, `journal/*.json` and `manifests/*.json` are never deleted, causing unbounded metadata growth over the lifetime of a store.
- `handle_fetch()`, `minor_compaction()`, and `major_compaction()` currently discover active bundles by globbing all files in `incoming/` and `deltas/`.

## Desired Reality
- Under the `worm-gc` capability (enabled via `bundlestore upgrade` / new v2 stores), compaction is strictly additive: `major_compaction()` writes `snapshots/base-*.bundle` and `manifests/*.json` (and updates `manifest.json`) without immediately deleting old bundles.
- `handle_fetch()`, `minor_compaction()`, and `major_compaction()` skip `incoming/` (and superseded `deltas/`) bundles already folded into the active manifest's `compacted_entry_ids` (or delta sidecars), so deferred deletion causes zero redundant unbundling or compaction loops.
- `bundlestore gc [--older-than <duration>] [--dry-run] <store>` safely deletes superseded `snapshots/`, `deltas/`, `incoming/` bundles, compacted `journal/*.json` entries, and superseded `manifests/*.json` files that are older than the configured grace window (e.g., default `24h`) and superseded by a complete active manifest on disk.
- `gc` deletes each compacted `incoming/` bundle with or before its `journal/*.json` file so no orphaned unjournaled bundle is left behind.

## Gap Analysis
- Define how already-compacted `incoming/` and `deltas/` bundles are identified and skipped during `fetch` and `compact` (using `compacted_entry_ids` + `JournalEntry.bundle_file`, and a WORM delta metadata record or `compacted_delta_files` list on `Manifest`).
- Update `compaction.py` to skip immediate `unlink()` when the store has the `worm-gc` feature enabled.
- Implement `gc_store(store, older_than, dry_run)` in a new or existing module and expose `bundlestore gc` in `src/bundlestore/cli.py`.
- Document the compaction vs. GC lifecycle and grace-period tuning in `README.md`.
- Add unit, CLI, and sync-lag stress tests proving lagged peers survive compaction uninterrupted and `gc` reclaims old bundles and metadata safely.

## Known Facts / Assumptions / Unknowns
- **Fact**: `Manifest.compacted_entry_ids` already tracks every folded journal `entry_id`, and each `JournalEntry` records its `bundle_file`.
- **Assumption**: A default grace window of 24h (configurable via `--older-than`) covers typical multi-device cloud-sync lag without letting disk usage grow noticeably.
- **Unknown**: Whether `gc` should determine file age from filesystem `mtime`, embedded timestamps in filenames/JSON, or the stricter of both (to guard against cloud sync engines resetting `mtime` on download).

## Investigations
- Check how cloud sync engines (iCloud, Dropbox, Syncthing) handle `mtime` vs. embedded ISO timestamps in `Manifest.created_at` / `JournalEntry.timestamp` for grace-window eligibility.
- Verify how `minor_compaction()` tracks folded `incoming/` entries if `incoming/` is not unlinked immediately (e.g., WORM `deltas/<name>.json` sidecar).

## Models / Forecasts / Risks
- **Risk**: If `gc` deletes a `journal/*.json` entry before its `incoming/*.bundle`, a subsequent run could see an orphaned bundle. Mitigated by always unlinking the bundle file before its journal record.
- **Risk**: If `handle_fetch()` still unbundles all files in `incoming/`/`deltas/` without filtering compacted entries, deferred deletion would slow down every fetch until `gc` runs.

## Transformations
- Update `README.md` with WORM compaction and `bundlestore gc` contract.
- Update `src/bundlestore/store.py`, `src/bundlestore/compaction.py`, `src/bundlestore/remote_helper.py`, and `src/bundlestore/cli.py`.
- Add unit, CLI, and concurrency/sync-lag tests with 100% coverage.

## Evidence
- `uv run pytest` passes with 100% statement and branch coverage.
- Stress test demonstrates a lagged peer fetching cleanly while a new snapshot is in flight (no premature deletion) and `bundlestore gc` reclaiming superseded snapshots, deltas, incoming bundles, journal JSONs, and manifest generations after the grace window.

## Decisions

## Open Fronts

## Next Actions
- [ ] Design the active-vs-superseded bundle filtering rule and `gc` eligibility timestamp rule in `README.md`.
- [ ] Implement WORM-only compaction (under `worm-gc` capability) and compacted-bundle skipping in `store.py`, `compaction.py`, and `remote_helper.py`.
- [ ] Implement `bundlestore gc` (with `--older-than` and `--dry-run`) in `cli.py`.
- [ ] Add unit, CLI, and sync-lag tests with 100% coverage.

# Changelog

All notable changes to `git-remote-bundlestore` are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-12-14

### Added
- Schema v2 capability negotiation (`required_reader_features`, `required_writer_features`) with read-only fallback on unknown writer features, `client_version` telemetry on manifests and journal entries, and explicit `bundlestore upgrade [--enable FEATURE]` CLI command.
- `worm-gc` writer capability for strictly additive WORM compaction (no immediate `unlink()`), `Manifest.compacted_bundles` and WORM delta sidecars, active-bundle filtering in `fetch`/`compact`, and `bundlestore gc [--older-than 24h] [--dry-run]`.
- Best-effort, non-fatal `auto_compact()` hook in `handle_push()` with configurable thresholds (`BUNDLESTORE_MINOR_THRESHOLD`, `BUNDLESTORE_MAJOR_THRESHOLD`), cooldown (`BUNDLESTORE_COMPACT_COOLDOWN`), and opt-out (`BUNDLESTORE_AUTO_COMPACT=0`), plus a *Compaction & Lifecycle* guide in `README.md`.
- No-Software Mode: dedicated `drop/` directory, content-addressed idempotent `ingest_drop_bundles()`, `bundlestore ingest` CLI command, and `HEAD` included in `major_compaction()` base snapshot bundles so plain `git clone snapshots/base-*.bundle` checks out directly.

### Changed
- `minor_compaction()` now excludes active delta tips alongside `base_snapshot` OIDs, producing strictly incremental deltas with zero $O(k^2)$ duplication and cleanly skipping empty-delta ranges.


## [0.1.0] - 2026-12-14

First tagged baseline release for `schema_version = 1` stores.

### Added
- LSM-tree / SSTable cloud-folder Git remote helper (`git-remote-bundlestore` / `bundlestore::`) with zero external runtime dependencies.
- `bundlestore` CLI (`init`, `status`, `refs`, `compact [--major]`, `--version`).
- WORM storage layout (`incoming/`, `deltas/`, `snapshots/`, `journal/`, `manifests/`) with lock-free concurrent pushes and deterministic `-diverged-<client>-<hash>` branch handling.
- Deterministic `(timestamp, new_oid, entry_id)` journal ordering, `compacted_entry_ids` tracking, and monotonic WORM manifest generation selection.
- Multi-pass dependency-ordered `fetch` and compaction with graceful sync-lag / partial-arrival handling.
- Peer-unique WORM delta filenames (`delta-<ts>-<client>-<uuid8>.bundle`) in `minor_compaction()`.
- Raw-OID push support (e.g., `jj git push` sending `+<oid>:refs/heads/main`) via transient refs.
- SemVer release tooling (`scripts/release.py`), `RELEASING.md`, and single-source dynamic package versioning.

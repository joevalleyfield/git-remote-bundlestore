# Changelog

All notable changes to `git-remote-bundlestore` are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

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

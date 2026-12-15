Filed as: 261214-incremental-deltas-and-auto-compact
FKA:
AKA: minor compaction duplication; strictly incremental deltas; auto-compact; git gc --auto; compaction docs
Legacy index:

keywords: compaction, performance, ux, docs, active, automation

Parent:
Depends on: `261214-worm-compaction-and-grace-period-gc`
Blocks:
Blocked by: `261214-worm-compaction-and-grace-period-gc`
Related: `261214-store-capability-negotiation-and-upgrade`, `261214-no-software-drop-in-bundle-mode`

# Strictly Incremental Minor Compaction and Threshold Auto-Compaction

Eliminate quadratic $O(k^2)$ delta duplication in `minor_compaction()`, add best-effort threshold-driven auto-compaction on `push` (like `git gc --auto`), and add an operational Compaction & Lifecycle guide to `README.md`.

## Current Reality
- `minor_compaction()` in `src/bundlestore/compaction.py` passes only `^base_oids` as prerequisites when creating each new `deltas/delta-*.bundle`, while leaving all prior `deltas/*.bundle` files on disk. Repeated minor compactions therefore duplicate all commits since `base_snapshot` ($O(k^2)$ storage and fetch unbundling) until `major_compaction()` runs.
- Compaction is 100% manual (`bundlestore compact [--major]`). Routine `git push` / `jj git push` usage never compacts, so `incoming/` grows indefinitely unless the user remembers to run the CLI.
- `README.md` only summarizes compaction in three bullets and two CLI lines, with no operational guidance on when or how compaction runs.

## Desired Reality
- `minor_compaction()` excludes both `base_snapshot` OIDs and existing active `deltas/` tips (`^base_oids ^delta_tips .. reconciled_refs`), producing strictly incremental deltas with zero duplication and cleanly handling empty-delta cases (e.g., ref deletions or already-covered commits).
- `handle_push()` runs best-effort, non-fatal `auto-compact` when uncompacted `incoming/` count exceeds a configurable threshold (triggering `minor_compaction()`) and when active `deltas/` count exceeds a configurable threshold (triggering `major_compaction()`), with a cooldown window to prevent multi-peer compaction storms and an opt-out (`BUNDLESTORE_AUTO_COMPACT=0` or git config).
- If auto-compaction fails due to transient sync lag (`CompactionError`), the push still succeeds (`ok <dst>`) and logs a non-fatal note to `stderr`.
- `README.md` includes a clear *Compaction & Lifecycle* section documenting minor compaction, major compaction, auto-compact thresholds/opt-out, and `gc`.

## Gap Analysis
- Update `minor_compaction()` in `src/bundlestore/compaction.py` to exclude existing active delta tips and gracefully handle empty-delta ranges.
- Add configurable threshold + cooldown auto-compaction hook to `RemoteHelper.handle_push()` in `src/bundlestore/remote_helper.py`.
- Add operational *Compaction & Lifecycle* documentation to `README.md`.
- Add unit and end-to-end tests covering incremental delta size/prerequisites, empty-delta handling, auto-compact triggering, cooldown suppression, opt-out, and non-fatal `CompactionError` fallback during push.

## Known Facts / Assumptions / Unknowns
- **Fact**: `minor_compaction()` already calls `read_bundle_header()` on `base_snapshot`; the same helper can extract ref OIDs from existing `deltas/*.bundle` files.
- **Assumption**: Default thresholds like `minor=10` uncompacted incoming bundles and `major=5` active deltas (with a short cooldown) keep daily-use stores compact without noticeable push latency.
- **Unknown**: Whether `major_compaction()` during `auto-compact` should run synchronously on `push` or be gated behind a separate opt-in / repo-size guard to avoid stalling `git push` on very large repositories.

## Investigations
- Verify behavior of `git bundle create` when all commits in `incoming/` are already reachable from `^base_oids ^delta_tips` (e.g., duplicate push or ref-delete-only push) so empty-bundle errors are handled cleanly.
- Measure `minor_compaction()` and `major_compaction()` latency on a medium repo to pick sensible default thresholds and cooldown.

## Models / Forecasts / Risks
- **Risk**: Synchronous `major_compaction()` on a large repo could add multi-second latency to `git push`. Mitigated by making auto-major configurable/opt-out and keeping auto-minor fast and bounded to `incoming/`.
- **Risk**: Multi-peer compaction storm if several peers hit the threshold simultaneously. Safe under WORM + `compacted_entry_ids`, and mostly avoided by a cooldown check against recent manifest/delta timestamps.

## Transformations
- Update `README.md` with *Compaction & Lifecycle* operational docs.
- Update `src/bundlestore/compaction.py` and `src/bundlestore/remote_helper.py`.
- Add unit and stress tests in `tests/test_compaction.py`, `tests/test_remote_helper.py`, and `tests/test_concurrency_stress.py`.

## Evidence
- `env NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost uv run pytest`: 76 passed with 100.00% statement and branch coverage (1001 statements, 286 branches, 0 missing).
- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run mypy src tests` all pass with zero issues.
- Added `test_minor_compaction_strictly_incremental_and_empty_delta` and `test_auto_compact_thresholds_cooldown_and_nonfatal_push` in `tests/test_compaction.py`.

## Decisions
- Excluded both `base_snapshot` OIDs and active `deltas/` tip OIDs in `minor_compaction()`, using `git rev-list --count` to skip creating empty delta bundles when incoming commits are already covered.
- Wired best-effort, non-fatal `auto_compact()` into `RemoteHelper.handle_push()` with configurable env thresholds (`BUNDLESTORE_AUTO_COMPACT`, `BUNDLESTORE_MINOR_THRESHOLD=10`, `BUNDLESTORE_MAJOR_THRESHOLD=5`, `BUNDLESTORE_COMPACT_COOLDOWN=60`).

## Open Fronts

## Next Actions
- [x] Update `README.md` with the incremental-delta and `auto-compact` contract and lifecycle guide.
- [x] Switch `minor_compaction()` to strictly incremental deltas with empty-delta handling.
- [x] Add best-effort, non-fatal `auto-compact` (with thresholds, cooldown, and opt-out) to `RemoteHelper.handle_push()`.
- [x] Add unit and integration tests maintaining 100% coverage.

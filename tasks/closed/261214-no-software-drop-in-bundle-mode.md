Filed as: 261214-no-software-drop-in-bundle-mode
FKA:
AKA: no-software mode; dropbox inbox; plain git push; bundlestore ingest; drop directory
Legacy index:

keywords: ux, store, cli, interoperability, drop-in, active

Parent:
Depends on:
Blocks:
Blocked by:
Related: `261214-store-capability-negotiation-and-upgrade`, `261214-worm-compaction-and-grace-period-gc`, `261214-incremental-deltas-and-auto-compact`

# No-Software Drop-In Bundle Mode (`drop/` + Plain-Git Readability)

Enable interacting with a bundlestore using only plain `git` and a file browser—cloning the latest comprehensive snapshot directly, inspecting `manifest.json` if needed, and pushing by dropping a raw `git bundle create` file into a dedicated `drop/` directory for later adoption.

## Current Reality
- **Read**: `snapshots/base-<ts>-<oid8>.bundle` is already a standard Git bundle (`git clone snapshots/base-*.bundle` works with no extra software), and `manifest.json` / `journal/*.json` are plain JSON.
- **Push**: Unjournaled `.bundle` files in `incoming/` are intentionally ignored by `list`/`reconcile_refs()` to avoid acting on half-synced pushes before their `journal/*.json` arrives. Dropping a raw `git bundle create` file into `incoming/` without `bundlestore` installed therefore never gets reconciled.

## Desired Reality
- A dedicated `drop/` directory in the store layout accepts raw `.bundle` files created with plain `git bundle create` (no `journal/*.json` required from the sender).
- `bundlestore ingest <store>` (and optionally opportunistic adoption during `compact`/`push`) validates each `.bundle` in `drop/` via `read_bundle_header()`, promotes it into a standard WORM `incoming/` bundle + `journal/*.json` entry (using the bundle's refs/prerequisites, file mtime or current UTC timestamp, and `client_id="drop"`), and retires the processed `drop/` file.
- Adopted bundles flow through the exact same deterministic divergence-safe reconciliation as normal pushes, with zero weakening of sync-lag protection on `incoming/`.
- `README.md` documents the *No-Software Mode* workflow (direct `git clone` from `snapshots/`, reading `manifest.json`, and pushing via `git bundle create <store>/drop/<name>.bundle`).

## Gap Analysis
- Add `drop/` directory support to `BundleStore` in `src/bundlestore/store.py` (additive; older clients safely ignore `drop/`).
- Implement `ingest_drop_bundles(store)` (handling multi-ref bundles, prerequisites, corrupt/incomplete bundles left in `drop/` until valid, and idempotent/WORM promotion into `incoming/` + `journal/`).
- Expose `bundlestore ingest <store>` in `src/bundlestore/cli.py`.
- Document the no-software read/write workflow in `README.md`.
- Add unit and end-to-end plain-`git` tests in `tests/test_store.py`, `tests/test_cli.py`, and `tests/test_bdd_sync.py` (or a dedicated test file).

## Known Facts / Assumptions / Unknowns
- **Fact**: `read_bundle_header()` in `src/bundlestore/bundle.py` already parses both `references` and `prerequisites` from any standard v2/v3 Git bundle.
- **Fact**: Adding `drop/` is purely additive and requires no breaking schema bump for older clients.
- **Unknown**: How `ingest` should handle a bundle dropped into `drop/` whose upload is still in progress over cloud sync (likely: validate with `git bundle verify` or header+unbundle check in a temp repo, and skip/leave in `drop/` if unreadable or incomplete rather than failing).
- **Unknown**: Whether `old_oid` for a dropped bundle should be inferred from its single prerequisite (when present) or left `None` / derived from current `reconcile_refs()` when it fast-forwards cleanly.

## Investigations
- Check how `git bundle create` encodes prerequisites when pushing a single branch vs. multiple refs, and how `reconcile_refs()` should handle a multi-ref dropped bundle (one `JournalEntry` per ref pointing to the same promoted WORM `incoming/` bundle).
- Verify safe handling of partially-synced/corrupt files in `drop/` (skip with warning, do not delete).

## Models / Forecasts / Risks
- **Risk**: Two peers running `bundlestore ingest` concurrently on the same `drop/fix.bundle` could promote it twice. Mitigated by deterministic/content-addressed `entry_id` or bundle-hash naming (`drop-<sha256[:12]>.bundle`) so concurrent ingestion is idempotent and WORM-safe!
- **Risk**: A dropped bundle with a mismatched base could create a `-diverged-drop-<hash>` ref instead of fast-forwarding if `old_oid` isn't matched against prerequisites; verify exact `old_oid` derivation rules.

## Transformations
- Update `README.md` with *No-Software Mode* documentation.
- Update `src/bundlestore/store.py` and `src/bundlestore/cli.py` (and add ingestion logic).
- Add unit, CLI, and plain-`git` interoperability tests with 100% coverage.

## Evidence
- `env NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost uv run pytest`: 77 passed with 100.00% statement and branch coverage (1056 statements, 296 branches, 0 missing).
- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run mypy src tests` all pass with zero issues.
- Added `test_no_software_drop_in_mode_and_ingest` in `tests/test_compaction.py` verifying direct `git clone` of `snapshots/base-*.bundle`, plain `git bundle create <store>/drop/manual-fix.bundle origin/main..main`, `bundlestore ingest`, idempotent re-ingestion, and skipping corrupt/reference-less bundles.

## Decisions
- Added `HEAD` (pointing to `manifest.default_branch` or the first active ref) to `major_compaction()` base snapshot bundles so plain `git clone snapshots/base-*.bundle` immediately checks out the branch cleanly.
- Used content-addressed filenames (`drop-<sha256[:12]>.bundle`) and deterministic `entry_id`s in `ingest_drop_bundles()` so concurrent or repeated ingestion across peers is idempotent and WORM-safe.
- Inferred `old_oid` from single-prerequisite bundles so normal incremental `origin/main..main` drops fast-forward cleanly while mismatched bases diverge safely.

## Open Fronts

## Next Actions
- [x] Document the `drop/` no-software workflow and idempotent ingestion contract in `README.md`.
- [x] Implement `drop/` directory handling and content-addressed `ingest_drop_bundles()` in `store.py` (or `ingest.py`).
- [x] Add `bundlestore ingest <store>` to `cli.py`.
- [x] Add unit, CLI, and plain-`git` round-trip tests with 100% coverage.

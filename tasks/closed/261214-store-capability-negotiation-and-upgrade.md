Filed as: 261214-store-capability-negotiation-and-upgrade
FKA:
AKA: schema v2; capability flags; required_reader_features; required_writer_features; bundlestore upgrade; mixed-version clients
Legacy index:

keywords: store, schema, versioning, compatibility, cli, active, contract

Parent:
Depends on:
Blocks: `261214-worm-compaction-and-grace-period-gc`, `261214-incremental-deltas-and-auto-compact`
Blocked by:
Related: `261214-no-software-drop-in-bundle-mode`, `261204-replace-seq-with-timestamp-hash-ordering`

# Store Capability Negotiation and Explicit Upgrade Protocol

Replace the monolithic `schema_version == 1` check with operation-scoped capability flags (`required_reader_features`, `required_writer_features`), client-version telemetry, and an explicit `bundlestore upgrade` command so mixed-version peers can participate safely in stores of different versions without fighting or silently stripping metadata.

## Current Reality
- `Manifest.from_dict()` in `src/bundlestore/store.py` enforces a single blunt check: `if schema_ver != SCHEMA_VERSION: raise InvalidStoreError(...)`.
- Keeping `schema_version = 1` across convention shifts allows older clients to silently fight newer ones (e.g., immediately unlinking grace-period bundles during compaction or stripping unknown `Manifest` fields on round-trip).
- Bumping `schema_version` directly hard-bricks older clients even for read-only `git fetch`.
- `bundlestore.__version__` (`0.1.0`) exists in `src/bundlestore/__init__.py` but is not recorded in `Manifest` or `JournalEntry` records, so `bundlestore status` cannot show which client versions are actively using a store.

## Desired Reality
- Clients can read and participate in both `schema_version = 1` stores (legacy-compatible mode) and `schema_version = 2` stores (capability-negotiated mode).
- `Manifest` in `schema_version = 2` carries `required_reader_features: list[str]` and `required_writer_features: list[str]` (or equivalent read/push/compact capability gates), plus `client_version: str | None` on `Manifest` and `JournalEntry`.
- Unknown reader features fail read operations (`list`, `fetch`, `reconcile_refs`) with an actionable upgrade message naming the missing feature; unknown writer features allow read-only `fetch`/`list` while refusing `push`/`compact`/`gc` so older clients never silently strip fields or violate newer conventions.
- `bundlestore init` creates `schema_version = 2` stores by default (or via flag), while existing `schema_version = 1` stores remain v1 until the operator explicitly runs `bundlestore upgrade <store>` (two-phase rollout: software first, store activation second).
- `bundlestore status` surfaces store schema version, active required features, and recently observed `client_version` values.

## Gap Analysis
- Extend `Manifest` and `JournalEntry` in `src/bundlestore/store.py` to support `schema_version in (1, 2)`, capability lists, and `client_version`.
- Add capability-checking helpers (`check_read_capabilities()`, `check_write_capabilities()`) called by `remote_helper.py`, `compaction.py`, and `cli.py`.
- Add `bundlestore upgrade <store>` CLI subcommand in `src/bundlestore/cli.py`.
- Document the two-phase rollout and capability-negotiation contract in `README.md`.
- Add unit and mixed-version compatibility tests in `tests/test_store.py`, `tests/test_cli.py`, and `tests/test_remote_helper.py`.

## Known Facts / Assumptions / Unknowns
- **Fact**: Pre-capability v1 binaries (up through `a5c72a0a`) only check `schema_version != 1`, so bumping a store to `schema_version = 2` on explicit `bundlestore upgrade` cleanly fences pre-capability v1 binaries from clobbering an upgraded store.
- **Assumption**: From `schema_version = 2` onward, most future lifecycle evolutions will only need to add a named feature to `required_writer_features` (preserving read-only compatibility for older v2 clients) rather than another hard schema bump.
- **Unknown**: Whether `required_writer_features` should be a single bucket for `push`/`compact`/`gc` or split into `required_push_features` vs. `required_compactor_features` so older v2 clients can keep pushing while being blocked from running old compaction.

## Investigations
- Evaluate whether separating `required_compactor_features` from `required_writer_features` is worth the extra field or if a single `required_writer_features` (plus `required_reader_features`) is cleaner.
- Check how `read_manifest()` should behave if `manifests/` contains a newer generation with an unknown `required_reader_feature` alongside an older readable generation.

## Models / Forecasts / Risks
- **Risk**: If a client upgrades a store before all active machines have been updated, pre-capability v1 machines will be blocked until upgraded. Mitigated by showing recent `client_version` values in `bundlestore status` and keeping upgrade explicit (`bundlestore upgrade`).
- **Risk**: Silently dropping unknown JSON keys on `Manifest` round-trip would lose forward-compatible metadata; blocking writes when unknown writer features are present eliminates this failure mode.

## Transformations
- Update `README.md` with the versioning, capability-negotiation, and two-phase upgrade contract.
- Update `src/bundlestore/store.py`, `src/bundlestore/remote_helper.py`, `src/bundlestore/compaction.py`, and `src/bundlestore/cli.py`.
- Add unit and CLI tests maintaining 100% statement and branch coverage.

## Evidence
- `env NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost uv run pytest`: 73 passed with 100.00% statement and branch coverage (850 statements, 218 branches, 0 missing).
- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run mypy src tests` all pass with zero issues.
- Added mixed-version capability and upgrade tests in `tests/test_store.py`, `tests/test_cli.py`, and `tests/test_remote_helper.py`.

## Decisions
- Selected two capability buckets (`required_reader_features` and `required_writer_features`) on `Manifest` with `schema_version = 2` as default for new stores while retaining full `schema_version = 1` read/write compatibility until explicit `bundlestore upgrade`.
- Included `m.schema_version` as the primary key in `read_manifest()` selection so upgraded stores never regress to an older v1 manifest.
- Added `client_version` to both `Manifest` and `JournalEntry` and surfaced observed versions, schema version, and feature lists in `bundlestore status`.

## Open Fronts

## Next Actions
- [x] Decide between 2 capability buckets (`reader`/`writer`) vs. 3 (`reader`/`push`/`compact`) and document the contract in `README.md`.
- [x] Implement `schema_version = 2`, capability checks, and `client_version` in `store.py`.
- [x] Add `bundlestore upgrade` and version/feature display in `cli.py`.
- [x] Add mixed-version unit and CLI tests with 100% coverage.

Filed as: 260923-remote-helper-wire-protocol
FKA:
AKA: remote helper; git-remote-bundlestore; wire protocol
Legacy index:

keywords: remote-helper, cli, implementation, active, contract

Parent:
Depends on: `260923-storage-schema-journal`; `260923-bundle-emission-ingress`
Blocks: `260923-multi-client-bdd-scenarios`
Blocked by:
Related:

# Git Remote Helper Wire Protocol (`git-remote-bundlestore`)

Implement the bidirectional line-delimited stdio wire protocol for `git-remote-bundlestore` supporting `capabilities`, `list`, `push`, and `fetch`.

## Current Reality
The Git remote helper wire protocol engine (`src/bundlestore/remote_helper.py`) and CLI entry points (`src/bundlestore/cli.py`) are implemented and verified.

## Desired Reality
1. `src/bundlestore/remote_helper.py` and `src/bundlestore/cli.py`:
   - Remote helper command loop reading standard input commands from Git and writing line-delimited responses.
   - Support `capabilities` (`*push`, `*fetch`).
   - Support `list` (evaluating current branch heads by reading manifest, deltas, and incoming journals, auto-reporting empty repository for uninitialized store paths).
   - Support `push` (generating root or thin incremental bundles for requested refs, auto-initializing stores, writing to `incoming/` with journal entry, and handling ref deletion).
   - Support `fetch` (unbundling relevant bundles into local git object database).
2. Executable entry points:
   - `git-remote-bundlestore <remote> <url>`
   - `bundlestore init`, `bundlestore status`, `bundlestore refs` CLI subcommands.
3. 100% test coverage in `tests/test_remote_helper.py` and `tests/test_cli.py`.

## Gap Analysis
Complete. Wire protocol state machine, line parsers, batch dispatchers, and CLI entry points fully implemented and covered.

## Known Facts / Assumptions / Unknowns
- Git invokes remote helper with `remote_name` and `url`.
- URL formats `bundlestore::...`, `bundlestore://...`, `file://...`, and raw paths are supported.

## Investigations
Determined that `git bundle create` requires refnames (e.g. `src` or `HEAD`) rather than raw commit SHAs in the rev-list arguments, and verified `^[prereq] [ref]` syntax for thin bundles.

## Models / Forecasts / Risks
Auto-initializing the store upon the first `push` creates a frictionless user experience (`git push bundlestore::/path/to/new-folder main` works without manual setup).

## Transformations
- Created `src/bundlestore/remote_helper.py` with `RemoteHelper` and `parse_remote_url`.
- Created `src/bundlestore/cli.py` with `main_remote_helper` and `main` (`init`, `status`, `refs`).
- Created test suites in `tests/test_remote_helper.py` and `tests/test_cli.py`.

## Evidence
- `uv run pytest`: 40 passed in 0.84s with 100.00% statement and branch coverage (534 statements, 140 branches, 0 missing).
- `uv run ruff check .`: All checks passed.
- `uv run ruff format --check .`: 22 files already formatted.
- `uv run mypy src tests`: Success: no issues found in 10 source files.
- `python3 tasks/scripts/sync_workboard.py`: Updated workboard.

## Decisions
- Auto-initialize bundlestore on first `push` to uninitialized path.
- Provide `bundlestore init`, `status`, and `refs` CLI commands for inspectability.

## Open Fronts
None.

## Next Actions
Proceed to Slice 4: Multi-Client Concurrent Push & Fetch BDD Acceptance Suite (`260923-multi-client-bdd-scenarios`).

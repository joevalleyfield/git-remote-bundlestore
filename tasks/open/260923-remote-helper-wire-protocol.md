Filed as: 260923-remote-helper-wire-protocol
FKA:
AKA: remote helper; git-remote-bundlestore; wire protocol
Legacy index:

keywords: remote-helper, cli, implementation, active, contract

Parent:
Depends on: `260923-storage-schema-journal`; `260923-bundle-emission-ingress`
Blocks: `260923-multi-client-bdd-scenarios`
Blocked by: `260923-storage-schema-journal`; `260923-bundle-emission-ingress`
Related:

# Git Remote Helper Wire Protocol (`git-remote-bundlestore`)

Implement the bidirectional line-delimited stdio wire protocol for `git-remote-bundlestore` supporting `capabilities`, `list`, `push`, and `fetch`.

## Current Reality
The repository has no remote helper binary or wire protocol loop.

## Desired Reality
1. `src/bundlestore/remote_helper.py` and `src/bundlestore/cli.py`:
   - Remote helper command loop reading standard input commands from Git and writing line-delimited responses.
   - Support `capabilities` (`*push`, `*fetch`).
   - Support `list` (evaluating current branch heads by reading manifest, deltas, and incoming journals).
   - Support `push` (generating incremental bundles for requested refs and writing to `incoming/` with journal entry).
   - Support `fetch` (locating relevant bundles and unbundling into local git object database).
2. Executable entry points:
   - `git-remote-bundlestore <remote> <url>`
   - `bundlestore` CLI.
3. 100% test coverage in `tests/test_remote_helper.py` and `tests/test_cli.py`.

## Gap Analysis
Implement protocol state machine, line parser, ref updater, and command dispatcher.

## Known Facts / Assumptions / Unknowns
- Git invokes remote helper with `remote_name` and `url`.
- URL format is `bundlestore::<path>` or `bundlestore://<path>`.

## Investigations
Validate Git remote helper handshake specifications in Git documentation.

## Models / Forecasts / Risks
Empty pushes or up-to-date refs should return `ok <ref>` without unnecessary writes.

## Transformations
Create `src/bundlestore/remote_helper.py`, `src/bundlestore/cli.py`, and corresponding tests.

## Evidence
- `uv run pytest tests/test_remote_helper.py tests/test_cli.py --cov=bundlestore` passes with 100% statement and branch coverage.

## Decisions
TBD.

## Open Fronts
None.

## Next Actions
Proceed following completion of Slices 1 and 2.

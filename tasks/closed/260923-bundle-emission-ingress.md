Filed as: 260923-bundle-emission-ingress
FKA:
AKA: bundle generator; bundle ingress; unbundler
Legacy index:

keywords: bundle, implementation, active, correctness

Parent:
Depends on: `260923-storage-schema-journal`
Blocks: `260923-remote-helper-wire-protocol`
Blocked by:
Related:

# Git Bundle Generation & Ingress Unbundling

Implement local Git bundle creation (`git bundle create`) for outgoing commit ranges and safe ingress unbundling (`git bundle verify` + `git bundle unbundle`) into Git repository object stores.

## Current Reality
The bundle engine in `src/bundlestore/bundle.py` is implemented and verified.

## Desired Reality
1. `src/bundlestore/bundle.py` provides:
   - `BundleHeader`: typed model representing bundle version, prerequisites, references, and capabilities.
   - `read_bundle_header(bundle_path)`: direct parser for Git bundle v2 / v3 headers without spawning subprocesses.
   - `create_bundle(...)`: invokes `git bundle create` generating a self-contained or thin incremental bundle covering a specified commit range.
   - `verify_bundle(...)`: checks bundle header and prerequisites via `git bundle verify`.
   - `unbundle(...)`: safely unbundles objects into target repository object store.
   - Robust error handling for missing prerequisites, disconnected histories, and empty ranges.
2. Complete test coverage in `tests/test_bundle.py` with 100% statement and branch coverage.

## Gap Analysis
Complete. All functions, models, direct header parsers, and subprocess wrappers implemented and tested.

## Known Facts / Assumptions / Unknowns
- Standard Git CLI is installed and available in PATH.
- Git bundle v2/v3 specification parsed directly for fast header inspection.

## Investigations
Inspected `git bundle unbundle` behavior across Git 2.54; verified that object database is populated and stdout can be parsed or augmented with `read_bundle_header`.

## Models / Forecasts / Risks
Direct header parsing avoids unnecessary subprocess invocations during store listing and remote helper handshakes.

## Transformations
- Created `src/bundlestore/bundle.py` with `BundleError` hierarchy, `BundleHeader`, `read_bundle_header`, `create_bundle`, `verify_bundle`, and `unbundle`.
- Created comprehensive test suite in `tests/test_bundle.py`.

## Evidence
- `uv run pytest`: 26 passed in 0.53s with 100.00% statement and branch coverage (302 statements, 76 branches, 0 missing).
- `uv run ruff check .`: All checks passed.
- `uv run ruff format --check .`: 18 files already formatted.
- `uv run mypy src tests`: Success: no issues found in 6 source files.
- `python3 tasks/scripts/sync_workboard.py`: Updated workboard.

## Decisions
- Implemented pure-Python bundle header parser (`read_bundle_header`) for zero-overhead prerequisite and ref extraction.
- Handled both v2 and v3 bundle formats including capabilities.

## Open Fronts
None.

## Next Actions
Proceed to Slice 3: Git Remote Helper Wire Protocol (`260923-remote-helper-wire-protocol`).

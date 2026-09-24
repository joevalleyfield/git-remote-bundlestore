Filed as: 260923-bundle-emission-ingress
FKA:
AKA: bundle generator; bundle ingress; unbundler
Legacy index:

keywords: bundle, implementation, active, correctness

Parent:
Depends on: `260923-storage-schema-journal`
Blocks: `260923-remote-helper-wire-protocol`
Blocked by: `260923-storage-schema-journal`
Related:

# Git Bundle Generation & Ingress Unbundling

Implement local Git bundle creation (`git bundle create`) for outgoing commit ranges and safe ingress unbundling (`git bundle verify` + `git bundle unbundle`) into Git repository object stores.

## Current Reality
No Git bundle interaction module exists in the codebase.

## Desired Reality
1. `src/bundlestore/bundle.py` provides:
   - `create_bundle(...)`: invokes `git bundle create` generating a self-contained or thin incremental bundle covering a specified commit range.
   - `verify_bundle(...)`: checks bundle header and prerequisites via `git bundle verify`.
   - `unbundle(...)`: safely unbundles objects into target repository object store.
   - Robust error handling for missing prerequisites, disconnected histories, and empty ranges.
2. Complete test coverage in `tests/test_bundle.py` with 100% statement and branch coverage.

## Gap Analysis
Implement subprocess wrappers invoking canonical `git bundle` with error parsing and validation.

## Known Facts / Assumptions / Unknowns
- Standard Git CLI is installed and available in PATH.
- `git bundle verify` output format must be parsed cleanly across Git versions.

## Investigations
None.

## Models / Forecasts / Risks
Subprocess error handling must capture stderr cleanly and raise typed domain exceptions.

## Transformations
Create `src/bundlestore/bundle.py` and `tests/test_bundle.py`.

## Evidence
- `uv run pytest tests/test_bundle.py --cov=bundlestore.bundle` passes with 100% statement and branch coverage.
- Linter and type check pass cleanly.

## Decisions
TBD during implementation.

## Open Fronts
None.

## Next Actions
Proceed with implementation after Slice 1 completion.

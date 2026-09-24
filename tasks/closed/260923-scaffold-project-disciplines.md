Filed as: 260923-scaffold-project-disciplines
FKA:
AKA: bootstrap repository; initial scaffolding
Legacy index:

keywords: store, tooling, implementation, active, correctness

Parent:
Depends on:
Blocks:
Blocked by:
Related:

# Scaffold Project Disciplines & Infrastructure

Bootstrap `git-remote-bundlestore` repository infrastructure, ported disciplines, toolchain configs, task workboard, and initial test suite.

## Current Reality
New repository initialized with Git and Jujutsu (`jj`).

## Desired Reality
1. Toolchain configured (`pyproject.toml`, `ruff`, `mypy`, `pytest`, `pytest-cov` 100% threshold).
2. Disciplines and invariants codified in `AGENTS.md` and `README.md`.
3. Tasks framework installed (`tasks/README.md`, `tasks/task-template.md`, `tasks/WORKBOARD.md`, `tasks/scripts/sync_workboard.py`).
4. Package skeleton in place (`src/bundlestore/`, `tests/`) passing all checks (`pytest`, `ruff`, `mypy`).

## Gap Analysis
Complete. Infrastructure verified and green.

## Known Facts / Assumptions / Unknowns
- Python 3.10+ standard library only for runtime.
- 100% test coverage enforced.

## Investigations
None required.

## Models / Forecasts / Risks
None.

## Transformations
- Initialized Git and colocated Jujutsu (`jj`) repository.
- Created `.gitignore` and configured `.git/info/exclude`.
- Created `pyproject.toml` with `ruff`, `mypy`, and 100% coverage target.
- Authored `AGENTS.md` capturing concentric RDD $\rightarrow$ BDD $\rightarrow$ TDD workflows and architectural invariants.
- Authored `README.md` defining LSM-tree architecture, cloud storage invariants, and Git wire protocol.
- Installed `tasks/` governance framework and workboard sync script.
- Configured local environment runner `.gemini-local/bin/uvt`.
- Created package skeleton `src/bundlestore/` and `tests/test_init.py`.

## Evidence
- `uvt run pytest`: 1 passed in 0.02s with 100.00% statement and branch coverage (`--cov-fail-under=100`).
- `uvt run ruff check .`: All checks passed!
- `uvt run ruff format --check .`: 9 files already formatted.
- `uvt run mypy src tests`: Success: no issues found in 2 source files.
- `python3 tasks/scripts/sync_workboard.py`: Synced workboard.

## Decisions
- Used `bundlestore` as the internal package name, with `git-remote-bundlestore` and `bundlestore` console scripts.

## Open Fronts
None.

## Next Actions
Proceed to Slice 1: Storage schema & journal parser (`src/bundlestore/store.py`).

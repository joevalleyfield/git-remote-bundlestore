# Releasing `git-remote-bundlestore`

`git-remote-bundlestore` follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html) (`MAJOR.MINOR.PATCH`):

- **0.x**: `MINOR` for new features or store-format additions (e.g. `0.2.0`), `PATCH` for bug fixes (e.g. `0.1.1`).
- **1.0+**: `MAJOR` for breaking CLI/store/protocol changes, `MINOR` for backward-compatible features, `PATCH` for bug fixes.

Version is defined in one place: `src/bundlestore/__init__.py` (`__version__`). `pyproject.toml` reads it dynamically via `[tool.setuptools.dynamic]`.

## Release Checklist

1. **Bump the version** (skip if releasing the current `__version__`):
   ```bash
   python3 scripts/release.py bump <X.Y.Z>
   ```
   This updates `src/bundlestore/__init__.py`, updates `tests/test_init.py`, and inserts a dated `## [<X.Y.Z>] - YYYY-MM-DD` heading in `CHANGELOG.md`.

2. **Curate `CHANGELOG.md`**:
   Move items from `## [Unreleased]` under `## [<X.Y.Z>] - YYYY-MM-DD` (`Added`, `Changed`, `Fixed`, etc.).

3. **Run the pre-release gate**:
   ```bash
   python3 scripts/release.py check
   ```
   Verifies SemVer format, dynamic `pyproject.toml` config, matching `CHANGELOG.md` entry, clean `jj` working copy (when `--require-clean` is passed), and full `pytest` (100% coverage), `ruff`, and `mypy` checks.

4. **Commit the release prep and advance `main`**:
   ```bash
   jj commit -m "chore(release): prepare v<X.Y.Z>"
   jj bookmark set main -r @-
   ```

5. **Create the annotated Git tag**:
   ```bash
   python3 scripts/release.py tag
   ```
   Re-checks clean working copy and creates annotated tag `v<X.Y.Z>` on `main`.

6. **Push `main` and the tag to remotes**:
   ```bash
   jj git push --remote origin --bookmark main
   git push origin v<X.Y.Z>
   HELPER_BIN=$(dirname "$(uv run which git-remote-bundlestore)")
   PATH="$HELPER_BIN:$PATH" jj git push --remote bundle --bookmark main
   PATH="$HELPER_BIN:$PATH" git push bundle v<X.Y.Z>
   ```

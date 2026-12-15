#!/usr/bin/env python3
"""SemVer release helper for git-remote-bundlestore (stdlib only)."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INIT_PY = ROOT / "src" / "bundlestore" / "__init__.py"
PYPROJECT = ROOT / "pyproject.toml"
CHANGELOG = ROOT / "CHANGELOG.md"
TEST_INIT = ROOT / "tests" / "test_init.py"

SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)
VERSION_ASSIGN_RE = re.compile(r'^__version__\s*=\s*"([^"]+)"[ \t]*$', re.MULTILINE)


def read_current_version() -> str:
    text = INIT_PY.read_text(encoding="utf-8")
    match = VERSION_ASSIGN_RE.search(text)
    if not match:
        raise RuntimeError(f"Could not find __version__ in {INIT_PY}")
    return match.group(1)


def validate_semver(version: str) -> None:
    if not SEMVER_RE.match(version):
        raise ValueError(f"Invalid SemVer version: {version!r} (expected MAJOR.MINOR.PATCH)")


def _run(cmd: list[str], *, extra_env: dict[str, str] | None = None) -> None:
    env = dict(os.environ)
    if extra_env:
        env.update(extra_env)
    print(f"+ {' '.join(cmd)}")
    res = subprocess.run(cmd, cwd=str(ROOT), env=env)
    if res.returncode != 0:
        raise RuntimeError(f"Command failed ({res.returncode}): {' '.join(cmd)}")


def _check_changelog(version: str) -> None:
    if not CHANGELOG.exists():
        raise RuntimeError(f"Missing {CHANGELOG}")
    text = CHANGELOG.read_text(encoding="utf-8")
    header_re = re.compile(rf"^## \[{re.escape(version)}\] - \d{{4}}-\d{{2}}-\d{{2}}\s*$", re.M)
    if not header_re.search(text):
        raise RuntimeError(
            f"CHANGELOG.md missing dated section heading '## [{version}] - YYYY-MM-DD'"
        )


def _check_pyproject_dynamic() -> None:
    text = PYPROJECT.read_text(encoding="utf-8")
    if 'dynamic = ["version"]' not in text or 'attr = "bundlestore.__version__"' not in text:
        raise RuntimeError("pyproject.toml must use dynamic version attr bundlestore.__version__")


def _check_clean_working_copy() -> None:
    res = subprocess.run(
        ["jj", "status"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    if "The working copy has no changes." not in res.stdout:
        raise RuntimeError(f"Working copy is not clean:\n{res.stdout.strip()}")


def cmd_bump(version: str) -> int:
    validate_semver(version)
    old = read_current_version()

    init_text = INIT_PY.read_text(encoding="utf-8")
    INIT_PY.write_text(
        VERSION_ASSIGN_RE.sub(f'__version__ = "{version}"', init_text, count=1),
        encoding="utf-8",
    )

    if TEST_INIT.exists():
        test_text = TEST_INIT.read_text(encoding="utf-8")
        TEST_INIT.write_text(
            test_text.replace(f'"{old}"', f'"{version}"'),
            encoding="utf-8",
        )

    if CHANGELOG.exists():
        ch_text = CHANGELOG.read_text(encoding="utf-8")
        marker = "## [Unreleased]"
        heading = f"## [{version}] - {date.today().isoformat()}"
        if f"## [{version}]" not in ch_text and marker in ch_text:
            ch_text = ch_text.replace(marker, f"{marker}\n\n{heading}\n", 1)
            CHANGELOG.write_text(ch_text, encoding="utf-8")

    print(f"Bumped version: {old} -> {version}")
    return 0


def cmd_check(*, require_clean: bool, skip_tests: bool) -> int:
    version = read_current_version()
    validate_semver(version)
    _check_pyproject_dynamic()
    _check_changelog(version)
    if require_clean:
        _check_clean_working_copy()
    if not skip_tests:
        no_proxy = {"NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
        _run(["uv", "run", "pytest"], extra_env=no_proxy)
        _run(["uv", "run", "ruff", "check", "."])
        _run(["uv", "run", "ruff", "format", "--check", "."])
        _run(["uv", "run", "mypy", "src", "tests"])
    print(f"Release check passed for v{version}")
    return 0


def cmd_tag(*, target_ref: str) -> int:
    version = read_current_version()
    tag = f"v{version}"
    validate_semver(version)
    _check_pyproject_dynamic()
    _check_changelog(version)
    _check_clean_working_copy()

    existing = subprocess.run(
        ["git", "tag", "-l", tag],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    if existing:
        raise RuntimeError(f"Tag {tag} already exists")

    _run(["git", "tag", "-a", tag, target_ref, "-m", f"Release {tag}"])
    print(f"Created annotated tag {tag} on {target_ref}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SemVer release helper for bundlestore")
    sub = parser.add_subparsers(dest="cmd", required=True)

    bump_p = sub.add_parser("bump", help="Bump __version__, test_init.py, and CHANGELOG.md")
    bump_p.add_argument("version", help="Target SemVer version (e.g. 0.2.0)")

    check_p = sub.add_parser("check", help="Validate version, changelog, and test/lint/type gates")
    check_p.add_argument(
        "--require-clean", action="store_true", help="Fail if jj working copy has changes"
    )
    check_p.add_argument("--skip-tests", action="store_true", help="Skip pytest/ruff/mypy checks")

    tag_p = sub.add_parser("tag", help="Create annotated git tag v<version> after checks")
    tag_p.add_argument("--ref", default="main", help="Git ref to tag (default: main)")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "bump":
            return cmd_bump(args.version)
        if args.cmd == "check":
            return cmd_check(require_clean=args.require_clean, skip_tests=args.skip_tests)
        return cmd_tag(target_ref=args.ref)
    except Exception as exc:
        sys.stderr.write(f"Release error: {exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

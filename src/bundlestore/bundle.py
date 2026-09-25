"""
Git bundle generation, header parsing, verification, and ingress unbundling for bundlestore.
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


class BundleError(Exception):
    """Base exception for Git bundle operations."""


class BundleCreationError(BundleError):
    """Raised when 'git bundle create' fails."""


class BundleVerificationError(BundleError):
    """Raised when bundle signature or prerequisites are invalid."""


class BundleIngressError(BundleError):
    """Raised when 'git bundle unbundle' fails."""


@dataclass
class BundleHeader:
    """Represents metadata parsed from a Git bundle header."""

    version: int
    prerequisites: list[str] = field(default_factory=list)
    references: dict[str, str] = field(default_factory=dict)
    capabilities: dict[str, str] = field(default_factory=dict)


def read_bundle_header(bundle_path: Path | str) -> BundleHeader:
    """
    Parses Git bundle v2 / v3 header directly from file bytes.

    Specification:
      First line: '# v2 git bundle' or '# v3 git bundle'
      Capabilities (v3): '@<key>=<value>' or '@<key>'
      Prerequisites: '-<oid>[ <comment>]'
      References: '<oid> <refname>'
      Empty line marks end of header, followed by packfile binary stream.
    """
    path = Path(bundle_path)
    if not path.is_file():
        raise BundleVerificationError(f"Bundle file not found: {path}")

    try:
        with path.open("rb") as f:
            first_line = f.readline().decode("utf-8", errors="replace").strip()
            version_match = re.match(r"^# v(\d+) git bundle$", first_line)
            if not version_match:
                raise BundleVerificationError(
                    f"Invalid bundle header signature in {path}: {first_line!r}"
                )
            version = int(version_match.group(1))
            if version not in (2, 3):
                raise BundleVerificationError(f"Unsupported bundle version {version} in {path}")

            prerequisites: list[str] = []
            references: dict[str, str] = {}
            capabilities: dict[str, str] = {}

            while True:
                raw_line = f.readline()
                if not raw_line:
                    raise BundleVerificationError(f"Premature end of bundle header in {path}")
                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                if not line:
                    # Blank line signals end of header
                    break

                if line.startswith("@"):
                    # Capability (v3)
                    cap_part = line[1:].strip()
                    if "=" in cap_part:
                        k, v = cap_part.split("=", 1)
                        capabilities[k] = v
                    else:
                        capabilities[cap_part] = ""
                elif line.startswith("-"):
                    # Prerequisite: -<oid> [comment]
                    parts = line[1:].strip().split(None, 1)
                    if not parts or not parts[0]:
                        raise BundleVerificationError(
                            f"Malformed prerequisite line in {path}: {line}"
                        )
                    prerequisites.append(parts[0])
                else:
                    # Reference: <oid> <refname>
                    parts = line.split(None, 1)
                    if len(parts) != 2 or not parts[0] or not parts[1]:
                        raise BundleVerificationError(f"Malformed reference line in {path}: {line}")
                    references[parts[1]] = parts[0]

            return BundleHeader(
                version=version,
                prerequisites=prerequisites,
                references=references,
                capabilities=capabilities,
            )
    except OSError as exc:
        raise BundleVerificationError(f"Failed to read bundle at {path}: {exc}") from exc


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("GIT_DIR", None)
    env.pop("GIT_WORK_TREE", None)
    return env


def create_bundle(
    repo_path: Path | str,
    bundle_path: Path | str,
    rev_range: str | list[str],
    git_bin: str = "git",
) -> Path:
    """
    Invokes 'git bundle create' to generate a Git bundle for the specified revision range.
    """
    repo = Path(repo_path)
    bundle = Path(bundle_path)
    bundle.parent.mkdir(parents=True, exist_ok=True)

    ranges = [rev_range] if isinstance(rev_range, str) else list(rev_range)
    cmd = [git_bin, "-C", str(repo), "bundle", "create", str(bundle), *ranges]

    res = subprocess.run(cmd, env=_clean_env(), capture_output=True, text=True, check=False)
    if res.returncode != 0:
        err = res.stderr.strip() or res.stdout.strip() or f"exit code {res.returncode}"
        raise BundleCreationError(f"Failed to create bundle at {bundle}: {err}")

    return bundle


def verify_bundle(
    repo_path: Path | str,
    bundle_path: Path | str,
    git_bin: str = "git",
) -> BundleHeader:
    """
    Validates bundle integrity and ensures all prerequisites exist in repo_path.
    """
    repo = Path(repo_path)
    bundle = Path(bundle_path)

    cmd = [git_bin, "-C", str(repo), "bundle", "verify", str(bundle)]
    res = subprocess.run(cmd, env=_clean_env(), capture_output=True, text=True, check=False)
    if res.returncode != 0:
        err = res.stderr.strip() or res.stdout.strip() or f"exit code {res.returncode}"
        raise BundleVerificationError(f"Bundle verification failed for {bundle}: {err}")

    return read_bundle_header(bundle)


def unbundle(
    repo_path: Path | str,
    bundle_path: Path | str,
    git_bin: str = "git",
) -> dict[str, str]:
    """
    Unbundles bundle objects into repo_path's object store and returns the unpacked references.
    """
    repo = Path(repo_path)
    bundle = Path(bundle_path)

    cmd = [git_bin, "-C", str(repo), "bundle", "unbundle", str(bundle)]
    res = subprocess.run(cmd, env=_clean_env(), capture_output=True, text=True, check=False)
    if res.returncode != 0:
        err = res.stderr.strip() or res.stdout.strip() or f"exit code {res.returncode}"
        raise BundleIngressError(f"Failed to unbundle {bundle} into {repo}: {err}")

    # Parse unpacked refs from stdout; fallback to reading header if stdout format differs
    unpacked_refs: dict[str, str] = {}
    for line in res.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) == 2:
            unpacked_refs[parts[1]] = parts[0]

    if not unpacked_refs:
        header = read_bundle_header(bundle)
        unpacked_refs = dict(header.references)

    return unpacked_refs

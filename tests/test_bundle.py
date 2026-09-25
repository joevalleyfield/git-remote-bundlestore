from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from bundlestore.bundle import (
    BundleCreationError,
    BundleIngressError,
    BundleVerificationError,
    create_bundle,
    read_bundle_header,
    unbundle,
    verify_bundle,
)


def _init_repo(path: Path, content: str = "version 1") -> Path:
    subprocess.run(["git", "init", "-b", "main", str(path)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "Tester"], check=True)
    subprocess.run(
        ["git", "-C", str(path), "config", "user.email", "tester@example.com"], check=True
    )
    (path / "file1.txt").write_text(content)
    subprocess.run(["git", "-C", str(path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(path), "commit", "-m", f"Commit {content}"], check=True)
    return path


def _add_commit(path: Path, msg: str = "Commit 2") -> str:
    (path / "file2.txt").write_text(msg)
    subprocess.run(["git", "-C", str(path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(path), "commit", "-m", msg], check=True)
    res = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    )
    return res.stdout.strip()


def test_read_bundle_header_v2_and_v3(tmp_path: Path) -> None:
    # Synthesize a v2 bundle header
    v2_bundle = tmp_path / "test_v2.bundle"
    v2_content = (
        b"# v2 git bundle\n"
        b"-1111111111111111111111111111111111111111 prerequisite commit\n"
        b"2222222222222222222222222222222222222222 refs/heads/main\n"
        b"\n"
        b"PACKfakebinarystream"
    )
    v2_bundle.write_bytes(v2_content)

    header = read_bundle_header(v2_bundle)
    assert header.version == 2
    assert header.prerequisites == ["1111111111111111111111111111111111111111"]
    assert header.references == {"refs/heads/main": "2222222222222222222222222222222222222222"}
    assert header.capabilities == {}

    # Synthesize a v3 bundle header with capabilities
    v3_bundle = tmp_path / "test_v3.bundle"
    v3_content = (
        b"# v3 git bundle\n"
        b"@object-format=sha1\n"
        b"@filter\n"
        b"-3333333333333333333333333333333333333333\n"
        b"4444444444444444444444444444444444444444 refs/heads/feature\n"
        b"\n"
        b"PACKdata"
    )
    v3_bundle.write_bytes(v3_content)

    header3 = read_bundle_header(v3_bundle)
    assert header3.version == 3
    assert header3.capabilities == {"object-format": "sha1", "filter": ""}
    assert header3.prerequisites == ["3333333333333333333333333333333333333333"]
    assert header3.references == {"refs/heads/feature": "4444444444444444444444444444444444444444"}


def test_read_bundle_header_errors(tmp_path: Path) -> None:
    missing = tmp_path / "nonexistent.bundle"
    with pytest.raises(BundleVerificationError, match="Bundle file not found"):
        read_bundle_header(missing)

    invalid_sig = tmp_path / "bad_sig.bundle"
    invalid_sig.write_text("Not a bundle header\n\n")
    with pytest.raises(BundleVerificationError, match="Invalid bundle header signature"):
        read_bundle_header(invalid_sig)

    bad_version = tmp_path / "bad_version.bundle"
    bad_version.write_text("# v4 git bundle\n\n")
    with pytest.raises(BundleVerificationError, match="Unsupported bundle version"):
        read_bundle_header(bad_version)

    premature_eof = tmp_path / "eof.bundle"
    premature_eof.write_text("# v2 git bundle\n1111 refs/heads/main")
    with pytest.raises(BundleVerificationError, match="Premature end of bundle header"):
        read_bundle_header(premature_eof)

    bad_prereq = tmp_path / "bad_prereq.bundle"
    bad_prereq.write_text("# v2 git bundle\n-\n\n")
    with pytest.raises(BundleVerificationError, match="Malformed prerequisite line"):
        read_bundle_header(bad_prereq)

    bad_ref = tmp_path / "bad_ref.bundle"
    bad_ref.write_text("# v2 git bundle\nonlyonepart\n\n")
    with pytest.raises(BundleVerificationError, match="Malformed reference line"):
        read_bundle_header(bad_ref)

    # Simulate OSError during open
    bundle = tmp_path / "oserror.bundle"
    bundle.write_bytes(b"# v2 git bundle\n\n")
    with patch.object(Path, "open", side_effect=OSError("Read error")):
        with pytest.raises(BundleVerificationError, match="Failed to read bundle"):
            read_bundle_header(bundle)


def test_create_and_verify_bundle(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    bundle_path = tmp_path / "bundles" / "full.bundle"

    # Create root bundle
    created = create_bundle(repo, bundle_path, "main")
    assert created.exists()

    # Verify bundle
    header = verify_bundle(repo, bundle_path)
    assert "refs/heads/main" in header.references
    assert header.prerequisites == []

    # Create incremental thin bundle
    commit2_oid = _add_commit(repo, "Commit 2")
    thin_bundle = tmp_path / "bundles" / "thin.bundle"
    create_bundle(repo, thin_bundle, ["HEAD~1..HEAD"])

    thin_header = verify_bundle(repo, thin_bundle)
    assert len(thin_header.prerequisites) == 1
    assert "HEAD" in thin_header.references
    assert thin_header.references["HEAD"] == commit2_oid


def test_create_bundle_failure(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    bundle_path = tmp_path / "bundles" / "fail.bundle"

    with pytest.raises(BundleCreationError, match="Failed to create bundle"):
        create_bundle(repo, bundle_path, "nonexistent-branch")


def test_verify_bundle_missing_prerequisites(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo", content="base-repo")
    _add_commit(repo, "Commit 2")

    thin_bundle = tmp_path / "thin.bundle"
    create_bundle(repo, thin_bundle, ["HEAD~1..HEAD"])

    # Fresh repository lacking the prerequisite
    fresh_repo = _init_repo(tmp_path / "fresh_repo", content="other-history")
    with pytest.raises(BundleVerificationError, match="Bundle verification failed"):
        verify_bundle(fresh_repo, thin_bundle)


def test_unbundle_success(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    bundle_path = tmp_path / "full.bundle"
    create_bundle(repo, bundle_path, "main")

    # Target empty repo
    dest_repo = tmp_path / "dest"
    dest_repo.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(dest_repo)], check=True, capture_output=True)

    unpacked = unbundle(dest_repo, bundle_path)
    assert "refs/heads/main" in unpacked

    # Verify object exists in dest_repo
    oid = unpacked["refs/heads/main"]
    cat_res = subprocess.run(
        ["git", "-C", str(dest_repo), "cat-file", "-e", oid],
        capture_output=True,
    )
    assert cat_res.returncode == 0


def test_unbundle_parsing_stdout_lines(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    bundle_path = tmp_path / "full.bundle"
    create_bundle(repo, bundle_path, "main")

    dest_repo = tmp_path / "dest"
    dest_repo.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(dest_repo)], check=True, capture_output=True)

    # Test stdout lines: blank lines, single-word line, valid 2-part line
    mock_stdout = "\n   \nsingleword\n5555555555555555555555555555555555555555 refs/heads/custom\n"
    mock_res = subprocess.CompletedProcess(args=[], returncode=0, stdout=mock_stdout, stderr="")
    with patch("subprocess.run", return_value=mock_res):
        unpacked = unbundle(dest_repo, bundle_path)
        assert unpacked == {"refs/heads/custom": "5555555555555555555555555555555555555555"}


def test_unbundle_fallback_when_stdout_empty(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    bundle_path = tmp_path / "full.bundle"
    create_bundle(repo, bundle_path, "main")

    dest_repo = tmp_path / "dest"
    dest_repo.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(dest_repo)], check=True, capture_output=True)

    # Mock subprocess.run returning returncode 0 with empty stdout to test fallback
    mock_res = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
    with patch("subprocess.run", return_value=mock_res):
        unpacked = unbundle(dest_repo, bundle_path)
        assert "refs/heads/main" in unpacked


def test_unbundle_failure(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    corrupt_bundle = tmp_path / "corrupt.bundle"
    corrupt_bundle.write_bytes(b"# v2 git bundle\n\nPACKcorrupted")

    with pytest.raises(BundleIngressError, match="Failed to unbundle"):
        unbundle(repo, corrupt_bundle)

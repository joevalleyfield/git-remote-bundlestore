from __future__ import annotations

import io
from pathlib import Path
from unittest.mock import patch

import pytest

from bundlestore.cli import main, main_remote_helper


def test_main_remote_helper_usage(capsys: pytest.CaptureFixture[str]) -> None:
    ret = main_remote_helper([])
    assert ret == 1
    err = capsys.readouterr().err
    assert "Usage: git-remote-bundlestore" in err


def test_main_remote_helper_execution(tmp_path: Path) -> None:
    # Run with capabilities command over mocked stdin
    in_s = io.StringIO("capabilities\n\n")
    out_s = io.StringIO()
    with patch("sys.stdin", in_s), patch("sys.stdout", out_s):
        ret = main_remote_helper(["origin", f"bundlestore::{tmp_path}"])
        assert ret == 0
        assert "*push\n" in out_s.getvalue()


def test_cli_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    from bundlestore import __version__

    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])
    assert exc_info.value.code == 0
    assert f"bundlestore {__version__}" in capsys.readouterr().out


def test_cli_init_and_failure(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store_dir = tmp_path / "store"
    # Success
    ret = main(["init", str(store_dir), "--default-branch", "refs/heads/trunk"])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Initialized empty bundlestore" in out

    # Failure: already initialized
    ret_fail = main(["init", str(store_dir)])
    assert ret_fail == 1
    err = capsys.readouterr().err
    assert "Error:" in err


def test_cli_status_and_refs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    store_dir = tmp_path / "store"
    main(["init", str(store_dir)])
    capsys.readouterr()

    # Status success
    ret_status = main(["status", str(store_dir)])
    assert ret_status == 0
    status_out = capsys.readouterr().out
    assert "BundleStore:" in status_out
    assert "Store ID:" in status_out

    # Status failure (non-existent store)
    ret_status_fail = main(["status", str(tmp_path / "missing")])
    assert ret_status_fail == 1
    assert "Error:" in capsys.readouterr().err

    # Refs on empty store
    ret_refs_empty = main(["refs", str(store_dir)])
    assert ret_refs_empty == 0
    assert "No references in store." in capsys.readouterr().out

    # Refs with content
    from bundlestore.store import BundleStore, JournalEntry

    store = BundleStore.load_store(store_dir)
    entry = JournalEntry(
        seq=1,
        entry_id="abc",
        client_id="test",
        timestamp="now",
        bundle_file="incoming/b.bundle",
        ref_name="refs/heads/main",
        new_oid="1111" * 10,
    )
    store.record_journal_entry(entry)

    ret_refs = main(["refs", str(store_dir)])
    assert ret_refs == 0
    refs_out = capsys.readouterr().out
    assert "refs/heads/main" in refs_out

    # Refs failure
    ret_refs_fail = main(["refs", str(tmp_path / "missing")])
    assert ret_refs_fail == 1
    assert "Error:" in capsys.readouterr().err


def test_cli_upgrade_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from bundlestore.store import BundleStore

    store_dir = tmp_path / "v1_store"
    BundleStore.init_store(store_dir, schema_version=1)

    ret = main(["upgrade", str(store_dir)])
    assert ret == 0
    out = capsys.readouterr().out
    assert "Upgraded bundlestore" in out
    assert "schema v2" in out

    # Upgrade failure on missing store
    ret_fail = main(["upgrade", str(tmp_path / "missing")])
    assert ret_fail == 1
    assert "Error:" in capsys.readouterr().err

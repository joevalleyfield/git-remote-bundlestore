from __future__ import annotations

import io
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from bundlestore.cli import main
from bundlestore.compaction import CompactionError, major_compaction, minor_compaction
from bundlestore.remote_helper import RemoteHelper
from bundlestore.store import BundleStore


def _init_repo_with_commits(path: Path) -> Path:
    subprocess.run(["git", "init", "-b", "main", str(path)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "Tester"], check=True)
    subprocess.run(["git", "-C", str(path), "config", "user.email", "test@example.com"], check=True)
    (path / "file1.txt").write_text("v1\n")
    subprocess.run(["git", "-C", str(path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(path), "commit", "-m", "Commit 1"], check=True)
    return path


def test_minor_compaction_empty_incoming(tmp_path: Path) -> None:
    store = BundleStore.init_store(tmp_path / "store")
    res = minor_compaction(store)
    assert res is None


def test_compaction_no_active_references(tmp_path: Path) -> None:
    store = BundleStore.init_store(tmp_path / "store")
    # Fake an incoming bundle but with no references
    store.write_incoming_bundle("dummy.bundle", b"# v2 git bundle\n\nPACK")

    with pytest.raises(CompactionError, match="Cannot compact store with no active references"):
        minor_compaction(store)

    with pytest.raises(CompactionError, match="Cannot compact store with no active references"):
        major_compaction(store)


def test_minor_and_major_compaction_workflow(tmp_path: Path) -> None:
    repo = _init_repo_with_commits(tmp_path / "repo")
    store_dir = tmp_path / "store"

    # Push commit 1 to store (creates incoming bundle 1)
    in_s = io.StringIO("push refs/heads/main:refs/heads/main\n\n")
    out_s = io.StringIO()
    helper = RemoteHelper(
        "origin", str(store_dir), repo_path=repo / ".git", in_stream=in_s, out_stream=out_s
    )
    helper.run()

    store = BundleStore.load_store(store_dir)
    assert len(store.list_bundles("incoming")) == 1

    # 1. Run minor compaction (incoming -> peer-unique delta)
    delta1 = minor_compaction(store, client_id="host/a")
    assert delta1 is not None
    assert delta1.exists()
    assert delta1.name.startswith("delta-")
    assert "-host_a-" in delta1.name
    assert delta1.name.endswith(".bundle")
    assert len(store.list_bundles("deltas")) == 1
    assert len(store.list_bundles("incoming")) == 0

    # Push commit 2 (creates incoming bundle 2)
    (repo / "file2.txt").write_text("v2\n")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "Commit 2"], check=True)

    in_s2 = io.StringIO("push refs/heads/main:refs/heads/main\n\n")
    out_s2 = io.StringIO()
    helper2 = RemoteHelper(
        "origin", str(store_dir), repo_path=repo / ".git", in_stream=in_s2, out_stream=out_s2
    )
    helper2.run()

    assert len(store.list_bundles("incoming")) == 1

    # Second minor compaction (unbundles delta1 and incoming2)
    delta2 = minor_compaction(store)
    assert delta2 is not None
    assert delta2.exists()
    assert len(store.list_bundles("deltas")) == 2
    assert len(store.list_bundles("incoming")) == 0

    # 2. Run major compaction (deltas -> base snapshot)
    base_snapshot = major_compaction(store)
    assert base_snapshot.exists()
    assert len(store.list_bundles("snapshots")) == 1
    assert len(store.list_bundles("deltas")) == 0
    assert len(store.list_bundles("incoming")) == 0

    # Verify manifest updated with compacted_entry_ids
    manifest = store.read_manifest()
    assert manifest.base_snapshot == base_snapshot.name
    assert "refs/heads/main" in manifest.refs
    assert manifest.last_journal_seq > 0
    assert set(manifest.compacted_entry_ids) == {e.entry_id for e in store.list_journal_entries()}

    # Push commit 3 to test minor compaction with existing base snapshot
    (repo / "file3.txt").write_text("v3\n")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "Commit 3"], check=True)

    in_s3 = io.StringIO("push refs/heads/main:refs/heads/main\n\n")
    out_s3 = io.StringIO()
    helper3 = RemoteHelper(
        "origin", str(store_dir), repo_path=repo / ".git", in_stream=in_s3, out_stream=out_s3
    )
    helper3.run()

    # Minor compaction on top of base snapshot
    delta3 = minor_compaction(store)
    assert delta3 is not None
    assert delta3.exists()
    assert len(store.list_bundles("deltas")) == 1

    # Push commit 4 directly into incoming without minor compaction first
    (repo / "file4.txt").write_text("v4\n")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "Commit 4"], check=True)

    in_s4 = io.StringIO("push refs/heads/main:refs/heads/main\n\n")
    out_s4 = io.StringIO()
    helper4 = RemoteHelper(
        "origin", str(store_dir), repo_path=repo / ".git", in_stream=in_s4, out_stream=out_s4
    )
    helper4.run()

    assert len(store.list_bundles("incoming")) == 1

    # Run second major compaction to verify old base snapshot cleanup and incoming cleanup
    base2 = major_compaction(store)
    assert base2.exists()
    assert base2 != base_snapshot
    assert not base_snapshot.exists()
    assert len(store.list_bundles("snapshots")) == 1
    assert len(store.list_bundles("incoming")) == 0
    assert len(store.list_bundles("deltas")) == 0


def test_compaction_failure_cleanup(tmp_path: Path) -> None:
    repo = _init_repo_with_commits(tmp_path / "repo")
    store_dir = tmp_path / "store"

    in_s = io.StringIO("push refs/heads/main:refs/heads/main\n\n")
    out_s = io.StringIO()
    helper = RemoteHelper(
        "origin", str(store_dir), repo_path=repo / ".git", in_stream=in_s, out_stream=out_s
    )
    helper.run()

    store = BundleStore.load_store(store_dir)

    with patch(
        "bundlestore.compaction.create_bundle", side_effect=Exception("Bundle creation failed")
    ):
        with pytest.raises(CompactionError, match="Failed to create delta bundle"):
            minor_compaction(store)

    with patch(
        "bundlestore.compaction.create_bundle", side_effect=Exception("Snapshot creation failed")
    ):
        with pytest.raises(CompactionError, match="Failed to create major snapshot bundle"):
            major_compaction(store)


def test_cli_compact_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = _init_repo_with_commits(tmp_path / "repo")
    store_dir = tmp_path / "store"

    # Push commit
    in_s = io.StringIO("push refs/heads/main:refs/heads/main\n\n")
    out_s = io.StringIO()
    helper = RemoteHelper(
        "origin", str(store_dir), repo_path=repo / ".git", in_stream=in_s, out_stream=out_s
    )
    helper.run()

    # CLI minor compact
    ret = main(["compact", str(store_dir)])
    assert ret == 0
    assert "Minor compaction completed" in capsys.readouterr().out

    # CLI minor compact when empty
    ret_empty = main(["compact", str(store_dir)])
    assert ret_empty == 0
    assert "No incoming bundles to compact." in capsys.readouterr().out

    # CLI major compact
    ret_major = main(["compact", str(store_dir), "--major"])
    assert ret_major == 0
    assert "Major compaction completed" in capsys.readouterr().out

    # CLI compact failure
    ret_fail = main(["compact", str(tmp_path / "nonexistent")])
    assert ret_fail == 1
    assert "Error:" in capsys.readouterr().err


def test_compaction_missing_base_snapshot_file(tmp_path: Path) -> None:
    repo = _init_repo_with_commits(tmp_path / "repo")
    store_dir = tmp_path / "store"
    in_s = io.StringIO("push refs/heads/main:refs/heads/main\n\n")
    out_s = io.StringIO()
    helper = RemoteHelper(
        "origin", str(store_dir), repo_path=repo / ".git", in_stream=in_s, out_stream=out_s
    )
    helper.run()

    store = BundleStore.load_store(store_dir)
    manifest = store.read_manifest()
    manifest.base_snapshot = "ghost.bundle"
    store.write_manifest(manifest)

    with pytest.raises(CompactionError, match="Base snapshot bundle missing"):
        minor_compaction(store)

    with pytest.raises(CompactionError, match="Base snapshot bundle missing"):
        major_compaction(store)


def test_worm_gc_compaction_lifecycle_and_gc_store(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from bundlestore.compaction import gc_store, parse_duration
    from bundlestore.store import StoreError

    assert parse_duration("0s") == 0.0
    assert parse_duration("2m") == 120.0
    assert parse_duration("1h") == 3600.0
    assert parse_duration("1d") == 86400.0
    with pytest.raises(StoreError, match="Invalid duration"):
        parse_duration("forever")

    repo = _init_repo_with_commits(tmp_path / "repo")
    store_dir = tmp_path / "store"
    BundleStore.init_store(store_dir, required_writer_features=["worm-gc"])

    # Push commit 1
    RemoteHelper(
        "origin",
        str(store_dir),
        repo_path=repo / ".git",
        in_stream=io.StringIO("push refs/heads/main:refs/heads/main\n\n"),
        out_stream=io.StringIO(),
    ).run()

    store = BundleStore.load_store(store_dir)
    # Minor compaction under worm-gc does NOT unlink incoming/, writes delta sidecar
    delta1 = minor_compaction(store, client_id="peer_a")
    assert delta1 is not None
    assert delta1.with_suffix(".json").exists()
    assert len(store.list_bundles("incoming")) == 1
    assert store.list_active_bundles("incoming") == []
    # Second minor_compaction sees no active incoming and returns None (no loop!)
    assert minor_compaction(store, client_id="peer_a") is None

    # Major compaction #1 under worm-gc does NOT unlink delta1 or incoming/
    snap1 = major_compaction(store, client_id="peer_a")
    assert delta1.exists()
    assert len(store.list_bundles("incoming")) == 1
    assert store.list_active_bundles("deltas") == []
    assert store.list_active_bundles("incoming") == []

    # Push commit 2 and run major compaction #2 (creates snap2, keeps snap1 on disk)
    (repo / "file2.txt").write_text("v2\n")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "Commit 2"], check=True)
    RemoteHelper(
        "origin",
        str(store_dir),
        repo_path=repo / ".git",
        in_stream=io.StringIO("push refs/heads/main:refs/heads/main\n\n"),
        out_stream=io.StringIO(),
    ).run()
    snap2 = major_compaction(store, client_id="peer_a")
    assert snap1.exists()
    assert snap2.exists()

    # Fetch into fresh repo succeeds while old bundles are still on disk
    fresh = tmp_path / "fresh"
    subprocess.run(["git", "init", "-b", "main", str(fresh)], check=True, capture_output=True)
    tip2 = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    out_f = io.StringIO()
    RemoteHelper(
        "origin",
        str(store_dir),
        repo_path=fresh / ".git",
        in_stream=io.StringIO(f"fetch {tip2} refs/heads/main\n\n"),
        out_stream=out_f,
    ).run()
    assert out_f.getvalue() == "\n"

    # GC with 24h grace window reclaims nothing yet (all files are fresh)
    report_wait = gc_store(store, older_than_seconds=86400.0)
    assert report_wait.total_removed == 0

    # GC dry-run with 0s reports all superseded files without deleting them
    ret_dry = main(["gc", "--older-than", "0s", "--dry-run", str(store_dir)])
    assert ret_dry == 0
    dry_out = capsys.readouterr().out
    assert "GC dry-run:" in dry_out
    assert snap1.exists()

    # GC real run with 0s reclaims superseded snapshot, delta + sidecar, incoming, journal, old manifest
    ret_gc = main(["gc", "--older-than", "0s", str(store_dir)])
    assert ret_gc == 0
    gc_out = capsys.readouterr().out
    assert "GC completed:" in gc_out
    assert not snap1.exists()
    assert snap2.exists()
    assert store.list_bundles("deltas") == []
    assert not delta1.with_suffix(".json").exists()
    assert store.list_bundles("incoming") == []
    assert store.list_journal_entries() == []
    assert len(store.list_manifest_generations()) == 1

    # CLI gc error on invalid duration
    ret_err = main(["gc", "--older-than", "bogus", str(store_dir)])
    assert ret_err == 1
    assert "Error:" in capsys.readouterr().err

    # Uninitialized / missing dirs edge cases in _folded_incoming_from_deltas & gc_store
    empty_store = BundleStore.init_store(tmp_path / "empty_gc")
    empty_store.deltas_dir.rmdir()
    empty_store.journal_dir.rmdir()
    empty_store.manifests_dir.rmdir()
    assert empty_store.list_active_bundles("incoming") == []
    assert gc_store(empty_store, older_than_seconds=0.0).total_removed == 0

    # GC with a compacted delta that has NO .json sidecar, plus an uncompacted journal entry
    from bundlestore.store import JournalEntry

    edge_store = BundleStore.init_store(tmp_path / "edge_gc", required_writer_features=["worm-gc"])
    orphan_delta = edge_store.deltas_dir / "delta-old.bundle"
    orphan_delta.write_bytes(b"# v2 git bundle\n")
    em = edge_store.read_manifest()
    em.compacted_bundles = ["deltas/delta-old.bundle"]
    edge_store.write_manifest(em)
    edge_store.record_journal_entry(
        JournalEntry(
            seq=1,
            entry_id="uncompacted-1",
            client_id="peer_a",
            timestamp="2026-12-14T00:00:00Z",
            bundle_file="incoming/pending.bundle",
            ref_name="refs/heads/main",
            new_oid="1111" * 10,
        )
    )
    edge_rep = gc_store(edge_store, older_than_seconds=0.0)
    assert len(edge_rep.removed_deltas) == 1
    assert len(edge_rep.removed_journal) == 0

    # Fetch when manifest.base_snapshot is missing on disk reports sync incomplete cleanly
    em.base_snapshot = "missing-snap.bundle"
    edge_store.write_manifest(em)
    err_f = io.StringIO()
    h_missing = RemoteHelper(
        "origin",
        str(tmp_path / "edge_gc"),
        repo_path=fresh / ".git",
        in_stream=io.StringIO(f"fetch {'9999' * 10} refs/heads/main\n\n"),
        out_stream=io.StringIO(),
        err_stream=err_f,
    )
    assert h_missing.run() == 1
    assert "sync incomplete" in err_f.getvalue()


def test_minor_compaction_strictly_incremental_and_empty_delta(tmp_path: Path) -> None:
    from bundlestore.bundle import read_bundle_header

    repo = _init_repo_with_commits(tmp_path / "repo")
    store_dir = tmp_path / "store"
    oid1 = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    RemoteHelper(
        "origin",
        str(store_dir),
        repo_path=repo / ".git",
        in_stream=io.StringIO("push refs/heads/main:refs/heads/main\n\n"),
        out_stream=io.StringIO(),
    ).run()
    store = BundleStore.load_store(store_dir)
    delta1 = minor_compaction(store, client_id="peer_a")
    assert delta1 is not None

    # Push commit 2 -> delta2 must list oid1 as a prerequisite (strictly incremental!)
    (repo / "file2.txt").write_text("v2\n")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "Commit 2"], check=True)
    RemoteHelper(
        "origin",
        str(store_dir),
        repo_path=repo / ".git",
        in_stream=io.StringIO("push refs/heads/main:refs/heads/main\n\n"),
        out_stream=io.StringIO(),
    ).run()
    delta2 = minor_compaction(store, client_id="peer_a")
    assert delta2 is not None
    assert oid1 in read_bundle_header(delta2).prerequisites

    # Duplicate incoming bundle already covered by delta1+delta2 -> empty delta returns None
    store.write_incoming_bundle("dup.bundle", delta2.read_bytes())
    assert minor_compaction(store, client_id="peer_a") is None
    assert store.list_bundles("incoming") == []

    # Same empty-delta check under worm-gc does not unlink incoming/
    store.upgrade_store(required_writer_features=["worm-gc"])
    store.write_incoming_bundle("dup-worm.bundle", delta2.read_bytes())
    assert minor_compaction(store, client_id="peer_a") is None
    assert len(store.list_bundles("incoming")) == 1


def test_auto_compact_thresholds_cooldown_and_nonfatal_push(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bundlestore.compaction import auto_compact

    repo = _init_repo_with_commits(tmp_path / "repo")
    store_dir = tmp_path / "store"

    # Push 1 with BUNDLESTORE_AUTO_COMPACT=0 -> stays in incoming/
    monkeypatch.setenv("BUNDLESTORE_AUTO_COMPACT", "0")
    RemoteHelper(
        "origin",
        str(store_dir),
        repo_path=repo / ".git",
        in_stream=io.StringIO("push refs/heads/main:refs/heads/main\n\n"),
        out_stream=io.StringIO(),
    ).run()
    store = BundleStore.load_store(store_dir)
    assert len(store.list_active_bundles("incoming")) == 1

    # auto_compact with threshold=1 compacts incoming -> delta, then major_threshold=1 -> snapshot
    res = auto_compact(
        store, client_id="peer_a", minor_threshold=1, major_threshold=1, cooldown_seconds=0.0
    )
    assert res is not None
    assert res.parent == store.snapshots_dir

    # Cooldown suppresses immediate re-compaction, then allows once elapsed
    assert (
        auto_compact(
            store, client_id="peer_a", minor_threshold=0, major_threshold=0, cooldown_seconds=3600.0
        )
        is None
    )
    import os

    old_ts = 1000.0
    for mf in store.manifests_dir.glob("*.json"):
        os.utime(mf, (old_ts, old_ts))
    assert (
        auto_compact(
            store, client_id="peer_a", minor_threshold=99, major_threshold=99, cooldown_seconds=1.0
        )
        is None
    )

    # Push 2 with auto-compact enabled and CompactionError mocked -> push STILL succeeds (non-fatal)
    (repo / "file2.txt").write_text("v2\n")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "Commit 2"], check=True)
    monkeypatch.setenv("BUNDLESTORE_AUTO_COMPACT", "1")
    monkeypatch.setenv("BUNDLESTORE_MINOR_THRESHOLD", "1")
    monkeypatch.setenv("BUNDLESTORE_COMPACT_COOLDOWN", "0")

    out_s = io.StringIO()
    err_s = io.StringIO()
    with patch(
        "bundlestore.compaction.auto_compact", side_effect=CompactionError("transient sync lag")
    ):
        RemoteHelper(
            "origin",
            str(store_dir),
            repo_path=repo / ".git",
            in_stream=io.StringIO("push refs/heads/main:refs/heads/main\n\n"),
            out_stream=out_s,
            err_stream=err_s,
        ).run()
    assert "ok refs/heads/main\n" in out_s.getvalue()
    assert "auto-compact skipped" in err_s.getvalue()


def test_no_software_drop_in_mode_and_ingest(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _init_repo_with_commits(tmp_path / "repo")
    store_dir = tmp_path / "store"

    # Seed store and create a base snapshot
    RemoteHelper(
        "origin",
        str(store_dir),
        repo_path=repo / ".git",
        in_stream=io.StringIO("push refs/heads/main:refs/heads/main\n\n"),
        out_stream=io.StringIO(),
    ).run()
    store = BundleStore.load_store(store_dir)
    snap = major_compaction(store, client_id="peer_a")

    # No-software user clones directly from snapshots/base-*.bundle using plain git
    plain_clone = tmp_path / "plain_clone"
    subprocess.run(["git", "clone", str(snap), str(plain_clone)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(plain_clone), "config", "user.name", "Plain"], check=True)
    subprocess.run(
        ["git", "-C", str(plain_clone), "config", "user.email", "plain@example.com"], check=True
    )
    (plain_clone / "offline.txt").write_text("dropped without software\n")
    subprocess.run(["git", "-C", str(plain_clone), "add", "."], check=True)
    subprocess.run(["git", "-C", str(plain_clone), "commit", "-m", "Drop commit"], check=True)
    drop_tip = subprocess.run(
        ["git", "-C", str(plain_clone), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    # Plain git user drops an incremental bundle into drop/
    drop_file = store.drop_dir / "manual-fix.bundle"
    subprocess.run(
        ["git", "-C", str(plain_clone), "bundle", "create", str(drop_file), "origin/main..main"],
        check=True,
        capture_output=True,
    )
    drop_bytes = drop_file.read_bytes()

    # Also place a corrupt bundle and a reference-less bundle in drop/ -> both skipped cleanly
    corrupt_drop = store.drop_dir / "partial.bundle"
    corrupt_drop.write_bytes(b"not a valid bundle")
    empty_refs_drop = store.drop_dir / "norefs.bundle"
    empty_refs_drop.write_bytes(b"# v2 git bundle\n\nPACK")

    # Run CLI ingest
    ret = main(["ingest", str(store_dir)])
    assert ret == 0
    out = capsys.readouterr().out
    assert "adopted 1 bundle(s), skipped 2" in out
    assert not drop_file.exists()
    assert corrupt_drop.exists()
    assert empty_refs_drop.exists()

    # Reconciled refs fast-forwarded main to drop_tip!
    assert store.reconcile_refs()["refs/heads/main"] == drop_tip

    # Re-dropping the exact same bundle bytes is idempotent (no duplicate journal entries)
    corrupt_drop.unlink()
    empty_refs_drop.unlink()
    (store.drop_dir / "duplicate.bundle").write_bytes(drop_bytes)
    journal_count_before = len(store.list_journal_entries())
    assert main(["ingest", str(store_dir)]) == 0
    capsys.readouterr()
    assert len(store.list_journal_entries()) == journal_count_before

    # CLI ingest error on missing store
    assert main(["ingest", str(tmp_path / "nonexistent")]) == 1
    assert "Error:" in capsys.readouterr().err

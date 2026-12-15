from __future__ import annotations

from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest

from bundlestore.store import (
    NULL_OID,
    SCHEMA_VERSION,
    BundleStore,
    CorruptStoreError,
    InvalidStoreError,
    JournalEntry,
    Manifest,
    StoreError,
    StoreNotFoundError,
)


def test_manifest_roundtrip() -> None:
    manifest = Manifest(
        store_id="test-store-123",
        created_at="2026-09-24T00:00:00Z",
        default_branch="refs/heads/trunk",
        schema_version=SCHEMA_VERSION,
        base_snapshot="base-001.bundle",
        refs={"refs/heads/trunk": "abc1234"},
        last_journal_seq=5,
    )
    as_json = manifest.to_json()
    loaded = Manifest.from_json(as_json)
    assert loaded == manifest
    assert loaded.to_dict() == manifest.to_dict()


def test_manifest_invalid_schema() -> None:
    data = {
        "store_id": "test",
        "created_at": "2026-09-24T00:00:00Z",
        "schema_version": 999,
    }
    with pytest.raises(InvalidStoreError, match="Unsupported schema version"):
        Manifest.from_dict(data)


def test_manifest_missing_required_fields() -> None:
    with pytest.raises(CorruptStoreError, match="missing required fields"):
        Manifest.from_dict({"schema_version": SCHEMA_VERSION, "store_id": "test"})
    with pytest.raises(CorruptStoreError, match="missing required fields"):
        Manifest.from_dict({"schema_version": SCHEMA_VERSION, "created_at": "2026-09-24"})


def test_manifest_corrupted_json() -> None:
    with pytest.raises(CorruptStoreError, match="Failed to parse manifest JSON"):
        Manifest.from_json("{invalid json")
    with pytest.raises(CorruptStoreError, match="Manifest JSON must be an object"):
        Manifest.from_json('["not an object"]')


def test_journal_entry_roundtrip() -> None:
    entry = JournalEntry(
        seq=1,
        entry_id="entry-abc",
        client_id="macbook-pro",
        timestamp="2026-09-24T00:00:00Z",
        bundle_file="incoming/bundle-1.bundle",
        ref_name="refs/heads/main",
        old_oid="0" * 40,
        new_oid="a" * 40,
        prerequisites=["b" * 40],
    )
    as_json = entry.to_json()
    loaded = JournalEntry.from_json(as_json)
    assert loaded == entry
    assert loaded.to_dict() == entry.to_dict()


def test_journal_entry_corrupted_json() -> None:
    with pytest.raises(CorruptStoreError, match="Failed to parse JournalEntry JSON"):
        JournalEntry.from_json("not json")
    with pytest.raises(CorruptStoreError, match="JournalEntry JSON must be an object"):
        JournalEntry.from_json("123")
    with pytest.raises(CorruptStoreError, match="missing required field"):
        JournalEntry.from_dict({"seq": 1})


def test_store_init_and_load(tmp_path: Path) -> None:
    store_dir = tmp_path / "repo.bundlestore"
    store = BundleStore.init_store(store_dir, default_branch="refs/heads/main")
    assert store.manifest_path.exists()
    assert store.journal_dir.is_dir()
    assert store.snapshots_dir.is_dir()
    assert store.deltas_dir.is_dir()
    assert store.incoming_dir.is_dir()

    # Re-initialization should fail
    with pytest.raises(InvalidStoreError, match="Store already exists"):
        BundleStore.init_store(store_dir)

    # Loading the store should succeed
    loaded = BundleStore.load_store(store_dir)
    assert loaded.root == store.root
    manifest = loaded.read_manifest()
    assert manifest.default_branch == "refs/heads/main"
    assert manifest.last_journal_seq == 0


def test_store_load_errors(tmp_path: Path) -> None:
    non_existent = tmp_path / "does-not-exist"
    with pytest.raises(StoreNotFoundError, match="does not exist"):
        BundleStore.load_store(non_existent)

    file_path = tmp_path / "regular-file.txt"
    file_path.write_text("hello")
    with pytest.raises(InvalidStoreError, match="not a directory"):
        BundleStore.load_store(file_path)

    empty_dir = tmp_path / "empty-dir"
    empty_dir.mkdir()
    with pytest.raises(InvalidStoreError, match="missing manifest.json"):
        BundleStore.load_store(empty_dir)


def test_read_manifest_oserror(tmp_path: Path) -> None:
    store = BundleStore.init_store(tmp_path / "test.store")
    with patch.object(Path, "read_text", side_effect=OSError("Permission denied")):
        with pytest.raises(StoreError, match="Failed to read manifest"):
            store.read_manifest()


def test_write_manifest_oserror(tmp_path: Path) -> None:
    store = BundleStore.init_store(tmp_path / "test.store")
    manifest = store.read_manifest()
    with patch("os.replace", side_effect=OSError("Disk full")):
        with pytest.raises(StoreError, match="Failed to write manifest"):
            store.write_manifest(manifest)


def test_journal_recording_and_listing(tmp_path: Path) -> None:
    store = BundleStore.init_store(tmp_path / "test.store")
    assert store.list_journal_entries() == []
    assert store.next_journal_seq() == 1

    entry1 = JournalEntry(
        seq=1,
        entry_id=str(uuid4()),
        client_id="laptop/one",
        timestamp="2026-09-24T01:00:00Z",
        bundle_file="incoming/bundle1.bundle",
        ref_name="refs/heads/main",
        old_oid=None,
        new_oid="1111" * 10,
    )
    entry2 = JournalEntry(
        seq=2,
        entry_id=str(uuid4()),
        client_id="laptop 2",
        timestamp="2026-09-24T02:00:00Z",
        bundle_file="incoming/bundle2.bundle",
        ref_name="refs/heads/main",
        old_oid="1111" * 10,
        new_oid="2222" * 10,
    )

    path1 = store.record_journal_entry(entry1)
    path2 = store.record_journal_entry(entry2)
    assert path1.exists()
    assert path2.exists()
    assert "laptop_one" in path1.name
    assert "laptop_2" in path2.name

    # WORM violation check
    with pytest.raises(StoreError, match="WORM invariant violation"):
        store.record_journal_entry(entry1)

    assert store.next_journal_seq() == 3

    entries = store.list_journal_entries()
    assert len(entries) == 2
    assert entries[0].seq == 1
    assert entries[1].seq == 2


def test_record_journal_entry_oserror(tmp_path: Path) -> None:
    store = BundleStore.init_store(tmp_path / "test.store")
    entry = JournalEntry(
        seq=1,
        entry_id="abc",
        client_id="client",
        timestamp="now",
        bundle_file="b.bundle",
        ref_name="refs/heads/main",
        new_oid="1" * 40,
    )
    with patch("os.replace", side_effect=OSError("Read-only filesystem")):
        with pytest.raises(StoreError, match="Failed to write journal entry"):
            store.record_journal_entry(entry)


def test_list_journal_entries_errors(tmp_path: Path) -> None:
    store = BundleStore(tmp_path / "uninitialized.store")
    assert store.list_journal_entries() == []

    store = BundleStore.init_store(tmp_path / "test.store")
    bad_file = store.journal_dir / "000001-corrupt.json"
    bad_file.write_text("invalid json")
    with pytest.raises(CorruptStoreError):
        store.list_journal_entries()

    bad_file.unlink()
    entry = JournalEntry(
        seq=1,
        entry_id="abc",
        client_id="client",
        timestamp="now",
        bundle_file="b.bundle",
        ref_name="refs/heads/main",
        new_oid="1" * 40,
    )
    store.record_journal_entry(entry)
    with patch.object(Path, "read_text", side_effect=OSError("I/O error")):
        with pytest.raises(StoreError, match="Failed to read journal file"):
            store.list_journal_entries()


def test_reconcile_refs_linear_and_divergence(tmp_path: Path) -> None:
    store = BundleStore.init_store(tmp_path / "test.store")

    # Initial state: empty refs
    assert store.reconcile_refs() == {}

    # Entry 1: initial push to main
    e1 = JournalEntry(
        seq=1,
        entry_id="e1",
        client_id="hostA",
        timestamp="2026-09-24T00:00:01Z",
        bundle_file="incoming/e1.bundle",
        ref_name="refs/heads/main",
        old_oid=None,
        new_oid="aaaa" * 10,
    )
    store.record_journal_entry(e1)
    assert store.reconcile_refs() == {"refs/heads/main": "aaaa" * 10}

    # Entry 2: linear fast-forward push to main
    e2 = JournalEntry(
        seq=2,
        entry_id="e2",
        client_id="hostA",
        timestamp="2026-09-24T00:00:02Z",
        bundle_file="incoming/e2.bundle",
        ref_name="refs/heads/main",
        old_oid="aaaa" * 10,
        new_oid="bbbb" * 10,
    )
    store.record_journal_entry(e2)
    assert store.reconcile_refs() == {"refs/heads/main": "bbbb" * 10}

    # Entry 3: concurrent divergence from hostB (pushed from 'aaaa' instead of 'bbbb')
    e3 = JournalEntry(
        seq=3,
        entry_id="e3",
        client_id="hostB",
        timestamp="2026-09-24T00:00:03Z",
        bundle_file="incoming/e3.bundle",
        ref_name="refs/heads/main",
        old_oid="aaaa" * 10,
        new_oid="cccc" * 10,
    )
    store.record_journal_entry(e3)

    reconciled = store.reconcile_refs()
    assert reconciled["refs/heads/main"] == "bbbb" * 10
    diverged_ref = f"refs/heads/main-diverged-hostB-{('cccc' * 10)[:8]}"
    assert reconciled[diverged_ref] == "cccc" * 10

    # Entry 4: duplicate push reaching same tip as current tip (no-op)
    e4 = JournalEntry(
        seq=4,
        entry_id="e4",
        client_id="hostC",
        timestamp="2026-09-24T00:00:04Z",
        bundle_file="incoming/e4.bundle",
        ref_name="refs/heads/main",
        old_oid="aaaa" * 10,
        new_oid="bbbb" * 10,
    )
    store.record_journal_entry(e4)
    assert store.reconcile_refs() == reconciled

    # Entry 5: ref deletion
    e5 = JournalEntry(
        seq=5,
        entry_id="e5",
        client_id="hostA",
        timestamp="2026-09-24T00:00:05Z",
        bundle_file="incoming/e5.bundle",
        ref_name="refs/heads/main",
        old_oid="bbbb" * 10,
        new_oid=NULL_OID,
    )
    store.record_journal_entry(e5)
    reconciled_after_delete = store.reconcile_refs()
    assert "refs/heads/main" not in reconciled_after_delete
    assert diverged_ref in reconciled_after_delete


def test_reconcile_refs_colliding_disconnected_roots(tmp_path: Path) -> None:
    store = BundleStore.init_store(tmp_path / "test.store")

    e1 = JournalEntry(
        seq=1,
        entry_id="e1",
        client_id="hostA",
        timestamp="2026-12-04T00:00:01Z",
        bundle_file="incoming/e1.bundle",
        ref_name="refs/heads/main",
        old_oid=None,
        new_oid="aaaa" * 10,
    )
    e2 = JournalEntry(
        seq=2,
        entry_id="e2",
        client_id="hostB",
        timestamp="2026-12-04T00:00:02Z",
        bundle_file="incoming/e2.bundle",
        ref_name="refs/heads/main",
        old_oid=None,
        new_oid="dddd" * 10,
    )
    store.record_journal_entry(e1)
    store.record_journal_entry(e2)

    reconciled = store.reconcile_refs()
    assert reconciled["refs/heads/main"] == "aaaa" * 10
    diverged_ref = f"refs/heads/main-diverged-hostB-{('dddd' * 10)[:8]}"
    assert reconciled[diverged_ref] == "dddd" * 10


def test_reconcile_refs_skips_manifest_seq(tmp_path: Path) -> None:
    store = BundleStore.init_store(tmp_path / "test.store")
    manifest = store.read_manifest()
    manifest.refs = {"refs/heads/main": "1111" * 10}
    manifest.last_journal_seq = 2
    store.write_manifest(manifest)

    # Entry with seq <= last_journal_seq should be ignored
    e1 = JournalEntry(
        seq=2,
        entry_id="e1",
        client_id="hostA",
        timestamp="2026-09-24T00:00:01Z",
        bundle_file="incoming/e1.bundle",
        ref_name="refs/heads/main",
        old_oid=None,
        new_oid="2222" * 10,
    )
    store.record_journal_entry(e1)
    assert store.reconcile_refs() == {"refs/heads/main": "1111" * 10}

    # Entry with seq > last_journal_seq is applied
    e2 = JournalEntry(
        seq=3,
        entry_id="e2",
        client_id="hostA",
        timestamp="2026-09-24T00:00:02Z",
        bundle_file="incoming/e2.bundle",
        ref_name="refs/heads/main",
        old_oid="1111" * 10,
        new_oid="3333" * 10,
    )
    store.record_journal_entry(e2)
    assert store.reconcile_refs() == {"refs/heads/main": "3333" * 10}


def test_incoming_bundles_and_listing(tmp_path: Path) -> None:
    store = BundleStore.init_store(tmp_path / "test.store")
    assert store.list_bundles("snapshots") == []
    assert store.list_bundles("deltas") == []
    assert store.list_bundles("incoming") == []

    # Write bundle
    b1 = store.write_incoming_bundle("push-01.bundle", b"bundle binary data")
    assert b1.exists()
    assert b1.read_bytes() == b"bundle binary data"

    # WORM violation
    with pytest.raises(StoreError, match="WORM invariant violation"):
        store.write_incoming_bundle("push-01.bundle", b"overwrite")

    # Error handling during write
    with patch("os.replace", side_effect=OSError("Disk full")):
        with pytest.raises(StoreError, match="Failed to write incoming bundle"):
            store.write_incoming_bundle("push-02.bundle", b"content")

    # List bundles
    assert store.list_bundles("incoming") == [b1]

    # Non-existent dir list_bundles returns []
    uninitialized = BundleStore(tmp_path / "no-dir")
    assert uninitialized.list_bundles("snapshots") == []


def test_list_journal_entries_orders_by_timestamp_oid_entry_id(tmp_path: Path) -> None:
    store = BundleStore.init_store(tmp_path / "test.store")

    # Intentionally give earlier timestamp a HIGHER seq to prove seq is ignored for ordering
    entries_to_write = [
        JournalEntry(
            seq=1,
            entry_id="e_late",
            client_id="peerA",
            timestamp="2026-12-04T00:00:02Z",
            bundle_file="incoming/late.bundle",
            ref_name="refs/heads/main",
            new_oid="1111" * 10,
        ),
        JournalEntry(
            seq=5,
            entry_id="e_early_b",
            client_id="peerB",
            timestamp="2026-12-04T00:00:01Z",
            bundle_file="incoming/early_b.bundle",
            ref_name="refs/heads/main",
            new_oid="bbbb" * 10,
        ),
        JournalEntry(
            seq=4,
            entry_id="e_early_a2",
            client_id="peerC",
            timestamp="2026-12-04T00:00:01Z",
            bundle_file="incoming/early_a2.bundle",
            ref_name="refs/heads/main",
            new_oid="aaaa" * 10,
        ),
        JournalEntry(
            seq=9,
            entry_id="e_early_a1",
            client_id="peerD",
            timestamp="2026-12-04T00:00:01Z",
            bundle_file="incoming/early_a1.bundle",
            ref_name="refs/heads/main",
            new_oid="aaaa" * 10,
        ),
    ]
    for e in entries_to_write:
        store.record_journal_entry(e)

    ordered = store.list_journal_entries()
    assert [e.entry_id for e in ordered] == [
        "e_early_a1",
        "e_early_a2",
        "e_early_b",
        "e_late",
    ]


def test_reconcile_refs_preserves_delayed_peer_low_seq_with_compacted_entry_ids(
    tmp_path: Path,
) -> None:
    store = BundleStore.init_store(tmp_path / "test.store")
    manifest = store.read_manifest()
    manifest.refs = {"refs/heads/main": "2222" * 10}
    manifest.last_journal_seq = 5
    manifest.compacted_entry_ids = ["e1", "e2"]
    store.write_manifest(manifest)

    # Already-compacted entry is skipped
    store.record_journal_entry(
        JournalEntry(
            seq=1,
            entry_id="e1",
            client_id="peerA",
            timestamp="2026-12-04T00:00:01Z",
            bundle_file="incoming/e1.bundle",
            ref_name="refs/heads/main",
            old_oid=None,
            new_oid="1111" * 10,
        )
    )

    # Delayed offline peer entry has seq=1 <= last_journal_seq=5,
    # but is NOT in compacted_entry_ids so it must NOT be skipped
    store.record_journal_entry(
        JournalEntry(
            seq=1,
            entry_id="e_delayed",
            client_id="peerB",
            timestamp="2026-12-04T00:00:02Z",
            bundle_file="incoming/e_delayed.bundle",
            ref_name="refs/heads/main",
            old_oid="1111" * 10,
            new_oid="9999" * 10,
        )
    )

    reconciled = store.reconcile_refs()
    assert reconciled["refs/heads/main"] == "2222" * 10
    diverged_ref = f"refs/heads/main-diverged-peerB-{('9999' * 10)[:8]}"
    assert reconciled[diverged_ref] == "9999" * 10


def test_manifest_compacted_entry_ids_roundtrip_and_selection(tmp_path: Path) -> None:
    store = BundleStore.init_store(tmp_path / "test.store")
    (store.snapshots_dir / "base-a.bundle").write_bytes(b"# v2 git bundle\n")
    (store.snapshots_dir / "base-b.bundle").write_bytes(b"# v2 git bundle\n")

    # Peer A has higher last_journal_seq (5) but only compacted 1 entry
    m_a = Manifest(
        store_id="s1",
        created_at="2026-12-04T00:00:05+00:00",
        base_snapshot="base-a.bundle",
        refs={"refs/heads/main": "1111" * 10},
        last_journal_seq=5,
        compacted_entry_ids=["e1"],
    )
    # Peer B has lower last_journal_seq (2) but compacted 3 entries
    m_b = Manifest(
        store_id="s1",
        created_at="2026-12-04T00:00:02+00:00",
        base_snapshot="base-b.bundle",
        refs={"refs/heads/main": "2222" * 10},
        last_journal_seq=2,
        compacted_entry_ids=["e1", "e2", "e3"],
    )
    store.write_manifest_generation(m_a, client_id="peerA")
    store.write_manifest_generation(m_b, client_id="peerB")

    selected = store.read_manifest()
    assert selected.base_snapshot == "base-b.bundle"
    assert selected.compacted_entry_ids == ["e1", "e2", "e3"]


def test_capability_negotiation_and_upgrade_store(tmp_path: Path) -> None:
    from bundlestore.store import UnsupportedFeatureError

    # Invalid schema_version on init_store
    with pytest.raises(InvalidStoreError, match="Unsupported schema version"):
        BundleStore.init_store(tmp_path / "bad.store", schema_version=99)

    # Start as schema v1 store and upgrade explicitly to v2
    store = BundleStore.init_store(tmp_path / "v1.store", schema_version=1)
    assert store.read_manifest().schema_version == 1
    upgraded = store.upgrade_store()
    assert upgraded.schema_version == SCHEMA_VERSION
    assert store.read_manifest().schema_version == SCHEMA_VERSION
    assert len(store.list_manifest_generations()) == 1

    # Unknown writer feature: read_manifest() & reconcile_refs() STILL work (read-only),
    # while require_write_capabilities() and upgrade_store() fail with actionable error.
    m = store.read_manifest()
    m.required_writer_features = ["future-writer-feat"]
    store.write_manifest_generation(m, client_id="future_peer")
    store.write_manifest(m)
    assert store.read_manifest().required_writer_features == ["future-writer-feat"]
    assert store.reconcile_refs() == {}
    with pytest.raises(UnsupportedFeatureError, match="future-writer-feat"):
        store.require_write_capabilities()
    with pytest.raises(UnsupportedFeatureError, match="future-writer-feat"):
        store.upgrade_store()

    # Unknown reader feature: read_manifest() fails loudly
    m.required_reader_features = ["future-reader-feat"]
    store.write_manifest_generation(m, client_id="future_peer")
    store.write_manifest(m)
    with pytest.raises(UnsupportedFeatureError, match="future-reader-feat"):
        store.read_manifest()

    # Also test unknown reader feature on a single-manifest (no manifests/) store
    single = BundleStore.init_store(tmp_path / "single.store")
    sm = single.read_manifest()
    sm.required_reader_features = ["future-reader-only"]
    single.write_manifest(sm)
    with pytest.raises(UnsupportedFeatureError, match="future-reader-only"):
        single.read_manifest()

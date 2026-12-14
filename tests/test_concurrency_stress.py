"""
Hostile concurrency and stress tests for parallel pushes, repeated divergence,
and compaction races.
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from bundlestore import compaction as compaction_mod
from bundlestore.bundle import create_bundle as real_create_bundle
from bundlestore.remote_helper import RemoteHelper
from bundlestore.store import BundleStore, CorruptStoreError, JournalEntry, Manifest, StoreError


@pytest.fixture
def helper_env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, str]:
    bdir = tmp_path_factory.mktemp("bin")
    script = bdir / "git-remote-bundlestore"
    repo_src = str(Path(__file__).resolve().parent.parent / "src")
    script.write_text(
        f"""#!{sys.executable}
import sys
sys.path.insert(0, {repo_src!r})
from bundlestore.cli import main_remote_helper
sys.exit(main_remote_helper())
"""
    )
    script.chmod(0o755)
    env = dict(os.environ)
    env["PATH"] = f"{bdir}:{env.get('PATH', '')}"
    return env


def _git(cmd: list[str], cwd: Path, env: dict[str, str]) -> str:
    res = subprocess.run(
        ["git", *cmd],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        err = res.stderr.strip() or res.stdout.strip()
        raise RuntimeError(f"Git command failed: git {' '.join(cmd)}\n{err}")
    return res.stdout.strip()


def _init_repo(path: Path, name: str, env: dict[str, str]) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(["init", "-b", "main"], path, env)
    _git(["config", "user.name", name], path, env)
    _git(["config", "user.email", f"{name}@example.com"], path, env)
    return path


def test_parallel_multi_client_pushes_converge(tmp_path: Path, helper_env: dict[str, str]) -> None:
    store_path = tmp_path / "cloud.bundlestore"

    # Seed store with base commit from seed repo
    seed = _init_repo(tmp_path / "seed", "seed", helper_env)
    (seed / "base.txt").write_text("base\n")
    _git(["add", "."], seed, helper_env)
    _git(["commit", "-m", "Base commit"], seed, helper_env)
    _git(["remote", "add", "cloud", f"bundlestore::{store_path}"], seed, helper_env)
    _git(["push", "cloud", "main"], seed, helper_env)

    num_clients = 5
    clients: list[Path] = []
    for idx in range(num_clients):
        repo = _init_repo(tmp_path / f"client_{idx}", f"client_{idx}", helper_env)
        _git(["remote", "add", "cloud", f"bundlestore::{store_path}"], repo, helper_env)
        _git(["fetch", "cloud"], repo, helper_env)
        _git(["checkout", "-b", "main", "cloud/main"], repo, helper_env)
        (repo / f"file_{idx}.txt").write_text(f"content from {idx}\n")
        _git(["add", "."], repo, helper_env)
        _git(["commit", "-m", f"Commit from client {idx}"], repo, helper_env)
        clients.append(repo)

    barrier = threading.Barrier(num_clients)

    def _push_client(idx: int) -> None:
        c_env = {**helper_env, "BUNDLESTORE_CLIENT_ID": f"client_{idx}"}
        barrier.wait(timeout=10)
        _git(["push", "cloud", "main"], clients[idx], c_env)

    with ThreadPoolExecutor(max_workers=num_clients) as pool:
        futures = [pool.submit(_push_client, idx) for idx in range(num_clients)]
        for fut in futures:
            fut.result()

    store = BundleStore.load_store(store_path)
    # 1 base + 5 concurrent pushes = 6 bundles & 6 journal entries
    assert len(store.list_bundles("incoming")) == 1 + num_clients
    assert len(store.list_journal_entries()) == 1 + num_clients

    refs = store.reconcile_refs()
    assert "refs/heads/main" in refs
    diverged = [r for r in refs if r.startswith("refs/heads/main-diverged-")]
    assert len(diverged) == num_clients - 1

    # Client 0 fetches all and merges every diverged ref
    _git(["fetch", "cloud"], clients[0], helper_env)
    _git(["merge", "--no-edit", "cloud/main"], clients[0], helper_env)
    for ref in diverged:
        short = ref.replace("refs/heads/", "")
        _git(["merge", "--no-edit", f"cloud/{short}"], clients[0], helper_env)

    for idx in range(num_clients):
        assert (clients[0] / f"file_{idx}.txt").read_text() == f"content from {idx}\n"


def test_repeated_divergence_same_client(tmp_path: Path, helper_env: dict[str, str]) -> None:
    store_path = tmp_path / "cloud.bundlestore"

    client_a = _init_repo(tmp_path / "client_a", "client_a", helper_env)
    (client_a / "base.txt").write_text("base\n")
    _git(["add", "."], client_a, helper_env)
    _git(["commit", "-m", "Base"], client_a, helper_env)
    _git(["remote", "add", "cloud", f"bundlestore::{store_path}"], client_a, helper_env)
    _git(["push", "cloud", "main"], client_a, {**helper_env, "BUNDLESTORE_CLIENT_ID": "client_a"})

    client_b = _init_repo(tmp_path / "client_b", "client_b", helper_env)
    _git(["remote", "add", "cloud", f"bundlestore::{store_path}"], client_b, helper_env)
    _git(["fetch", "cloud"], client_b, helper_env)
    _git(["checkout", "-b", "main", "cloud/main"], client_b, helper_env)

    # Client A advances main
    (client_a / "a1.txt").write_text("a1\n")
    _git(["add", "."], client_a, helper_env)
    _git(["commit", "-m", "A1"], client_a, helper_env)
    _git(["push", "cloud", "main"], client_a, {**helper_env, "BUNDLESTORE_CLIENT_ID": "client_a"})

    # Client B pushes twice without fetching A1
    b_env = {**helper_env, "BUNDLESTORE_CLIENT_ID": "client_b"}
    (client_b / "b1.txt").write_text("b1\n")
    _git(["add", "."], client_b, helper_env)
    _git(["commit", "-m", "B1"], client_b, helper_env)
    _git(["push", "cloud", "main"], client_b, b_env)

    (client_b / "b2.txt").write_text("b2\n")
    _git(["add", "."], client_b, helper_env)
    _git(["commit", "-m", "B2"], client_b, helper_env)
    _git(["push", "cloud", "main"], client_b, b_env)

    store = BundleStore.load_store(store_path)
    refs = store.reconcile_refs()
    diverged = sorted(r for r in refs if r.startswith("refs/heads/main-diverged-client_b-"))
    assert len(diverged) == 2

    # Client A fetches and merges the latest diverged tip from Client B
    _git(["fetch", "cloud"], client_a, helper_env)
    b2_oid = _git(["rev-parse", "HEAD"], client_b, helper_env)
    b2_ref = next(r for r in diverged if r.endswith(b2_oid[:8]))
    _git(["merge", "--no-edit", f"cloud/{b2_ref.replace('refs/heads/', '')}"], client_a, helper_env)
    assert (client_a / "a1.txt").exists()
    assert (client_a / "b1.txt").exists()
    assert (client_a / "b2.txt").exists()


def test_major_compaction_preserves_mid_flight_push(
    tmp_path: Path, helper_env: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    store_path = tmp_path / "cloud.bundlestore"

    client_a = _init_repo(tmp_path / "client_a", "client_a", helper_env)
    (client_a / "a0.txt").write_text("a0\n")
    _git(["add", "."], client_a, helper_env)
    _git(["commit", "-m", "A0"], client_a, helper_env)
    _git(["remote", "add", "cloud", f"bundlestore::{store_path}"], client_a, helper_env)
    _git(["push", "cloud", "main"], client_a, {**helper_env, "BUNDLESTORE_CLIENT_ID": "client_a"})

    client_b = _init_repo(tmp_path / "client_b", "client_b", helper_env)
    _git(["remote", "add", "cloud", f"bundlestore::{store_path}"], client_b, helper_env)
    _git(["fetch", "cloud"], client_b, helper_env)
    _git(["checkout", "-b", "main", "cloud/main"], client_b, helper_env)
    (client_b / "b1.txt").write_text("b1\n")
    _git(["add", "."], client_b, helper_env)
    _git(["commit", "-m", "B1"], client_b, helper_env)
    b1_oid = _git(["rev-parse", "HEAD"], client_b, helper_env)

    injected = False

    def _create_bundle_with_race(
        repo_path: Path,
        output_path: Path,
        rev_range: list[str],
    ) -> Path:
        nonlocal injected
        res = real_create_bundle(repo_path, output_path, rev_range)
        if not injected:
            injected = True
            _git(
                ["push", "cloud", "main"],
                client_b,
                {**helper_env, "BUNDLESTORE_CLIENT_ID": "client_b"},
            )
        return res

    monkeypatch.setattr(compaction_mod, "create_bundle", _create_bundle_with_race)

    store = BundleStore.load_store(store_path)
    compaction_mod.major_compaction(store)

    # The mid-flight incoming bundle and journal entry must NOT be deleted or skipped
    assert len(store.list_bundles("incoming")) == 1
    refs = store.reconcile_refs()
    assert refs["refs/heads/main"] == b1_oid

    # Calling major_compaction again in the same second with the same tip
    # must not unlink the newly created snapshot.
    class _FixedDatetime:
        @classmethod
        def now(cls, _tz: object = None) -> object:
            class _TS:
                def timestamp(self) -> float:
                    return 1_700_000_000.0

                def isoformat(self) -> str:
                    return "2023-11-14T22:13:20+00:00"

            return _TS()

    monkeypatch.setattr(compaction_mod, "datetime", _FixedDatetime)
    snap1 = compaction_mod.major_compaction(store)
    snap2 = compaction_mod.major_compaction(store)
    assert snap1 == snap2
    assert snap2.exists()


def test_compaction_aborts_cleanly_when_bundle_missing_sync_lag(
    tmp_path: Path, helper_env: dict[str, str]
) -> None:
    store_path = tmp_path / "cloud.bundlestore"
    client_a = _init_repo(tmp_path / "client_a", "client_a", helper_env)
    (client_a / "a0.txt").write_text("a0\n")
    _git(["add", "."], client_a, helper_env)
    _git(["commit", "-m", "A0"], client_a, helper_env)
    _git(["remote", "add", "cloud", f"bundlestore::{store_path}"], client_a, helper_env)
    _git(["push", "cloud", "main"], client_a, helper_env)

    store = BundleStore.load_store(store_path)
    # Record a journal entry whose bundle has not synced yet
    store.record_journal_entry(
        JournalEntry(
            seq=2,
            entry_id="lagged01",
            client_id="client_b",
            timestamp="2026-12-04T00:00:02Z",
            bundle_file="incoming/missing-lagged.bundle",
            ref_name="refs/heads/main",
            old_oid=store.reconcile_refs()["refs/heads/main"],
            new_oid="dead" * 10,
        )
    )

    with pytest.raises(compaction_mod.CompactionError, match="cloud sync may be incomplete"):
        compaction_mod.minor_compaction(store)
    with pytest.raises(compaction_mod.CompactionError, match="cloud sync may be incomplete"):
        compaction_mod.major_compaction(store)
    # Original incoming bundle is untouched
    assert len(store.list_bundles("incoming")) == 1


def test_remote_helper_fetch_malformed_and_missing_object(
    tmp_path: Path, helper_env: dict[str, str]
) -> None:
    store_path = tmp_path / "cloud.bundlestore"
    BundleStore.init_store(store_path)
    repo = _init_repo(tmp_path / "repo", "repo", helper_env)

    in_s = io.StringIO(f"fetch {'abcd' * 10} refs/heads/main\nfetch\n\n")
    out_s = io.StringIO()
    err_s = io.StringIO()
    helper = RemoteHelper(
        remote_name="cloud",
        url=f"bundlestore::{store_path}",
        repo_path=repo / ".git",
        in_stream=in_s,
        out_stream=out_s,
        err_stream=err_s,
    )
    rc = helper.run()
    assert rc == 1
    assert "sync incomplete" in err_s.getvalue().lower()


def test_parallel_multi_peer_major_compaction_converges(
    tmp_path: Path, helper_env: dict[str, str]
) -> None:
    store_path = tmp_path / "cloud.bundlestore"
    client_a = _init_repo(tmp_path / "client_a", "client_a", helper_env)
    _git(["remote", "add", "cloud", f"bundlestore::{store_path}"], client_a, helper_env)

    for idx in range(3):
        (client_a / f"f{idx}.txt").write_text(f"v{idx}\n")
        _git(["add", "."], client_a, helper_env)
        _git(["commit", "-m", f"Commit {idx}"], client_a, helper_env)
        _git(["push", "cloud", "main"], client_a, helper_env)

    expected_tip = _git(["rev-parse", "HEAD"], client_a, helper_env)
    barrier = threading.Barrier(2)

    def _compact_peer(peer_id: str) -> str:
        store = BundleStore.load_store(store_path)
        barrier.wait(timeout=10)
        try:
            snap = compaction_mod.major_compaction(store, client_id=peer_id)
            return f"ok:{snap.name}"
        except compaction_mod.CompactionError as exc:
            return f"err:{exc}"

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_a = pool.submit(_compact_peer, "peer_a")
        f_b = pool.submit(_compact_peer, "peer_b")
        res_a = f_a.result()
        res_b = f_b.result()

    # At least one compaction succeeded; any loser failed cleanly with CompactionError
    assert res_a.startswith("ok:") or res_b.startswith("ok:")

    store = BundleStore.load_store(store_path)
    manifest = store.read_manifest()
    assert manifest.base_snapshot is not None
    assert (store.snapshots_dir / manifest.base_snapshot).exists()
    assert store.reconcile_refs()["refs/heads/main"] == expected_tip

    # Fresh clone from the compacted store gets full history
    fresh = tmp_path / "fresh"
    _git(["clone", f"bundlestore::{store_path}", str(fresh)], tmp_path, helper_env)
    assert _git(["rev-parse", "HEAD"], fresh, helper_env) == expected_tip


def test_worm_manifest_monotonic_and_lagged_snapshot_fallback(tmp_path: Path) -> None:
    store = BundleStore.init_store(tmp_path / "store")
    # Missing manifests_dir returns empty list
    store.manifests_dir.rmdir()
    assert store.list_manifest_generations() == []

    # Peer A compacts seq=2 with existing snapshot
    (store.snapshots_dir / "base-2.bundle").write_bytes(b"# v2 git bundle\n")
    m2 = Manifest(
        store_id="s1",
        created_at="2026-12-04T00:00:02+00:00",
        default_branch="refs/heads/main",
        schema_version=1,
        base_snapshot="base-2.bundle",
        refs={"refs/heads/main": "2222" * 10},
        last_journal_seq=2,
    )
    store.write_manifest_generation(m2, client_id="peer_a")

    # Peer B (stale) overwrites manifest.json with seq=1
    (store.snapshots_dir / "base-1.bundle").write_bytes(b"# v2 git bundle\n")
    m1 = Manifest(
        store_id="s1",
        created_at="2026-12-04T00:00:01+00:00",
        default_branch="refs/heads/main",
        schema_version=1,
        base_snapshot="base-1.bundle",
        refs={"refs/heads/main": "1111" * 10},
        last_journal_seq=1,
    )
    store.write_manifest(m1)

    # read_manifest() must NOT regress to seq=1
    assert store.read_manifest().last_journal_seq == 2

    # Peer C writes seq=3 manifest before base-3.bundle finishes syncing
    m3 = Manifest(
        store_id="s1",
        created_at="2026-12-04T00:00:03+00:00",
        default_branch="refs/heads/main",
        schema_version=1,
        base_snapshot="base-3.bundle",
        refs={"refs/heads/main": "3333" * 10},
        last_journal_seq=3,
    )
    store.write_manifest_generation(m3, client_id="peer_c")
    assert store.read_manifest().last_journal_seq == 2

    # Once base-3.bundle arrives, read_manifest() advances to seq=3
    (store.snapshots_dir / "base-3.bundle").write_bytes(b"# v2 git bundle\n")
    assert store.read_manifest().last_journal_seq == 3


def test_worm_manifest_error_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = BundleStore.init_store(tmp_path / "store")

    # OSError on write_manifest_generation
    def _fail_replace(_src: object, _dst: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", _fail_replace)
    with pytest.raises(StoreError, match="Failed to write manifest generation"):
        store.write_manifest_generation(store.read_manifest())
    monkeypatch.undo()

    # Corrupt JSON in manifests/ raises CorruptStoreError
    bad_file = store.manifests_dir / "000001-bad.json"
    bad_file.write_text("{not json", encoding="utf-8")
    with pytest.raises(CorruptStoreError):
        store.list_manifest_generations()
    bad_file.unlink()

    # OSError reading manifest generation raises StoreError
    unreadable = store.manifests_dir / "000001-unreadable.json"
    unreadable.write_text("{}", encoding="utf-8")

    def _fail_read_text(_self: Path, encoding: str = "utf-8") -> str:
        raise OSError("permission denied")

    monkeypatch.setattr(Path, "read_text", _fail_read_text)
    with pytest.raises(StoreError, match="Failed to read manifest generation"):
        store.list_manifest_generations()
    monkeypatch.undo()
    unreadable.unlink()

    # Corrupt bundle in incoming/ during compaction raises CompactionError
    store.record_journal_entry(
        JournalEntry(
            seq=1,
            entry_id="e1",
            client_id="client_a",
            timestamp="2026-12-04T00:00:01Z",
            bundle_file="incoming/corrupt.bundle",
            ref_name="refs/heads/main",
            old_oid=None,
            new_oid="aaaa" * 10,
        )
    )
    store.write_incoming_bundle("corrupt.bundle", b"not a valid bundle")
    with pytest.raises(
        compaction_mod.CompactionError, match="Failed to unbundle during compaction"
    ):
        compaction_mod.major_compaction(store)


def test_delayed_peer_low_seq_push_preserved_after_major_compaction(
    tmp_path: Path, helper_env: dict[str, str]
) -> None:
    store_path = tmp_path / "cloud.bundlestore"

    # Peer A pushes commit 1 (seq=1)
    peer_a = _init_repo(tmp_path / "peer_a", "peer_a", helper_env)
    (peer_a / "base.txt").write_text("v1\n")
    _git(["add", "."], peer_a, helper_env)
    _git(["commit", "-m", "Commit 1"], peer_a, helper_env)
    _git(["remote", "add", "cloud", f"bundlestore::{store_path}"], peer_a, helper_env)
    env_a = {**helper_env, "BUNDLESTORE_CLIENT_ID": "peer_a"}
    _git(["push", "cloud", "main"], peer_a, env_a)

    # Peer B clones commit 1 before going offline
    peer_b = tmp_path / "peer_b"
    env_b = {**helper_env, "BUNDLESTORE_CLIENT_ID": "peer_b"}
    _git(["clone", f"bundlestore::{store_path}", str(peer_b)], tmp_path, env_b)
    _git(["config", "user.name", "peer_b"], peer_b, env_b)
    _git(["config", "user.email", "peer_b@example.com"], peer_b, env_b)

    # Snapshot an offline copy of the store for Peer B to push against while disconnected
    offline_store = tmp_path / "offline.bundlestore"
    subprocess.run(["cp", "-R", str(store_path), str(offline_store)], check=True)
    _git(["remote", "set-url", "origin", f"bundlestore::{offline_store}"], peer_b, env_b)

    # Peer B commits and pushes offline (claims colliding seq=2)
    (peer_b / "offline.txt").write_text("from peer b\n")
    _git(["add", "."], peer_b, env_b)
    _git(["commit", "-m", "Peer B offline commit"], peer_b, env_b)
    peer_b_tip = _git(["rev-parse", "HEAD"], peer_b, env_b)
    _git(["push", "origin", "main"], peer_b, env_b)

    # Meanwhile Peer A pushes commit 2 (seq=2) and runs major_compaction()
    (peer_a / "a2.txt").write_text("from peer a\n")
    _git(["add", "."], peer_a, env_a)
    _git(["commit", "-m", "Peer A commit 2"], peer_a, env_a)
    peer_a_tip = _git(["rev-parse", "HEAD"], peer_a, env_a)
    _git(["push", "cloud", "main"], peer_a, env_a)

    store = BundleStore.load_store(store_path)
    compaction_mod.major_compaction(store, client_id="peer_a")
    manifest = store.read_manifest()
    assert manifest.last_journal_seq == 2
    assert len(manifest.compacted_entry_ids) == 2

    # Now Peer B's delayed incoming bundle and seq=2 journal entry finish syncing into cloud store
    offline = BundleStore.load_store(offline_store)
    for b in offline.list_bundles("incoming"):
        if not (store.incoming_dir / b.name).exists():
            (store.incoming_dir / b.name).write_bytes(b.read_bytes())
    for jf in offline.journal_dir.glob("*.json"):
        if not (store.journal_dir / jf.name).exists():
            (store.journal_dir / jf.name).write_bytes(jf.read_bytes())

    # Delayed peer push MUST NOT be dropped despite seq=2 <= last_journal_seq=2
    reconciled = store.reconcile_refs()
    assert reconciled["refs/heads/main"] == peer_a_tip
    diverged_ref = f"refs/heads/main-diverged-peer_b-{peer_b_tip[:8]}"
    assert reconciled.get(diverged_ref) == peer_b_tip

    # Fresh clone fetches both main and the delayed diverged ref with full objects
    fresh = tmp_path / "fresh"
    _git(["clone", f"bundlestore::{store_path}", str(fresh)], tmp_path, helper_env)
    assert _git(["rev-parse", "HEAD"], fresh, helper_env) == peer_a_tip
    remote_diverged = f"refs/remotes/origin/main-diverged-peer_b-{peer_b_tip[:8]}"
    assert _git(["rev-parse", remote_diverged], fresh, helper_env) == peer_b_tip


def test_concurrent_minor_compaction_peer_unique_deltas(
    tmp_path: Path, helper_env: dict[str, str]
) -> None:
    store_path = tmp_path / "cloud.bundlestore"
    repo = _init_repo(tmp_path / "repo", "dev", helper_env)
    _git(["remote", "add", "cloud", f"bundlestore::{store_path}"], repo, helper_env)

    (repo / "f1.txt").write_text("1\n")
    _git(["add", "."], repo, helper_env)
    _git(["commit", "-m", "c1"], repo, helper_env)
    _git(["push", "cloud", "main"], repo, helper_env)

    store = BundleStore.load_store(store_path)
    delta_a = compaction_mod.minor_compaction(store, client_id="peer_a")
    assert delta_a is not None

    (repo / "f2.txt").write_text("2\n")
    _git(["add", "."], repo, helper_env)
    _git(["commit", "-m", "c2"], repo, helper_env)
    tip = _git(["rev-parse", "HEAD"], repo, helper_env)
    _git(["push", "cloud", "main"], repo, helper_env)

    delta_b = compaction_mod.minor_compaction(store, client_id="peer_b")
    assert delta_b is not None

    # Both deltas have peer-unique WORM filenames and coexist without collision
    assert delta_a.name != delta_b.name
    assert "-peer_a-" in delta_a.name
    assert "-peer_b-" in delta_b.name
    assert len(store.list_bundles("deltas")) == 2

    # Fresh clone recovers full history across both peer-unique deltas
    fresh = tmp_path / "fresh"
    _git(["clone", f"bundlestore::{store_path}", str(fresh)], tmp_path, helper_env)
    assert _git(["rev-parse", "HEAD"], fresh, helper_env) == tip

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
from bundlestore.store import BundleStore, JournalEntry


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
        def now(cls) -> object:
            class _TS:
                def timestamp(self) -> float:
                    return 1_700_000_000.0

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

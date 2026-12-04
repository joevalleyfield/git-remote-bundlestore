"""
BDD Acceptance Step Definitions for Multi-Client Synchronization.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from pytest_bdd import given, scenarios, then, when

from bundlestore.store import BundleStore

scenarios("features/multi_client_sync.feature")


@pytest.fixture
def bin_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    bdir = tmp_path_factory.mktemp("bin")
    script = bdir / "git-remote-bundlestore"
    python_exe = sys.executable
    repo_src = str(Path(__file__).resolve().parent.parent / "src")
    script.write_text(
        f"""#!{python_exe}
import sys
sys.path.insert(0, {repo_src!r})
from bundlestore.cli import main_remote_helper
sys.exit(main_remote_helper())
"""
    )
    script.chmod(0o755)
    return bdir


@pytest.fixture
def bdd_ctx(bin_dir: Path) -> dict[str, Any]:
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
    return {
        "env": env,
    }


def _run_git(cmd: list[str], cwd: Path, env: dict[str, str]) -> str:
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


def _init_client_repo(path: Path, user_name: str, env: dict[str, str]) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _run_git(["init", "-b", "main"], path, env)
    _run_git(["config", "user.name", user_name], path, env)
    _run_git(
        ["config", "user.email", f"{user_name.lower().replace(' ', '')}@example.com"], path, env
    )
    return path


# --- Scenario 1: Initial push and remote fetch across two clients ---


@given('a shared cloud store at "cloud.bundlestore"')
def step_given_cloud_store(tmp_path: Path, bdd_ctx: dict[str, Any]) -> None:
    store_path = tmp_path / "cloud.bundlestore"
    bdd_ctx["store_path"] = store_path


@given('Client A initializes a local repository with an initial commit on "main"')
def step_client_a_init(tmp_path: Path, bdd_ctx: dict[str, Any]) -> None:
    client_a = _init_client_repo(tmp_path / "client_a", "Client A", bdd_ctx["env"])
    (client_a / "README.md").write_text("# Project by Client A\n")
    _run_git(["add", "."], client_a, bdd_ctx["env"])
    _run_git(["commit", "-m", "Initial commit from A"], client_a, bdd_ctx["env"])
    bdd_ctx["client_a"] = client_a
    bdd_ctx["commit_a1"] = _run_git(["rev-parse", "HEAD"], client_a, bdd_ctx["env"])


@when('Client A pushes branch "main" to the cloud store')
def step_client_a_push_main(bdd_ctx: dict[str, Any]) -> None:
    client_a = bdd_ctx["client_a"]
    store_path = bdd_ctx["store_path"]
    _run_git(["remote", "add", "cloud", f"bundlestore::{store_path}"], client_a, bdd_ctx["env"])
    _run_git(["push", "cloud", "main"], client_a, bdd_ctx["env"])


@when("Client B initializes an empty repository with the cloud store as remote")
def step_client_b_init(tmp_path: Path, bdd_ctx: dict[str, Any]) -> None:
    client_b = _init_client_repo(tmp_path / "client_b", "Client B", bdd_ctx["env"])
    store_path = bdd_ctx["store_path"]
    _run_git(["remote", "add", "cloud", f"bundlestore::{store_path}"], client_b, bdd_ctx["env"])
    bdd_ctx["client_b"] = client_b


@when("Client B fetches from the cloud store")
def step_client_b_fetch(bdd_ctx: dict[str, Any]) -> None:
    client_b = bdd_ctx["client_b"]
    _run_git(["fetch", "cloud"], client_b, bdd_ctx["env"])


@then('Client B has the exact commit from Client A on "main"')
def step_client_b_verify_commit(bdd_ctx: dict[str, Any]) -> None:
    client_b = bdd_ctx["client_b"]
    remote_tip = _run_git(["rev-parse", "cloud/main"], client_b, bdd_ctx["env"])
    assert remote_tip == bdd_ctx["commit_a1"]


# --- Scenario 2: Sequential back-and-forth collaboration across clients ---


@given('Client A and Client B synchronized on branch "main" via "cloud.bundlestore"')
def step_clients_synced_main(tmp_path: Path, bdd_ctx: dict[str, Any]) -> None:
    store_path = tmp_path / "cloud.bundlestore"
    bdd_ctx["store_path"] = store_path

    # Client A
    client_a = _init_client_repo(tmp_path / "client_a", "Client A", bdd_ctx["env"])
    (client_a / "README.md").write_text("# Project\n")
    _run_git(["add", "."], client_a, bdd_ctx["env"])
    _run_git(["commit", "-m", "Root commit"], client_a, bdd_ctx["env"])
    _run_git(["remote", "add", "cloud", f"bundlestore::{store_path}"], client_a, bdd_ctx["env"])
    _run_git(["push", "cloud", "main"], client_a, bdd_ctx["env"])
    bdd_ctx["client_a"] = client_a

    # Client B
    client_b = _init_client_repo(tmp_path / "client_b", "Client B", bdd_ctx["env"])
    _run_git(["remote", "add", "cloud", f"bundlestore::{store_path}"], client_b, bdd_ctx["env"])
    _run_git(["fetch", "cloud"], client_b, bdd_ctx["env"])
    _run_git(["checkout", "-b", "main", "cloud/main"], client_b, bdd_ctx["env"])
    bdd_ctx["client_b"] = client_b


@when('Client A commits and pushes "Commit A2" to "main"')
def step_client_a_commits_pushes_a2(bdd_ctx: dict[str, Any]) -> None:
    client_a = bdd_ctx["client_a"]
    (client_a / "a2.txt").write_text("A2 content\n")
    _run_git(["add", "."], client_a, bdd_ctx["env"])
    _run_git(["commit", "-m", "Commit A2"], client_a, bdd_ctx["env"])
    _run_git(["push", "cloud", "main"], client_a, bdd_ctx["env"])


@when('Client B fetches and fast-forwards "main"')
def step_client_b_pull_ff(bdd_ctx: dict[str, Any]) -> None:
    client_b = bdd_ctx["client_b"]
    _run_git(["fetch", "cloud"], client_b, bdd_ctx["env"])
    _run_git(["merge", "--ff-only", "cloud/main"], client_b, bdd_ctx["env"])


@when('Client B commits and pushes "Commit B2" to "main"')
def step_client_b_commits_pushes_b2(bdd_ctx: dict[str, Any]) -> None:
    client_b = bdd_ctx["client_b"]
    (client_b / "b2.txt").write_text("B2 content\n")
    _run_git(["add", "."], client_b, bdd_ctx["env"])
    _run_git(["commit", "-m", "Commit B2"], client_b, bdd_ctx["env"])
    _run_git(["push", "cloud", "main"], client_b, bdd_ctx["env"])


@when('Client A fetches and fast-forwards "main"')
def step_client_a_pull_ff(bdd_ctx: dict[str, Any]) -> None:
    client_a = bdd_ctx["client_a"]
    _run_git(["fetch", "cloud"], client_a, bdd_ctx["env"])
    _run_git(["merge", "--ff-only", "cloud/main"], client_a, bdd_ctx["env"])


@then('Client A and Client B have identical history on "main"')
def step_verify_identical_history(bdd_ctx: dict[str, Any]) -> None:
    client_a = bdd_ctx["client_a"]
    client_b = bdd_ctx["client_b"]
    tip_a = _run_git(["rev-parse", "HEAD"], client_a, bdd_ctx["env"])
    tip_b = _run_git(["rev-parse", "HEAD"], client_b, bdd_ctx["env"])
    assert tip_a == tip_b


# --- Scenario 3: Concurrent divergent pushes from identical base ---


@given('Client A and Client B synchronized at a base commit on branch "main"')
def step_sync_base_commit(tmp_path: Path, bdd_ctx: dict[str, Any]) -> None:
    store_path = tmp_path / "cloud.bundlestore"
    bdd_ctx["store_path"] = store_path

    # Client A initial push
    client_a = _init_client_repo(tmp_path / "client_a", "Client A", bdd_ctx["env"])
    (client_a / "base.txt").write_text("Base commit\n")
    _run_git(["add", "."], client_a, bdd_ctx["env"])
    _run_git(["commit", "-m", "Base commit C0"], client_a, bdd_ctx["env"])
    _run_git(["remote", "add", "cloud", f"bundlestore::{store_path}"], client_a, bdd_ctx["env"])
    _run_git(["push", "cloud", "main"], client_a, bdd_ctx["env"])
    bdd_ctx["client_a"] = client_a

    # Client B clones base
    client_b = _init_client_repo(tmp_path / "client_b", "Client B", bdd_ctx["env"])
    _run_git(["remote", "add", "cloud", f"bundlestore::{store_path}"], client_b, bdd_ctx["env"])
    _run_git(["fetch", "cloud"], client_b, bdd_ctx["env"])
    _run_git(["checkout", "-b", "main", "cloud/main"], client_b, bdd_ctx["env"])
    bdd_ctx["client_b"] = client_b


@when('Client A commits "A-divergent" and pushes to "main"')
def step_client_a_divergent_push(bdd_ctx: dict[str, Any]) -> None:
    client_a = bdd_ctx["client_a"]
    (client_a / "a_file.txt").write_text("A file content\n")
    _run_git(["add", "."], client_a, bdd_ctx["env"])
    _run_git(["commit", "-m", "Commit C1_A"], client_a, bdd_ctx["env"])
    _run_git(["push", "cloud", "main"], client_a, bdd_ctx["env"])


@when('Client B commits "B-divergent" without fetching and pushes to "main"')
def step_client_b_divergent_push(bdd_ctx: dict[str, Any]) -> None:
    client_b = bdd_ctx["client_b"]
    (client_b / "b_file.txt").write_text("B file content\n")
    _run_git(["add", "."], client_b, bdd_ctx["env"])
    _run_git(["commit", "-m", "Commit C1_B"], client_b, bdd_ctx["env"])
    # Client B pushes with explicit client id in environment
    b_env = {**bdd_ctx["env"], "BUNDLESTORE_CLIENT_ID": "client_b"}
    _run_git(["push", "cloud", "main"], client_b, b_env)


@then('both bundles exist in "cloud.bundlestore" incoming folder')
def step_verify_both_bundles_in_incoming(bdd_ctx: dict[str, Any]) -> None:
    store = BundleStore.load_store(bdd_ctx["store_path"])
    incoming = store.list_bundles("incoming")
    assert len(incoming) >= 2


@then('the cloud store references include "main" and a diverged ref for Client B')
def step_verify_diverged_refs(bdd_ctx: dict[str, Any]) -> None:
    store = BundleStore.load_store(bdd_ctx["store_path"])
    refs = store.reconcile_refs()
    assert "refs/heads/main" in refs

    diverged = [ref for ref in refs if "refs/heads/main-diverged-client_b" in ref]
    assert len(diverged) == 1
    bdd_ctx["diverged_ref"] = diverged[0]


@when("Client A fetches all branches from the cloud store")
def step_client_a_fetch_all(bdd_ctx: dict[str, Any]) -> None:
    client_a = bdd_ctx["client_a"]
    _run_git(["fetch", "cloud"], client_a, bdd_ctx["env"])


@then('Client A can merge the diverged branch cleanly into "main"')
def step_client_a_merge_diverged(bdd_ctx: dict[str, Any]) -> None:
    client_a = bdd_ctx["client_a"]
    diverged_ref = bdd_ctx["diverged_ref"]
    short_diverged = diverged_ref.replace("refs/heads/", "")
    # Merge remote-tracking branch into main
    _run_git(["merge", "--no-edit", f"cloud/{short_diverged}"], client_a, bdd_ctx["env"])
    assert (client_a / "a_file.txt").exists()
    assert (client_a / "b_file.txt").exists()


# --- Scenario 4: Multi-branch collaboration ---


@when('Client A creates and pushes a new branch "feature-alpha"')
def step_client_a_push_feature_branch(bdd_ctx: dict[str, Any]) -> None:
    client_a = bdd_ctx["client_a"]
    _run_git(["checkout", "-b", "feature-alpha"], client_a, bdd_ctx["env"])
    (client_a / "feature.txt").write_text("Feature Alpha\n")
    _run_git(["add", "."], client_a, bdd_ctx["env"])
    _run_git(["commit", "-m", "Add feature alpha"], client_a, bdd_ctx["env"])
    _run_git(["push", "cloud", "feature-alpha"], client_a, bdd_ctx["env"])
    bdd_ctx["feature_tip"] = _run_git(["rev-parse", "HEAD"], client_a, bdd_ctx["env"])


@then('Client B can check out "feature-alpha" with all commits from Client A')
def step_client_b_checkout_feature(bdd_ctx: dict[str, Any]) -> None:
    client_b = bdd_ctx["client_b"]
    _run_git(["checkout", "-b", "feature-alpha", "cloud/feature-alpha"], client_b, bdd_ctx["env"])
    b_tip = _run_git(["rev-parse", "HEAD"], client_b, bdd_ctx["env"])
    assert b_tip == bdd_ctx["feature_tip"]
    assert (client_b / "feature.txt").read_text() == "Feature Alpha\n"


# --- Scenario 5: Colliding disconnected root histories ---


@given('Client B initializes an independent repository with its own initial commit on "main"')
def step_client_b_independent_init(tmp_path: Path, bdd_ctx: dict[str, Any]) -> None:
    client_b = _init_client_repo(tmp_path / "client_b", "Client B", bdd_ctx["env"])
    (client_b / "b_root.txt").write_text("# Independent root by Client B\n")
    _run_git(["add", "."], client_b, bdd_ctx["env"])
    _run_git(["commit", "-m", "Independent root from B"], client_b, bdd_ctx["env"])
    store_path = bdd_ctx["store_path"]
    _run_git(["remote", "add", "cloud", f"bundlestore::{store_path}"], client_b, bdd_ctx["env"])
    bdd_ctx["client_b"] = client_b


@when('Client B pushes its independent "main" without fetching')
def step_client_b_push_independent(bdd_ctx: dict[str, Any]) -> None:
    client_b = bdd_ctx["client_b"]
    b_env = {**bdd_ctx["env"], "BUNDLESTORE_CLIENT_ID": "client_b"}
    _run_git(["push", "cloud", "main"], client_b, b_env)


@then('Client A can merge the unrelated diverged root cleanly into "main"')
def step_client_a_merge_unrelated_diverged(bdd_ctx: dict[str, Any]) -> None:
    client_a = bdd_ctx["client_a"]
    diverged_ref = bdd_ctx["diverged_ref"]
    short_diverged = diverged_ref.replace("refs/heads/", "")
    _run_git(
        ["merge", "--allow-unrelated-histories", "--no-edit", f"cloud/{short_diverged}"],
        client_a,
        bdd_ctx["env"],
    )
    assert (client_a / "README.md").exists()
    assert (client_a / "b_root.txt").exists()

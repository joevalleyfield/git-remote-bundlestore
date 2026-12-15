from __future__ import annotations

import io
import os
import subprocess
from pathlib import Path
from unittest.mock import patch

from bundlestore.remote_helper import RemoteHelper, parse_remote_url
from bundlestore.store import BundleStore


def _init_repo(path: Path) -> Path:
    subprocess.run(["git", "init", "-b", "main", str(path)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(path), "config", "user.name", "Tester"], check=True)
    subprocess.run(
        ["git", "-C", str(path), "config", "user.email", "tester@example.com"], check=True
    )
    (path / "file1.txt").write_text("hello")
    subprocess.run(["git", "-C", str(path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(path), "commit", "-m", "Initial commit"], check=True)
    return path


def test_parse_remote_url(tmp_path: Path) -> None:
    p = tmp_path / "myrepo.store"
    assert parse_remote_url(f"bundlestore::{p}") == p.resolve()
    assert parse_remote_url(f"bundlestore://{p}") == p.resolve()
    assert parse_remote_url(f"file://{p}") == p.resolve()
    assert parse_remote_url(str(p)) == p.resolve()


def test_remote_helper_init_options(tmp_path: Path) -> None:
    # Explicit client_id and repo_path
    h1 = RemoteHelper("origin", str(tmp_path), repo_path=tmp_path / ".git", client_id="my-client")
    assert h1.client_id == "my-client"
    assert h1.repo_path == (tmp_path / ".git").resolve()

    # Client ID from env
    with patch.dict(os.environ, {"BUNDLESTORE_CLIENT_ID": "env-client"}):
        h2 = RemoteHelper("origin", str(tmp_path))
        assert h2.client_id == "env-client"

    # Client ID fallback when socket raises
    with patch.dict(os.environ, {}, clear=True):
        with patch("socket.gethostname", side_effect=Exception("Failed")):
            h3 = RemoteHelper("origin", str(tmp_path))
            assert h3.client_id == "client"


def test_capabilities_handshake(tmp_path: Path) -> None:
    in_s = io.StringIO("capabilities\n\n")
    out_s = io.StringIO()
    helper = RemoteHelper("origin", str(tmp_path), in_stream=in_s, out_stream=out_s)
    ret = helper.run()
    assert ret == 0
    output = out_s.getvalue()
    assert "*push\n" in output
    assert "*fetch\n" in output


def test_list_uninitialized_and_initialized(tmp_path: Path) -> None:
    store_dir = tmp_path / "store"

    # 1. Uninitialized store
    in_s = io.StringIO("list\n")
    out_s = io.StringIO()
    helper = RemoteHelper("origin", str(store_dir), in_stream=in_s, out_stream=out_s)
    helper.run()
    assert "@refs/heads/main HEAD\n\n" in out_s.getvalue()

    # 2. Initialized empty store
    BundleStore.init_store(store_dir, default_branch="refs/heads/trunk")
    in_s2 = io.StringIO("list\n")
    out_s2 = io.StringIO()
    helper2 = RemoteHelper("origin", str(store_dir), in_stream=in_s2, out_stream=out_s2)
    helper2.run()
    assert "@refs/heads/trunk HEAD\n\n" in out_s2.getvalue()


def test_push_and_fetch_workflow(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    store_dir = tmp_path / "store"

    # 1. Push to uninitialized store (auto-initializes and creates root bundle)
    in_s = io.StringIO("push refs/heads/main:refs/heads/main\n\n")
    out_s = io.StringIO()
    helper = RemoteHelper(
        "origin",
        str(store_dir),
        repo_path=repo / ".git",
        in_stream=in_s,
        out_stream=out_s,
    )
    helper.run()
    assert "ok refs/heads/main\n" in out_s.getvalue()

    # Store now has refs
    store = BundleStore.load_store(store_dir)
    refs = store.reconcile_refs()
    assert "refs/heads/main" in refs

    # 2. List on initialized store with active refs
    in_s_list = io.StringIO("list\n")
    out_s_list = io.StringIO()
    helper_list = RemoteHelper(
        "origin",
        str(store_dir),
        repo_path=repo / ".git",
        in_stream=in_s_list,
        out_stream=out_s_list,
    )
    helper_list.run()
    assert f"{refs['refs/heads/main']} refs/heads/main\n" in out_s_list.getvalue()
    assert "@refs/heads/main HEAD\n" in out_s_list.getvalue()

    # 3. Push up-to-date (no changes)
    in_s_noop = io.StringIO("push refs/heads/main:refs/heads/main\n\n")
    out_s_noop = io.StringIO()
    helper_noop = RemoteHelper(
        "origin",
        str(store_dir),
        repo_path=repo / ".git",
        in_stream=in_s_noop,
        out_stream=out_s_noop,
    )
    helper_noop.run()
    assert "ok refs/heads/main\n" in out_s_noop.getvalue()

    # 4. Incremental push (thin bundle)
    (repo / "file2.txt").write_text("second commit")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "Commit 2"], check=True)

    in_s_inc = io.StringIO("push refs/heads/main:refs/heads/main\n\n")
    out_s_inc = io.StringIO()
    helper_inc = RemoteHelper(
        "origin",
        str(store_dir),
        repo_path=repo / ".git",
        in_stream=in_s_inc,
        out_stream=out_s_inc,
    )
    helper_inc.run()
    assert "ok refs/heads/main\n" in out_s_inc.getvalue()

    # 5. Fetch into fresh destination repository
    dest_repo = tmp_path / "dest_repo"
    dest_repo.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(dest_repo)], check=True, capture_output=True)

    in_s_fetch = io.StringIO(f"fetch {refs['refs/heads/main']} refs/heads/main\n\n")
    out_s_fetch = io.StringIO()
    helper_fetch = RemoteHelper(
        "origin",
        str(store_dir),
        repo_path=dest_repo / ".git",
        in_stream=in_s_fetch,
        out_stream=out_s_fetch,
    )
    helper_fetch.run()
    assert out_s_fetch.getvalue() == "\n"

    # 6. Delete reference: push :refs/heads/main
    in_s_del = io.StringIO("push :refs/heads/main\n\n")
    out_s_del = io.StringIO()
    helper_del = RemoteHelper(
        "origin",
        str(store_dir),
        repo_path=repo / ".git",
        in_stream=in_s_del,
        out_stream=out_s_del,
    )
    helper_del.run()
    assert "ok refs/heads/main\n" in out_s_del.getvalue()
    assert "refs/heads/main" not in store.reconcile_refs()


def test_push_errors_and_edge_cases(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    store_dir = tmp_path / "store"

    # Malformed push line
    in_s = io.StringIO("push invalid_format\n\n")
    out_s = io.StringIO()
    helper = RemoteHelper(
        "origin", str(store_dir), repo_path=repo / ".git", in_stream=in_s, out_stream=out_s
    )
    helper.run()
    assert "error unknown push command" in out_s.getvalue()

    # Non-existent source ref
    in_s2 = io.StringIO("push nonexistent:refs/heads/main\n\n")
    out_s2 = io.StringIO()
    helper2 = RemoteHelper(
        "origin", str(store_dir), repo_path=repo / ".git", in_stream=in_s2, out_stream=out_s2
    )
    helper2.run()
    assert "error refs/heads/main" in out_s2.getvalue()

    # Bundle creation error simulation
    with patch("bundlestore.remote_helper.create_bundle", side_effect=Exception("Disk full")):
        in_s3 = io.StringIO("push refs/heads/main:refs/heads/main\n\n")
        out_s3 = io.StringIO()
        helper3 = RemoteHelper(
            "origin", str(store_dir), repo_path=repo / ".git", in_stream=in_s3, out_stream=out_s3
        )
        helper3.run()
        assert "error refs/heads/main Disk full" in out_s3.getvalue()


def test_fetch_uninitialized_store_and_unbundle_failure(tmp_path: Path) -> None:
    # Fetch from non-existent store
    in_s = io.StringIO("fetch 1111 refs/heads/main\n\n")
    out_s = io.StringIO()
    helper = RemoteHelper("origin", str(tmp_path / "no_store"), in_stream=in_s, out_stream=out_s)
    helper.run()
    assert out_s.getvalue() == "\n"

    # Fetch with corrupt bundle in store
    store = BundleStore.init_store(tmp_path / "store")
    bad_bundle = store.incoming_dir / "bad.bundle"
    bad_bundle.write_bytes(b"corrupt data")

    in_s2 = io.StringIO("fetch 1111 refs/heads/main\n\n")
    out_s2 = io.StringIO()
    err_s2 = io.StringIO()
    helper2 = RemoteHelper(
        "origin",
        str(tmp_path / "store"),
        in_stream=in_s2,
        out_stream=out_s2,
        err_stream=err_s2,
    )
    assert helper2.run() == 1
    assert out_s2.getvalue() == ""
    assert "sync incomplete" in err_s2.getvalue().lower()


def test_unknown_command(tmp_path: Path) -> None:
    in_s = io.StringIO("unknown_command\n\n")
    out_s = io.StringIO()
    helper = RemoteHelper("origin", str(tmp_path), in_stream=in_s, out_stream=out_s)
    helper.run()
    assert out_s.getvalue() == "\n"


def test_list_when_default_branch_not_in_refs(tmp_path: Path) -> None:
    store = BundleStore.init_store(tmp_path / "store", default_branch="refs/heads/main")
    manifest = store.read_manifest()
    manifest.refs = {"refs/heads/feature": "1111" * 10}
    store.write_manifest(manifest)

    in_s = io.StringIO("list\n")
    out_s = io.StringIO()
    helper = RemoteHelper("origin", str(tmp_path / "store"), in_stream=in_s, out_stream=out_s)
    helper.run()
    output = out_s.getvalue()
    assert "refs/heads/feature" in output
    assert "@refs/heads/main HEAD" not in output


def test_push_and_fetch_batch_multiple_lines_and_eof(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    store_dir = tmp_path / "store"

    # Push batch with multiple lines and EOF termination (no trailing newline)
    in_push = io.StringIO(
        "push refs/heads/main:refs/heads/main\npush refs/heads/main:refs/heads/branch2"
    )
    out_push = io.StringIO()
    helper_push = RemoteHelper(
        "origin", str(store_dir), repo_path=repo / ".git", in_stream=in_push, out_stream=out_push
    )
    helper_push.run()
    assert "ok refs/heads/main\n" in out_push.getvalue()
    assert "ok refs/heads/branch2\n" in out_push.getvalue()

    # Fetch batch with multiple lines and EOF termination (no trailing newline)
    head_oid = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    in_fetch = io.StringIO(f"fetch {head_oid} refs/heads/main\nfetch {head_oid} refs/heads/branch2")
    out_fetch = io.StringIO()
    helper_fetch = RemoteHelper(
        "origin", str(store_dir), repo_path=repo / ".git", in_stream=in_fetch, out_stream=out_fetch
    )
    assert helper_fetch.run() == 0
    assert out_fetch.getvalue() == "\n"


def test_push_when_local_lacks_remote_tip_with_and_without_tracking_ref(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    commit_oid = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    # Add second commit on main
    (repo / "file2.txt").write_text("hello 2")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "Commit 2"], check=True)

    store_dir = tmp_path / "store"
    store = BundleStore.init_store(store_dir)
    manifest = store.read_manifest()
    # Remote tip is a commit that local repo does NOT have
    manifest.refs = {"refs/heads/main": "9999" * 10}
    store.write_manifest(manifest)

    # 1. With local tracking branch pointing to commit_oid
    subprocess.run(
        ["git", "-C", str(repo), "update-ref", "refs/remotes/origin/main", commit_oid],
        check=True,
    )

    in_s = io.StringIO("push refs/heads/main:refs/heads/main\n\n")
    out_s = io.StringIO()
    helper = RemoteHelper(
        "origin", str(store_dir), repo_path=repo / ".git", in_stream=in_s, out_stream=out_s
    )
    helper.run()
    assert "ok refs/heads/main\n" in out_s.getvalue()

    # 2. Without local tracking branch
    subprocess.run(
        ["git", "-C", str(repo), "update-ref", "-d", "refs/remotes/origin/main"],
        check=True,
    )
    in_s2 = io.StringIO("push refs/heads/main:refs/heads/main\n\n")
    out_s2 = io.StringIO()
    helper2 = RemoteHelper(
        "origin", str(store_dir), repo_path=repo / ".git", in_stream=in_s2, out_stream=out_s2
    )
    helper2.run()
    assert "ok refs/heads/main\n" in out_s2.getvalue()


def test_push_raw_commit_oid_root_and_incremental(tmp_path: Path) -> None:
    """Raw-OID pushes (such as `jj git push` sending `+<oid>:refs/heads/main`) must succeed."""
    repo = _init_repo(tmp_path / "repo")
    store_dir = tmp_path / "store"

    oid1 = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    # 1. Root push via raw commit OID
    in_s1 = io.StringIO(f"push {oid1}:refs/heads/main\n\n")
    out_s1 = io.StringIO()
    RemoteHelper(
        "origin", str(store_dir), repo_path=repo / ".git", in_stream=in_s1, out_stream=out_s1
    ).run()
    assert "ok refs/heads/main\n" in out_s1.getvalue()

    # 2. Incremental push via +<oid>:refs/heads/main (exact jj git push wire format)
    (repo / "file2.txt").write_text("second commit")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "Commit 2"], check=True)
    oid2 = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    in_s2 = io.StringIO(f"push +{oid2}:refs/heads/main\n\n")
    out_s2 = io.StringIO()
    RemoteHelper(
        "origin", str(store_dir), repo_path=repo / ".git", in_stream=in_s2, out_stream=out_s2
    ).run()
    assert "ok refs/heads/main\n" in out_s2.getvalue()

    # No transient refs left behind in local repo
    all_refs = subprocess.run(
        ["git", "-C", str(repo), "for-each-ref", "--format=%(refname)"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert not any(r.startswith("refs/bundlestore-tmp/") for r in all_refs)

    # Fresh repo can fetch the commit pushed via raw OID
    dest_repo = tmp_path / "dest"
    dest_repo.mkdir()
    subprocess.run(["git", "init", "-b", "main", str(dest_repo)], check=True, capture_output=True)
    in_f = io.StringIO(f"fetch {oid2} refs/heads/main\n\n")
    out_f = io.StringIO()
    RemoteHelper(
        "origin", str(store_dir), repo_path=dest_repo / ".git", in_stream=in_f, out_stream=out_f
    ).run()
    assert out_f.getvalue() == "\n"
    verify = subprocess.run(
        ["git", "-C", str(dest_repo), "cat-file", "-e", oid2],
        capture_output=True,
    )
    assert verify.returncode == 0


def test_push_blocked_on_unknown_writer_feature_while_list_works(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path / "repo")
    store_dir = tmp_path / "store"
    store = BundleStore.init_store(store_dir)
    manifest = store.read_manifest()
    manifest.required_writer_features = ["future-compactor"]
    store.write_manifest(manifest)

    # list still works (read-only compatibility)
    in_list = io.StringIO("list\n")
    out_list = io.StringIO()
    RemoteHelper(
        "origin", str(store_dir), repo_path=repo / ".git", in_stream=in_list, out_stream=out_list
    ).run()
    assert "@refs/heads/main HEAD\n\n" in out_list.getvalue()

    # push is rejected with an actionable error
    in_push = io.StringIO("push refs/heads/main:refs/heads/main\n\n")
    out_push = io.StringIO()
    RemoteHelper(
        "origin", str(store_dir), repo_path=repo / ".git", in_stream=in_push, out_stream=out_push
    ).run()
    assert (
        "error refs/heads/main Store requires unsupported writer feature(s): future-compactor"
        in (out_push.getvalue())
    )

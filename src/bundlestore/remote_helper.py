"""
Git remote helper line-delimited stdio wire protocol for bundlestore.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import TextIO
from uuid import uuid4

from bundlestore import __version__
from bundlestore.bundle import create_bundle, unbundle
from bundlestore.store import (
    BundleStore,
    InvalidStoreError,
    JournalEntry,
    StoreNotFoundError,
    UnsupportedFeatureError,
)


def parse_remote_url(url: str) -> Path:
    """
    Parses a bundlestore URL or path into a resolved local filesystem Path.
    Supported formats:
      bundlestore::/path/to/store
      bundlestore:///path/to/store
      file:///path/to/store
      /path/to/store
    """
    cleaned = url.strip()
    if cleaned.startswith("bundlestore::"):
        cleaned = cleaned[len("bundlestore::") :]
    elif cleaned.startswith("bundlestore://"):
        cleaned = cleaned[len("bundlestore://") :]
    elif cleaned.startswith("file://"):
        cleaned = cleaned[len("file://") :]

    return Path(cleaned).resolve()


class RemoteHelper:
    """
    Implements the Git remote helper wire protocol over line-based stdio streams.
    """

    def __init__(
        self,
        remote_name: str,
        url: str,
        repo_path: Path | str | None = None,
        in_stream: TextIO | None = None,
        out_stream: TextIO | None = None,
        err_stream: TextIO | None = None,
        client_id: str | None = None,
    ) -> None:
        self.remote_name = remote_name
        self.url = url
        self.store_path = parse_remote_url(url)
        git_dir = repo_path or os.environ.get("GIT_DIR") or ".git"
        self.repo_path = Path(git_dir).resolve()
        self.in_stream = in_stream or sys.stdin
        self.out_stream = out_stream or sys.stdout
        self.err_stream = err_stream or sys.stderr
        self._exit_code = 0

        if client_id:
            self.client_id = client_id
        else:
            env_id = os.environ.get("BUNDLESTORE_CLIENT_ID")
            if env_id:
                self.client_id = env_id
            else:
                try:
                    self.client_id = socket.gethostname() or "client"
                except Exception:
                    self.client_id = "client"

    def _get_store(self, create_if_missing: bool = False) -> BundleStore | None:
        try:
            return BundleStore.load_store(self.store_path)
        except (StoreNotFoundError, InvalidStoreError):
            if create_if_missing:
                return BundleStore.init_store(self.store_path)
            return None

    def run(self) -> int:
        """
        Main remote helper loop processing commands from Git until EOF.
        """
        while True:
            line = self.in_stream.readline()
            if not line:
                break
            command = line.strip()
            if not command:
                continue

            if command == "capabilities":
                self.handle_capabilities()
            elif command.startswith("list"):
                self.handle_list(command)
            elif command.startswith("push"):
                self.handle_push(command)
            elif command.startswith("fetch"):
                self.handle_fetch(command)
                if self._exit_code != 0:
                    break
            else:
                # Unsupported command
                self.out_stream.write("\n")
                self.out_stream.flush()

        return self._exit_code

    def handle_capabilities(self) -> None:
        """
        Responds to Git's 'capabilities' query.
        """
        self.out_stream.write("*push\n")
        self.out_stream.write("*fetch\n")
        self.out_stream.write("\n")
        self.out_stream.flush()

    def handle_list(self, command: str) -> None:
        """
        Lists available remote references.
        """
        store = self._get_store(create_if_missing=False)
        if store is None:
            # Uninitialized remote repository
            self.out_stream.write("@refs/heads/main HEAD\n\n")
            self.out_stream.flush()
            return

        refs = store.reconcile_refs()
        manifest = store.read_manifest()
        default_branch = manifest.default_branch

        for ref_name, oid in sorted(refs.items()):
            self.out_stream.write(f"{oid} {ref_name}\n")

        # Emit symbolic ref for HEAD if default branch is present or set
        if default_branch in refs:
            self.out_stream.write(f"@{default_branch} HEAD\n")
        elif not refs:
            self.out_stream.write(f"@{default_branch} HEAD\n")

        self.out_stream.write("\n")
        self.out_stream.flush()

    def _clean_env(self) -> dict[str, str]:
        env = dict(os.environ)
        env.pop("GIT_DIR", None)
        env.pop("GIT_WORK_TREE", None)
        return env

    def _resolve_bundle_ref(self, src: str, local_tip: str) -> tuple[str, str | None]:
        """Return (ref_for_bundle, temp_ref_to_cleanup).

        ``git bundle create`` requires a ref name rather than a raw OID or
        revision expression. When ``src`` does not name a ref (for example,
        ``jj git push`` passes ``<oid>:refs/heads/main``), create a transient
        ref pointing at ``local_tip`` for the duration of bundle creation.
        """
        sym_res = subprocess.run(
            ["git", "-C", str(self.repo_path), "rev-parse", "--symbolic-full-name", src],
            env=self._clean_env(),
            capture_output=True,
            text=True,
            check=False,
        )
        sym_ref = sym_res.stdout.strip()
        if sym_res.returncode == 0 and sym_ref:
            return sym_ref, None

        tmp_ref = f"refs/bundlestore-tmp/{uuid4().hex}"
        subprocess.run(
            ["git", "-C", str(self.repo_path), "update-ref", tmp_ref, local_tip],
            env=self._clean_env(),
            capture_output=True,
            text=True,
            check=True,
        )
        return tmp_ref, tmp_ref

    def handle_push(self, initial_line: str) -> None:
        """
        Processes a batch of 'push <src>:<dst>' commands until a blank line.
        """
        push_lines = [initial_line]
        while True:
            line = self.in_stream.readline()
            if not line:
                break
            stripped = line.strip()
            if not stripped:
                break
            push_lines.append(stripped)

        store = self._get_store(create_if_missing=True)
        assert store is not None

        pushed_any = False
        for push_cmd in push_lines:
            match = re.match(r"^push\s+(\+)?([^:]*):(.*)$", push_cmd)
            if not match:
                self.out_stream.write(f"error unknown push command: {push_cmd}\n")
                continue

            _, src, dst = match.groups()

            try:
                store.require_write_capabilities()
            except UnsupportedFeatureError as exc:
                self.out_stream.write(f"error {dst} {exc}\n")
                continue

            # Handle deletion: push :refs/heads/branch
            if not src:
                entry = JournalEntry(
                    seq=store.next_journal_seq(),
                    entry_id=uuid4().hex,
                    client_id=self.client_id,
                    timestamp=datetime.now(timezone.utc).isoformat(),
                    bundle_file="",
                    ref_name=dst,
                    old_oid=store.reconcile_refs().get(dst),
                    new_oid="",
                    prerequisites=[],
                    client_version=__version__,
                )
                store.record_journal_entry(entry)
                self.out_stream.write(f"ok {dst}\n")
                continue

            # Determine local commit SHA
            rev_res = subprocess.run(
                ["git", "-C", str(self.repo_path), "rev-parse", src],
                env=self._clean_env(),
                capture_output=True,
                text=True,
                check=False,
            )
            if rev_res.returncode != 0:
                err_msg = rev_res.stderr.strip() or f"Cannot resolve {src}"
                self.out_stream.write(f"error {dst} {err_msg}\n")
                continue

            local_tip = rev_res.stdout.strip()
            remote_refs = store.reconcile_refs()
            remote_tip = remote_refs.get(dst)

            if local_tip == remote_tip:
                self.out_stream.write(f"ok {dst}\n")
                continue

            # Check if local repo has remote_tip
            has_remote_tip = False
            if remote_tip:
                check_tip = subprocess.run(
                    ["git", "-C", str(self.repo_path), "cat-file", "-e", remote_tip],
                    env=self._clean_env(),
                    capture_output=True,
                )
                has_remote_tip = check_tip.returncode == 0

            # Determine base OID from local tracking ref if local lacks remote_tip
            base_oid = remote_tip
            if not has_remote_tip:
                short_dst = dst.replace("refs/heads/", "")
                tracking_ref = f"refs/remotes/{self.remote_name}/{short_dst}"
                track_res = subprocess.run(
                    ["git", "-C", str(self.repo_path), "rev-parse", tracking_ref],
                    env=self._clean_env(),
                    capture_output=True,
                    text=True,
                )
                if track_res.returncode == 0:
                    base_oid = track_res.stdout.strip()
                else:
                    base_oid = None

            # Create bundle
            bundle_filename = (
                f"{self.client_id}-{int(datetime.now().timestamp())}-{uuid4().hex[:8]}.bundle"
            )
            bundle_target = store.incoming_dir / bundle_filename

            tmp_ref: str | None = None
            try:
                bundle_ref, tmp_ref = self._resolve_bundle_ref(src, local_tip)
                if has_remote_tip and remote_tip:
                    # Thin incremental bundle against known remote tip
                    create_bundle(
                        self.repo_path,
                        bundle_target,
                        [f"^{remote_tip}", bundle_ref],
                    )
                    prereqs = [remote_tip]
                elif base_oid:
                    # Thin incremental bundle against local tracking base
                    create_bundle(
                        self.repo_path,
                        bundle_target,
                        [f"^{base_oid}", bundle_ref],
                    )
                    prereqs = [base_oid]
                else:
                    # Root bundle
                    create_bundle(
                        self.repo_path,
                        bundle_target,
                        [bundle_ref],
                    )
                    prereqs = []

                # Record journal entry
                entry = JournalEntry(
                    seq=store.next_journal_seq(),
                    entry_id=uuid4().hex,
                    client_id=self.client_id,
                    timestamp=datetime.now(timezone.utc).isoformat(),
                    bundle_file=f"incoming/{bundle_filename}",
                    ref_name=dst,
                    old_oid=base_oid,
                    new_oid=local_tip,
                    prerequisites=prereqs,
                    client_version=__version__,
                )
                store.record_journal_entry(entry)
                pushed_any = True
                self.out_stream.write(f"ok {dst}\n")
            except Exception as exc:
                self.out_stream.write(f"error {dst} {exc}\n")
            finally:
                if tmp_ref is not None:
                    subprocess.run(
                        ["git", "-C", str(self.repo_path), "update-ref", "-d", tmp_ref],
                        env=self._clean_env(),
                        capture_output=True,
                        check=False,
                    )

        if pushed_any and os.environ.get("BUNDLESTORE_AUTO_COMPACT", "1") != "0":
            from bundlestore.compaction import CompactionError, auto_compact

            try:
                auto_compact(
                    store,
                    client_id=self.client_id,
                    minor_threshold=int(os.environ.get("BUNDLESTORE_MINOR_THRESHOLD", "10")),
                    major_threshold=int(os.environ.get("BUNDLESTORE_MAJOR_THRESHOLD", "5")),
                    cooldown_seconds=float(os.environ.get("BUNDLESTORE_COMPACT_COOLDOWN", "60")),
                )
            except CompactionError as exc:
                self.err_stream.write(f"bundlestore: auto-compact skipped ({exc})\n")
                self.err_stream.flush()

        self.out_stream.write("\n")
        self.out_stream.flush()

    def handle_fetch(self, initial_line: str) -> None:
        """
        Processes a batch of 'fetch <sha> <ref>' commands until a blank line.
        """
        fetch_lines = [initial_line]
        while True:
            line = self.in_stream.readline()
            if not line:
                break
            stripped = line.strip()
            if not stripped:
                break
            fetch_lines.append(stripped)

        store = self._get_store(create_if_missing=False)
        if store is not None:
            # Unbundle active base snapshot, active deltas, and active incoming.
            # Retry in passes so bundles that sort out of causal order
            # (e.g. same-second pushes or lagged sync) succeed once their
            # prerequisites are unbundled.
            manifest = store.read_manifest()
            pending: list[Path] = []
            if manifest.base_snapshot:
                snap = store.snapshots_dir / manifest.base_snapshot
                if snap.exists():
                    pending.append(snap)
            pending.extend(store.list_active_bundles("deltas"))
            pending.extend(store.list_active_bundles("incoming"))

            while pending:
                next_pending: list[Path] = []
                made_progress = False
                for bundle_path in pending:
                    try:
                        unbundle(self.repo_path, bundle_path)
                        made_progress = True
                    except Exception:
                        next_pending.append(bundle_path)
                if not made_progress:
                    break
                pending = next_pending

            # Verify every requested commit is now present in the local repo
            missing: list[tuple[str, str]] = []
            for fline in fetch_lines:
                parts = fline.split(maxsplit=2)
                if len(parts) < 3:
                    continue
                sha, ref_name = parts[1], parts[2]
                check_res = subprocess.run(
                    ["git", "-C", str(self.repo_path), "cat-file", "-e", sha],
                    env=self._clean_env(),
                    capture_output=True,
                )
                if check_res.returncode != 0:
                    missing.append((sha, ref_name))

            if missing:
                details = ", ".join(f"{ref} ({sha[:8]})" for sha, ref in missing)
                self.err_stream.write(
                    f"bundlestore: sync incomplete for {details}; "
                    "bundle or prerequisite may still be syncing — retry shortly\n"
                )
                self.err_stream.flush()
                self._exit_code = 1
                return

        self.out_stream.write("\n")
        self.out_stream.flush()

"""
Minor and major compaction consolidation engine for bundlestore.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from bundlestore import __version__
from bundlestore.bundle import BundleError, create_bundle, read_bundle_header, unbundle
from bundlestore.store import BundleStore, StoreError


class CompactionError(StoreError):
    """Raised when compaction fails."""


def _clean_env() -> dict[str, str]:
    env = dict(os.environ)
    env.pop("GIT_DIR", None)
    env.pop("GIT_WORK_TREE", None)
    return env


def _unbundle_ordered(repo_path: Path, bundles: list[Path]) -> None:
    pending = list(bundles)
    while pending:
        next_pending: list[Path] = []
        made_progress = False
        last_exc: BundleError | None = None
        for bundle_path in pending:
            try:
                unbundle(repo_path, bundle_path)
                made_progress = True
            except BundleError as exc:
                last_exc = exc
                next_pending.append(bundle_path)
        if not made_progress:
            raise CompactionError(
                f"Failed to unbundle during compaction (concurrent compaction or sync lag): {last_exc}"
            ) from last_exc
        pending = next_pending


def minor_compaction(store: BundleStore, client_id: str | None = None) -> Path | None:
    """
    Consolidates pending incoming bundles into a peer-unique delta bundle in 'deltas/'.
    Safely removes processed incoming files upon success.
    Returns the path to the newly created delta bundle, or None if incoming is empty.
    """
    resolved_client = (
        (client_id or os.environ.get("BUNDLESTORE_CLIENT_ID") or "compactor")
        .replace("/", "_")
        .replace(" ", "_")
    )
    incoming = store.list_bundles("incoming")
    if not incoming:
        return None

    reconciled_refs = store.reconcile_refs()
    if not reconciled_refs:
        raise CompactionError("Cannot compact store with no active references")

    manifest = store.require_write_capabilities()
    store.deltas_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_repo = Path(tmp_dir)
        subprocess.run(
            ["git", "init", "--bare", str(tmp_repo)],
            check=True,
            capture_output=True,
            env=_clean_env(),
        )

        base_oids: list[str] = []
        if manifest.base_snapshot:
            base_file = store.snapshots_dir / manifest.base_snapshot
            if not base_file.exists():
                raise CompactionError(f"Base snapshot bundle missing: {base_file}")
            unbundle(tmp_repo, base_file)
            base_header = read_bundle_header(base_file)
            base_oids = list(base_header.references.values())

        # Unbundle existing deltas and incoming in dependency order
        _unbundle_ordered(tmp_repo, [*store.list_bundles("deltas"), *incoming])

        # Update refs in temporary bare repo
        for ref_name, oid in reconciled_refs.items():
            try:
                subprocess.run(
                    ["git", "-C", str(tmp_repo), "update-ref", ref_name, oid],
                    check=True,
                    capture_output=True,
                    env=_clean_env(),
                )
            except subprocess.CalledProcessError as exc:
                raise CompactionError(
                    f"Cannot compact: missing objects for {ref_name} ({oid[:8]}); "
                    "cloud sync may be incomplete"
                ) from exc

        ts = int(datetime.now().timestamp())
        delta_name = f"delta-{ts}-{resolved_client}-{uuid4().hex[:8]}.bundle"
        target_path = store.deltas_dir / delta_name
        tmp_target = target_path.with_suffix(f".tmp.{os.getpid()}.{uuid4().hex[:8]}")

        prereq_args = [f"^{oid}" for oid in set(base_oids) if oid]
        ranges = [*prereq_args, *reconciled_refs.keys()]

        try:
            create_bundle(tmp_repo, tmp_target, ranges)
            os.replace(tmp_target, target_path)
        except Exception as exc:
            tmp_target.unlink(missing_ok=True)
            raise CompactionError(f"Failed to create delta bundle: {exc}") from exc

        # Remove squashed incoming files
        for inc_path in incoming:
            inc_path.unlink(missing_ok=True)

    return target_path


def major_compaction(store: BundleStore, client_id: str | None = None) -> Path:
    """
    Consolidates base snapshot, all deltas, and incoming bundles into a single
    self-contained base bundle in 'snapshots/base-<timestamp>-<hash>.bundle'.
    Writes a WORM manifest generation, updates manifest.json, and cleans up retired bundles.
    """
    resolved_client = client_id or os.environ.get("BUNDLESTORE_CLIENT_ID") or "compactor"
    manifest = store.require_write_capabilities()
    journal_entries = store.list_journal_entries()
    latest_seq = max((e.seq for e in journal_entries), default=manifest.last_journal_seq)

    reconciled_refs = store.reconcile_refs()
    if not reconciled_refs:
        raise CompactionError("Cannot compact store with no active references")

    deltas_to_retire = store.list_bundles("deltas")
    incoming_to_retire = store.list_bundles("incoming")
    snapshots_to_retire = store.list_bundles("snapshots")
    store.snapshots_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_repo = Path(tmp_dir)
        subprocess.run(
            ["git", "init", "--bare", str(tmp_repo)],
            check=True,
            capture_output=True,
            env=_clean_env(),
        )

        # Unbundle base snapshot if present
        if manifest.base_snapshot:
            base_file = store.snapshots_dir / manifest.base_snapshot
            if not base_file.exists():
                raise CompactionError(f"Base snapshot bundle missing: {base_file}")
            unbundle(tmp_repo, base_file)

        # Unbundle deltas and incoming in dependency order
        _unbundle_ordered(tmp_repo, [*deltas_to_retire, *incoming_to_retire])

        # Update refs in temporary repo
        for ref_name, oid in reconciled_refs.items():
            try:
                subprocess.run(
                    ["git", "-C", str(tmp_repo), "update-ref", ref_name, oid],
                    check=True,
                    capture_output=True,
                    env=_clean_env(),
                )
            except subprocess.CalledProcessError as exc:
                raise CompactionError(
                    f"Cannot compact: missing objects for {ref_name} ({oid[:8]}); "
                    "cloud sync may be incomplete"
                ) from exc

        ts = int(datetime.now().timestamp())
        first_ref_oid = next(iter(reconciled_refs.values()))
        new_base_name = f"base-{ts}-{first_ref_oid[:8]}.bundle"
        target_path = store.snapshots_dir / new_base_name
        tmp_target = target_path.with_suffix(f".tmp.{os.getpid()}.{uuid4().hex[:8]}")

        try:
            create_bundle(tmp_repo, tmp_target, list(reconciled_refs.keys()))
            os.replace(tmp_target, target_path)
        except Exception as exc:
            tmp_target.unlink(missing_ok=True)
            raise CompactionError(f"Failed to create major snapshot bundle: {exc}") from exc

        # Atomically write WORM manifest generation and update pointer manifest
        manifest.created_at = datetime.now(timezone.utc).isoformat()
        manifest.base_snapshot = new_base_name
        manifest.refs = dict(reconciled_refs)
        manifest.last_journal_seq = latest_seq
        manifest.compacted_entry_ids = sorted(
            set(manifest.compacted_entry_ids) | {e.entry_id for e in journal_entries}
        )
        manifest.client_version = __version__
        store.write_manifest_generation(manifest, client_id=resolved_client)
        store.write_manifest(manifest)

        # Clean up retired deltas, incoming, and old snapshot bundles
        for delta_path in deltas_to_retire:
            delta_path.unlink(missing_ok=True)
        for inc_path in incoming_to_retire:
            inc_path.unlink(missing_ok=True)
        for old_base in snapshots_to_retire:
            if old_base.name != new_base_name:
                old_base.unlink(missing_ok=True)

    return target_path

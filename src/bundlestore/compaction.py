"""
Minor and major compaction consolidation engine for bundlestore.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from bundlestore import __version__
from bundlestore.bundle import BundleError, create_bundle, read_bundle_header, unbundle
from bundlestore.store import BundleStore, JournalEntry, Manifest, StoreError

DURATION_RE = re.compile(r"^(\d+)([smhd])$")
DURATION_MULTIPLIERS: dict[str, float] = {
    "s": 1.0,
    "m": 60.0,
    "h": 3600.0,
    "d": 86400.0,
}


@dataclass
class GCReport:
    """Summary of files removed (or eligible under dry-run) by gc_store()."""

    dry_run: bool
    removed_snapshots: list[Path] = field(default_factory=list)
    removed_deltas: list[Path] = field(default_factory=list)
    removed_incoming: list[Path] = field(default_factory=list)
    removed_journal: list[Path] = field(default_factory=list)
    removed_manifests: list[Path] = field(default_factory=list)

    @property
    def total_removed(self) -> int:
        return (
            len(self.removed_snapshots)
            + len(self.removed_deltas)
            + len(self.removed_incoming)
            + len(self.removed_journal)
            + len(self.removed_manifests)
        )


def parse_duration(spec: str) -> float:
    """Parse a duration string such as '0s', '30m', '24h', or '7d' into seconds."""
    match = DURATION_RE.match(spec.strip())
    if not match:
        raise StoreError(f"Invalid duration {spec!r}: expected <int><s|m|h|d> (e.g. 24h, 7d)")
    amount, unit = match.groups()
    return int(amount) * DURATION_MULTIPLIERS[unit]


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
    incoming = store.list_active_bundles("incoming")
    if not incoming:
        return None

    reconciled_refs = store.reconcile_refs()
    if not reconciled_refs:
        raise CompactionError("Cannot compact store with no active references")

    manifest = store.require_write_capabilities()
    worm_gc = "worm-gc" in manifest.required_writer_features
    active_deltas = store.list_active_bundles("deltas")
    store.deltas_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_repo = Path(tmp_dir)
        subprocess.run(
            ["git", "init", "--bare", str(tmp_repo)],
            check=True,
            capture_output=True,
            env=_clean_env(),
        )

        excluded_oids: set[str] = set()
        if manifest.base_snapshot:
            base_file = store.snapshots_dir / manifest.base_snapshot
            if not base_file.exists():
                raise CompactionError(f"Base snapshot bundle missing: {base_file}")
            unbundle(tmp_repo, base_file)
            base_header = read_bundle_header(base_file)
            excluded_oids.update(base_header.references.values())

        # Unbundle existing active deltas and incoming in dependency order
        _unbundle_ordered(tmp_repo, [*active_deltas, *incoming])
        for delta_file in active_deltas:
            delta_header = read_bundle_header(delta_file)
            excluded_oids.update(delta_header.references.values())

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

        prereq_args = [f"^{oid}" for oid in sorted(excluded_oids) if oid]
        ranges = [*prereq_args, *reconciled_refs.keys()]

        # Skip creating an empty delta if incoming commits are already covered
        count_res = subprocess.run(
            ["git", "-C", str(tmp_repo), "rev-list", "--count", *ranges],
            check=True,
            capture_output=True,
            text=True,
            env=_clean_env(),
        )
        if int(count_res.stdout.strip()) == 0:
            if not worm_gc:
                for inc_path in incoming:
                    inc_path.unlink(missing_ok=True)
            return None

        ts = int(datetime.now().timestamp())
        delta_name = f"delta-{ts}-{resolved_client}-{uuid4().hex[:8]}.bundle"
        target_path = store.deltas_dir / delta_name
        tmp_target = target_path.with_suffix(f".tmp.{os.getpid()}.{uuid4().hex[:8]}")

        try:
            create_bundle(tmp_repo, tmp_target, ranges)
            os.replace(tmp_target, target_path)
        except Exception as exc:
            tmp_target.unlink(missing_ok=True)
            raise CompactionError(f"Failed to create delta bundle: {exc}") from exc

        if worm_gc:
            store.write_delta_metadata(
                target_path,
                folded_incoming=[f"incoming/{p.name}" for p in incoming],
            )
        else:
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
    worm_gc = "worm-gc" in manifest.required_writer_features
    journal_entries = store.list_journal_entries()
    latest_seq = max((e.seq for e in journal_entries), default=manifest.last_journal_seq)

    reconciled_refs = store.reconcile_refs()
    if not reconciled_refs:
        raise CompactionError("Cannot compact store with no active references")

    deltas_to_retire = store.list_active_bundles("deltas")
    incoming_to_retire = store.list_active_bundles("incoming")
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

        head_ref = (
            manifest.default_branch
            if manifest.default_branch in reconciled_refs
            else next(iter(reconciled_refs))
        )
        subprocess.run(
            ["git", "-C", str(tmp_repo), "symbolic-ref", "HEAD", head_ref],
            check=True,
            capture_output=True,
            env=_clean_env(),
        )
        bundle_refs = [*reconciled_refs.keys(), "HEAD"]

        ts = int(datetime.now().timestamp())
        first_ref_oid = next(iter(reconciled_refs.values()))
        new_base_name = f"base-{ts}-{first_ref_oid[:8]}.bundle"
        target_path = store.snapshots_dir / new_base_name
        tmp_target = target_path.with_suffix(f".tmp.{os.getpid()}.{uuid4().hex[:8]}")

        try:
            create_bundle(tmp_repo, tmp_target, bundle_refs)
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
        newly_compacted_bundles = {
            *(f"deltas/{p.name}" for p in deltas_to_retire),
            *(f"incoming/{p.name}" for p in incoming_to_retire),
            *(e.bundle_file for e in journal_entries if e.bundle_file),
        }
        manifest.compacted_bundles = sorted(
            set(manifest.compacted_bundles) | newly_compacted_bundles
        )
        manifest.client_version = __version__
        store.write_manifest_generation(manifest, client_id=resolved_client)
        store.write_manifest(manifest)

        if not worm_gc:
            # Clean up retired deltas, incoming, and old snapshot bundles immediately
            for delta_path in deltas_to_retire:
                delta_path.unlink(missing_ok=True)
            for inc_path in incoming_to_retire:
                inc_path.unlink(missing_ok=True)
            for old_base in snapshots_to_retire:
                if old_base.name != new_base_name:
                    old_base.unlink(missing_ok=True)

    return target_path


def gc_store(
    store: BundleStore,
    *,
    older_than_seconds: float = 86400.0,
    dry_run: bool = False,
) -> GCReport:
    """
    Reclaim superseded snapshots, compacted deltas/incoming bundles, compacted
    journal entries, and superseded manifest generations older than the grace window.
    Deletes compacted incoming bundles before their journal records so no orphaned
    unjournaled bundles are left behind.
    """
    manifest = store.require_write_capabilities()
    cutoff = time.time() - older_than_seconds
    report = GCReport(dry_run=dry_run)

    def _is_eligible(path: Path) -> bool:
        return path.stat().st_mtime <= cutoff

    def _reclaim(path: Path, bucket: list[Path]) -> None:
        if not dry_run:
            path.unlink(missing_ok=True)
        bucket.append(path)

    # 1. Superseded snapshots (never delete active base_snapshot)
    for snap in store.list_bundles("snapshots"):
        if snap.name != manifest.base_snapshot and _is_eligible(snap):
            _reclaim(snap, report.removed_snapshots)

    compacted_bundles = set(manifest.compacted_bundles)
    compacted_ids = set(manifest.compacted_entry_ids)

    # 2. Compacted deltas and their metadata sidecars
    for delta in store.list_bundles("deltas"):
        if f"deltas/{delta.name}" in compacted_bundles and _is_eligible(delta):
            _reclaim(delta, report.removed_deltas)
            sidecar = delta.with_suffix(".json")
            if sidecar.exists():
                _reclaim(sidecar, report.removed_deltas)

    # 3. Compacted incoming bundles (removed BEFORE their journal JSON files)
    journal_files: list[tuple[Path, JournalEntry]] = []
    if store.journal_dir.exists():
        for jf in sorted(store.journal_dir.glob("*.json")):
            entry = JournalEntry.from_json(jf.read_text(encoding="utf-8"))
            journal_files.append((jf, entry))
            if entry.entry_id in compacted_ids and entry.bundle_file:
                compacted_bundles.add(entry.bundle_file)

    for inc in store.list_bundles("incoming"):
        if f"incoming/{inc.name}" in compacted_bundles and _is_eligible(inc):
            _reclaim(inc, report.removed_incoming)

    # 4. Compacted journal entries
    for jf, entry in journal_files:
        if entry.entry_id in compacted_ids and _is_eligible(jf):
            _reclaim(jf, report.removed_journal)

    # 5. Superseded manifest generations (keep the active manifest generation)
    if store.manifests_dir.exists():
        for mf in sorted(store.manifests_dir.glob("*.json")):
            gen = Manifest.from_json(mf.read_text(encoding="utf-8"))
            is_active = (
                gen.created_at == manifest.created_at
                and gen.base_snapshot == manifest.base_snapshot
                and gen.schema_version == manifest.schema_version
            )
            if not is_active and _is_eligible(mf):
                _reclaim(mf, report.removed_manifests)

    return report


def auto_compact(
    store: BundleStore,
    *,
    client_id: str | None = None,
    minor_threshold: int = 10,
    major_threshold: int = 5,
    cooldown_seconds: float = 60.0,
) -> Path | None:
    """
    Threshold-driven compaction helper intended for best-effort invocation after push.
    Applies a cooldown based on recent delta/manifest generation mtimes to avoid
    multi-peer compaction storms.
    """
    if cooldown_seconds > 0:
        recent_files = [
            *store.list_bundles("deltas"),
            *(sorted(store.manifests_dir.glob("*.json")) if store.manifests_dir.exists() else []),
        ]
        if recent_files:
            newest_mtime = max(p.stat().st_mtime for p in recent_files)
            if (time.time() - newest_mtime) < cooldown_seconds:
                return None

    result: Path | None = None
    if len(store.list_active_bundles("incoming")) >= minor_threshold:
        result = minor_compaction(store, client_id=client_id)
    if len(store.list_active_bundles("deltas")) >= major_threshold:
        result = major_compaction(store, client_id=client_id)
    return result


@dataclass
class IngestReport:
    """Summary of raw bundles adopted from drop/ by ingest_drop_bundles()."""

    ingested: list[Path] = field(default_factory=list)
    skipped: list[Path] = field(default_factory=list)


def ingest_drop_bundles(store: BundleStore) -> IngestReport:
    """
    Validate and idempotently adopt raw `git bundle create` files from `drop/`
    into WORM `incoming/` + `journal/` records. Partially synced or invalid
    bundles are left untouched in `drop/` and listed in `report.skipped`.
    """
    store.require_write_capabilities()
    report = IngestReport()
    existing_ids = {e.entry_id for e in store.list_journal_entries()}

    for drop_path in store.list_bundles("drop"):
        try:
            header = read_bundle_header(drop_path)
        except BundleError:
            report.skipped.append(drop_path)
            continue

        if not header.references:
            report.skipped.append(drop_path)
            continue

        raw_bytes = drop_path.read_bytes()
        digest = hashlib.sha256(raw_bytes).hexdigest()[:12]
        incoming_name = f"drop-{digest}.bundle"
        if not (store.incoming_dir / incoming_name).exists():
            store.write_incoming_bundle(incoming_name, raw_bytes)

        ts_iso = datetime.fromtimestamp(drop_path.stat().st_mtime, tz=timezone.utc).isoformat()
        old_oid = header.prerequisites[0] if len(header.prerequisites) == 1 else None

        for ref_name, new_oid in sorted(header.references.items()):
            entry_id = hashlib.sha256(f"{digest}:{ref_name}:{new_oid}".encode()).hexdigest()[:32]
            if entry_id in existing_ids:
                continue
            entry = JournalEntry(
                seq=store.next_journal_seq(),
                entry_id=entry_id,
                client_id="drop",
                timestamp=ts_iso,
                bundle_file=f"incoming/{incoming_name}",
                ref_name=ref_name,
                old_oid=old_oid,
                new_oid=new_oid,
                prerequisites=list(header.prerequisites),
                client_version=__version__,
            )
            store.record_journal_entry(entry)
            existing_ids.add(entry_id)

        drop_path.unlink(missing_ok=True)
        report.ingested.append(drop_path)

    return report

"""
Storage schema, manifest management, and append-only journal engine for bundlestore.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from bundlestore import __version__

SCHEMA_VERSION = 2
SUPPORTED_SCHEMA_VERSIONS: tuple[int, ...] = (1, 2)
KNOWN_READER_FEATURES: frozenset[str] = frozenset()
KNOWN_WRITER_FEATURES: frozenset[str] = frozenset({"worm-gc"})
NULL_OID = "0" * 40


class StoreError(Exception):
    """Base exception for bundlestore errors."""


class StoreNotFoundError(StoreError):
    """Raised when a specified store directory does not exist."""


class InvalidStoreError(StoreError):
    """Raised when a store directory layout or configuration is invalid."""


class CorruptStoreError(StoreError):
    """Raised when store metadata or journal records cannot be parsed."""


class UnsupportedFeatureError(StoreError):
    """Raised when a store requires capabilities not supported by this client."""


@dataclass
class Manifest:
    """Represents the root snapshot state of a bundle store."""

    store_id: str
    created_at: str
    default_branch: str = "refs/heads/main"
    schema_version: int = SCHEMA_VERSION
    base_snapshot: str | None = None
    refs: dict[str, str] = field(default_factory=dict)
    last_journal_seq: int = 0
    compacted_entry_ids: list[str] = field(default_factory=list)
    compacted_bundles: list[str] = field(default_factory=list)
    required_reader_features: list[str] = field(default_factory=list)
    required_writer_features: list[str] = field(default_factory=list)
    client_version: str | None = None

    def check_read_capabilities(
        self, known_reader_features: frozenset[str] = KNOWN_READER_FEATURES
    ) -> None:
        unknown = sorted(set(self.required_reader_features) - known_reader_features)
        if unknown:
            raise UnsupportedFeatureError(
                f"Store requires unsupported reader feature(s): {', '.join(unknown)}. "
                "Upgrade git-remote-bundlestore to read this store."
            )

    def check_write_capabilities(
        self,
        known_reader_features: frozenset[str] = KNOWN_READER_FEATURES,
        known_writer_features: frozenset[str] = KNOWN_WRITER_FEATURES,
    ) -> None:
        self.check_read_capabilities(known_reader_features)
        unknown = sorted(set(self.required_writer_features) - known_writer_features)
        if unknown:
            raise UnsupportedFeatureError(
                f"Store requires unsupported writer feature(s): {', '.join(unknown)}. "
                "Upgrade git-remote-bundlestore before pushing, compacting, or upgrading this store."
            )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, sort_keys=True)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Manifest:
        schema_ver = data.get("schema_version")
        if schema_ver not in SUPPORTED_SCHEMA_VERSIONS:
            raise InvalidStoreError(
                f"Unsupported schema version: {schema_ver} "
                f"(supported: {', '.join(str(v) for v in SUPPORTED_SCHEMA_VERSIONS)})"
            )
        store_id = data.get("store_id")
        created_at = data.get("created_at")
        if not store_id or not created_at:
            raise CorruptStoreError("Manifest missing required fields 'store_id' or 'created_at'")
        return cls(
            store_id=str(store_id),
            created_at=str(created_at),
            default_branch=str(data.get("default_branch", "refs/heads/main")),
            schema_version=int(schema_ver),
            base_snapshot=data.get("base_snapshot"),
            refs=dict(data.get("refs", {})),
            last_journal_seq=int(data.get("last_journal_seq", 0)),
            compacted_entry_ids=list(data.get("compacted_entry_ids", [])),
            compacted_bundles=list(data.get("compacted_bundles", [])),
            required_reader_features=list(data.get("required_reader_features", [])),
            required_writer_features=list(data.get("required_writer_features", [])),
            client_version=data.get("client_version"),
        )

    @classmethod
    def from_json(cls, text: str) -> Manifest:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise CorruptStoreError(f"Failed to parse manifest JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise CorruptStoreError("Manifest JSON must be an object")
        return cls.from_dict(data)


@dataclass
class JournalEntry:
    """Represents an append-only generation record for an applied or pushed bundle."""

    seq: int
    entry_id: str
    client_id: str
    timestamp: str
    bundle_file: str
    ref_name: str
    new_oid: str
    old_oid: str | None = None
    prerequisites: list[str] = field(default_factory=list)
    client_version: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, sort_keys=True)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> JournalEntry:
        required = [
            "seq",
            "entry_id",
            "client_id",
            "timestamp",
            "bundle_file",
            "ref_name",
            "new_oid",
        ]
        for req in required:
            if req not in data:
                raise CorruptStoreError(f"JournalEntry missing required field '{req}'")
        return cls(
            seq=int(data["seq"]),
            entry_id=str(data["entry_id"]),
            client_id=str(data["client_id"]),
            timestamp=str(data["timestamp"]),
            bundle_file=str(data["bundle_file"]),
            ref_name=str(data["ref_name"]),
            new_oid=str(data["new_oid"]),
            old_oid=data.get("old_oid"),
            prerequisites=list(data.get("prerequisites", [])),
            client_version=data.get("client_version"),
        )

    @classmethod
    def from_json(cls, text: str) -> JournalEntry:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise CorruptStoreError(f"Failed to parse JournalEntry JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise CorruptStoreError("JournalEntry JSON must be an object")
        return cls.from_dict(data)


class BundleStore:
    """Manages the disk layout, manifest, and journal entries for a bundlestore."""

    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).resolve()
        self.manifest_path = self.root / "manifest.json"
        self.manifests_dir = self.root / "manifests"
        self.journal_dir = self.root / "journal"
        self.snapshots_dir = self.root / "snapshots"
        self.deltas_dir = self.root / "deltas"
        self.incoming_dir = self.root / "incoming"
        self.drop_dir = self.root / "drop"

    @classmethod
    def init_store(
        cls,
        path: Path | str,
        default_branch: str = "refs/heads/main",
        schema_version: int = SCHEMA_VERSION,
        required_reader_features: list[str] | None = None,
        required_writer_features: list[str] | None = None,
    ) -> BundleStore:
        if schema_version not in SUPPORTED_SCHEMA_VERSIONS:
            raise InvalidStoreError(
                f"Unsupported schema version: {schema_version} "
                f"(supported: {', '.join(str(v) for v in SUPPORTED_SCHEMA_VERSIONS)})"
            )
        store = cls(path)
        if store.manifest_path.exists():
            raise InvalidStoreError(f"Store already exists at {store.root}")

        store.root.mkdir(parents=True, exist_ok=True)
        store.manifests_dir.mkdir(parents=True, exist_ok=True)
        store.journal_dir.mkdir(parents=True, exist_ok=True)
        store.snapshots_dir.mkdir(parents=True, exist_ok=True)
        store.deltas_dir.mkdir(parents=True, exist_ok=True)
        store.incoming_dir.mkdir(parents=True, exist_ok=True)
        store.drop_dir.mkdir(parents=True, exist_ok=True)

        now_iso = datetime.now(timezone.utc).isoformat()
        initial_manifest = Manifest(
            store_id=str(uuid4()),
            created_at=now_iso,
            default_branch=default_branch,
            schema_version=schema_version,
            base_snapshot=None,
            refs={},
            last_journal_seq=0,
            required_reader_features=sorted(set(required_reader_features or [])),
            required_writer_features=sorted(set(required_writer_features or [])),
            client_version=__version__,
        )
        initial_manifest.check_write_capabilities()
        store.write_manifest(initial_manifest)
        return store

    @classmethod
    def load_store(cls, path: Path | str) -> BundleStore:
        store = cls(path)
        if not store.root.exists():
            raise StoreNotFoundError(f"Store directory does not exist: {store.root}")
        if not store.root.is_dir():
            raise InvalidStoreError(f"Store path is not a directory: {store.root}")
        if not store.manifest_path.exists():
            raise InvalidStoreError(f"Store missing manifest.json at {store.manifest_path}")

        # Ensure layout directories exist
        store.manifests_dir.mkdir(parents=True, exist_ok=True)
        store.journal_dir.mkdir(parents=True, exist_ok=True)
        store.snapshots_dir.mkdir(parents=True, exist_ok=True)
        store.deltas_dir.mkdir(parents=True, exist_ok=True)
        store.incoming_dir.mkdir(parents=True, exist_ok=True)
        store.drop_dir.mkdir(parents=True, exist_ok=True)

        # Validate that manifest parses cleanly
        store.read_manifest()
        return store

    def list_manifest_generations(self) -> list[Manifest]:
        if not self.manifests_dir.exists():
            return []
        manifests: list[Manifest] = []
        for file in sorted(self.manifests_dir.glob("*.json")):
            try:
                content = file.read_text(encoding="utf-8")
                manifests.append(Manifest.from_json(content))
            except CorruptStoreError:
                raise
            except OSError as exc:
                raise StoreError(f"Failed to read manifest generation {file}: {exc}") from exc
        return manifests

    def read_manifest(self) -> Manifest:
        try:
            content = self.manifest_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise StoreError(f"Failed to read manifest at {self.manifest_path}: {exc}") from exc
        base_manifest = Manifest.from_json(content)

        generations = self.list_manifest_generations()
        if not generations:
            base_manifest.check_read_capabilities()
            return base_manifest

        candidates = [base_manifest, *generations]
        complete = [
            m
            for m in candidates
            if m.base_snapshot is None or (self.snapshots_dir / m.base_snapshot).exists()
        ]
        pool = complete or candidates
        selected = max(
            pool,
            key=lambda m: (
                m.schema_version,
                len(m.compacted_entry_ids),
                m.last_journal_seq,
                m.created_at,
                m.base_snapshot or "",
            ),
        )
        selected.check_read_capabilities()
        return selected

    def require_write_capabilities(self) -> Manifest:
        manifest = self.read_manifest()
        manifest.check_write_capabilities()
        return manifest

    def upgrade_store(
        self,
        *,
        required_reader_features: list[str] | None = None,
        required_writer_features: list[str] | None = None,
        client_id: str = "upgrader",
    ) -> Manifest:
        manifest = self.require_write_capabilities()
        merged_reader = sorted(
            set(manifest.required_reader_features) | set(required_reader_features or [])
        )
        merged_writer = sorted(
            set(manifest.required_writer_features) | set(required_writer_features or [])
        )
        upgraded = Manifest(
            store_id=manifest.store_id,
            created_at=datetime.now(timezone.utc).isoformat(),
            default_branch=manifest.default_branch,
            schema_version=SCHEMA_VERSION,
            base_snapshot=manifest.base_snapshot,
            refs=dict(manifest.refs),
            last_journal_seq=manifest.last_journal_seq,
            compacted_entry_ids=list(manifest.compacted_entry_ids),
            compacted_bundles=list(manifest.compacted_bundles),
            required_reader_features=merged_reader,
            required_writer_features=merged_writer,
            client_version=__version__,
        )
        upgraded.check_write_capabilities()
        self.write_manifest_generation(upgraded, client_id=client_id)
        self.write_manifest(upgraded)
        return upgraded

    def write_manifest_generation(self, manifest: Manifest, client_id: str = "compactor") -> Path:
        self.manifests_dir.mkdir(parents=True, exist_ok=True)
        clean_client = client_id.replace("/", "_").replace(" ", "_")
        filename = f"{manifest.last_journal_seq:06d}-{clean_client}-{uuid4().hex[:8]}.json"
        target_path = self.manifests_dir / filename
        tmp_path = target_path.with_suffix(f".tmp.{os.getpid()}.{uuid4().hex[:8]}")
        content = manifest.to_json()
        try:
            tmp_path.write_text(content, encoding="utf-8")
            os.replace(tmp_path, target_path)
        except OSError as exc:
            tmp_path.unlink(missing_ok=True)
            raise StoreError(
                f"Failed to write manifest generation at {target_path}: {exc}"
            ) from exc
        return target_path

    def write_manifest(self, manifest: Manifest) -> None:
        content = manifest.to_json()
        tmp_path = self.manifest_path.with_suffix(f".tmp.{os.getpid()}.{uuid4().hex[:8]}")
        try:
            tmp_path.write_text(content, encoding="utf-8")
            os.replace(tmp_path, self.manifest_path)
        except OSError as exc:
            tmp_path.unlink(missing_ok=True)
            raise StoreError(f"Failed to write manifest at {self.manifest_path}: {exc}") from exc

    def next_journal_seq(self) -> int:
        entries = self.list_journal_entries()
        if not entries:
            manifest = self.read_manifest()
            return manifest.last_journal_seq + 1
        return max(e.seq for e in entries) + 1

    def record_journal_entry(self, entry: JournalEntry) -> Path:
        self.journal_dir.mkdir(parents=True, exist_ok=True)
        clean_client = entry.client_id.replace("/", "_").replace(" ", "_")
        filename = f"{entry.seq:06d}-{clean_client}-{entry.entry_id[:8]}.json"
        target_path = self.journal_dir / filename

        if target_path.exists():
            raise StoreError(
                f"WORM invariant violation: journal entry {target_path} already exists"
            )

        tmp_path = target_path.with_suffix(".tmp")
        content = entry.to_json()
        try:
            tmp_path.write_text(content, encoding="utf-8")
            os.replace(tmp_path, target_path)
        except OSError as exc:
            tmp_path.unlink(missing_ok=True)
            raise StoreError(f"Failed to write journal entry {target_path}: {exc}") from exc
        return target_path

    def list_journal_entries(self) -> list[JournalEntry]:
        if not self.journal_dir.exists():
            return []
        entries: list[JournalEntry] = []
        for file in self.journal_dir.glob("*.json"):
            try:
                content = file.read_text(encoding="utf-8")
                entry = JournalEntry.from_json(content)
                entries.append(entry)
            except CorruptStoreError:
                raise
            except OSError as exc:
                raise StoreError(f"Failed to read journal file {file}: {exc}") from exc

        entries.sort(key=lambda e: (e.timestamp, e.new_oid, e.entry_id))
        return entries

    def reconcile_refs(self) -> dict[str, str]:
        manifest = self.read_manifest()
        refs: dict[str, str] = dict(manifest.refs)
        compacted_ids = set(manifest.compacted_entry_ids)
        use_legacy_seq_watermark = not compacted_ids and manifest.last_journal_seq > 0

        journal_entries = self.list_journal_entries()
        for entry in journal_entries:
            if entry.entry_id in compacted_ids:
                continue
            if use_legacy_seq_watermark and entry.seq <= manifest.last_journal_seq:
                continue

            current_tip = refs.get(entry.ref_name)
            is_initial = current_tip is None
            matches_expected_base = current_tip == entry.old_oid

            if is_initial or matches_expected_base:
                if entry.new_oid in ("", NULL_OID):
                    refs.pop(entry.ref_name, None)
                else:
                    refs[entry.ref_name] = entry.new_oid
            else:
                # Concurrent divergence or non-fast-forward push
                if entry.new_oid == current_tip:
                    # Same tip reached via alternate push
                    continue
                diverged_ref = f"{entry.ref_name}-diverged-{entry.client_id}-{entry.new_oid[:8]}"
                refs[diverged_ref] = entry.new_oid

        return refs

    def write_incoming_bundle(self, filename: str, content: bytes) -> Path:
        self.incoming_dir.mkdir(parents=True, exist_ok=True)
        dest = self.incoming_dir / filename
        if dest.exists():
            raise StoreError(f"WORM invariant violation: incoming bundle {dest} already exists")

        tmp = dest.with_suffix(".tmp")
        try:
            tmp.write_bytes(content)
            os.replace(tmp, dest)
        except OSError as exc:
            tmp.unlink(missing_ok=True)
            raise StoreError(f"Failed to write incoming bundle {dest}: {exc}") from exc
        return dest

    def list_bundles(
        self, category: Literal["snapshots", "deltas", "incoming", "drop"]
    ) -> list[Path]:
        target_dir = {
            "snapshots": self.snapshots_dir,
            "deltas": self.deltas_dir,
            "incoming": self.incoming_dir,
            "drop": self.drop_dir,
        }[category]
        if not target_dir.exists():
            return []
        bundles = [p for p in target_dir.glob("*.bundle") if p.is_file()]
        bundles.sort()
        return bundles

    def write_delta_metadata(self, delta_path: Path, folded_incoming: list[str]) -> Path:
        meta_path = delta_path.with_suffix(".json")
        tmp_path = meta_path.with_suffix(f".tmp.{os.getpid()}.{uuid4().hex[:8]}")
        payload = json.dumps(
            {
                "delta_file": f"deltas/{delta_path.name}",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "folded_incoming": sorted(set(folded_incoming)),
                "client_version": __version__,
            },
            indent=2,
            sort_keys=True,
        )
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, meta_path)
        return meta_path

    def _folded_incoming_from_deltas(self, compacted_bundles: set[str]) -> set[str]:
        if not self.deltas_dir.exists():
            return set()
        folded: set[str] = set()
        for meta_file in sorted(self.deltas_dir.glob("*.json")):
            delta_rel = f"deltas/{meta_file.stem}.bundle"
            if delta_rel in compacted_bundles:
                continue
            data = json.loads(meta_file.read_text(encoding="utf-8"))
            folded.update(data.get("folded_incoming", []))
        return folded

    def list_active_bundles(self, category: Literal["deltas", "incoming"]) -> list[Path]:
        manifest = self.read_manifest()
        retired = set(manifest.compacted_bundles)
        if category == "incoming":
            retired |= self._folded_incoming_from_deltas(retired)
        return [p for p in self.list_bundles(category) if f"{category}/{p.name}" not in retired]

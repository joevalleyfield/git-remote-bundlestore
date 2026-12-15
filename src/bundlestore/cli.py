"""
Command-line interfaces for git-remote-bundlestore helper and bundlestore utility.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from bundlestore import __version__
from bundlestore.remote_helper import RemoteHelper
from bundlestore.store import BundleStore, StoreError


def main_remote_helper(argv: list[str] | None = None) -> int:
    """
    Entry point for Git remote helper: git-remote-bundlestore <remote> <url>
    """
    args = argv if argv is not None else sys.argv[1:]
    if len(args) < 2:
        sys.stderr.write("Usage: git-remote-bundlestore <remote-name> <url>\n")
        return 1

    remote_name = args[0]
    url = args[1]
    helper = RemoteHelper(remote_name=remote_name, url=url)
    return helper.run()


def cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.path)
    try:
        store = BundleStore.init_store(target, default_branch=args.default_branch)
        print(f"Initialized empty bundlestore at {store.root} (branch: {args.default_branch})")
        return 0
    except StoreError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1


def cmd_status(args: argparse.Namespace) -> int:
    target = Path(args.path)
    try:
        store = BundleStore.load_store(target)
        manifest = store.read_manifest()
        journal_entries = store.list_journal_entries()
        incoming = store.list_bundles("incoming")
        deltas = store.list_bundles("deltas")
        snapshots = store.list_bundles("snapshots")

        client_versions = sorted(
            {
                v
                for v in [manifest.client_version, *(e.client_version for e in journal_entries)]
                if v
            }
        )
        print(f"BundleStore: {store.root}")
        print(f"Store ID:    {manifest.store_id}")
        print(f"Schema:      v{manifest.schema_version}")
        print(f"Created At:  {manifest.created_at}")
        print(f"Branch:      {manifest.default_branch}")
        print(f"Snapshot:    {manifest.base_snapshot or 'None'}")
        print(
            f"Journal:     {len(journal_entries)} entries (last seq: {manifest.last_journal_seq})"
        )
        print(f"Incoming:    {len(incoming)} bundles")
        print(f"Deltas:      {len(deltas)} bundles")
        print(f"Snapshots:   {len(snapshots)} bundles")
        print(
            "Features:    "
            f"reader={manifest.required_reader_features or 'none'}, "
            f"writer={manifest.required_writer_features or 'none'}"
        )
        print(f"Clients:     {', '.join(client_versions) if client_versions else 'unknown'}")
        return 0
    except StoreError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1


def cmd_refs(args: argparse.Namespace) -> int:
    target = Path(args.path)
    try:
        store = BundleStore.load_store(target)
        refs = store.reconcile_refs()
        if not refs:
            print("No references in store.")
            return 0
        for ref_name, oid in sorted(refs.items()):
            print(f"{oid} {ref_name}")
        return 0
    except StoreError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1


def cmd_compact(args: argparse.Namespace) -> int:
    from bundlestore.compaction import major_compaction, minor_compaction

    target = Path(args.path)
    try:
        store = BundleStore.load_store(target)
        if args.major:
            base_bundle = major_compaction(store)
            print(f"Major compaction completed: created snapshot {base_bundle.name}")
        else:
            delta_bundle = minor_compaction(store)
            if delta_bundle:
                print(f"Minor compaction completed: created delta {delta_bundle.name}")
            else:
                print("No incoming bundles to compact.")
        return 0
    except StoreError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1


def cmd_upgrade(args: argparse.Namespace) -> int:
    target = Path(args.path)
    try:
        store = BundleStore.load_store(target)
        upgraded = store.upgrade_store(required_writer_features=args.enable or None)
        print(
            f"Upgraded bundlestore at {store.root} to schema v{upgraded.schema_version} "
            f"(writer features: {upgraded.required_writer_features or 'none'})"
        )
        return 0
    except StoreError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1


def cmd_gc(args: argparse.Namespace) -> int:
    from bundlestore.compaction import gc_store, parse_duration

    target = Path(args.path)
    try:
        older_than_seconds = parse_duration(args.older_than)
        store = BundleStore.load_store(target)
        report = gc_store(store, older_than_seconds=older_than_seconds, dry_run=args.dry_run)
        prefix = "GC dry-run" if report.dry_run else "GC completed"
        print(
            f"{prefix}: {report.total_removed} file(s) "
            f"(snapshots={len(report.removed_snapshots)}, "
            f"deltas={len(report.removed_deltas)}, "
            f"incoming={len(report.removed_incoming)}, "
            f"journal={len(report.removed_journal)}, "
            f"manifests={len(report.removed_manifests)})"
        )
        return 0
    except StoreError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1


def cmd_ingest(args: argparse.Namespace) -> int:
    from bundlestore.compaction import ingest_drop_bundles

    target = Path(args.path)
    try:
        store = BundleStore.load_store(target)
        report = ingest_drop_bundles(store)
        print(
            f"Ingest completed: adopted {len(report.ingested)} bundle(s), "
            f"skipped {len(report.skipped)}"
        )
        return 0
    except StoreError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1


def main(argv: list[str] | None = None) -> int:
    """
    Entry point for general bundlestore CLI.
    """
    parser = argparse.ArgumentParser(prog="bundlestore", description="Git BundleStore CLI utility")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="subcommand", required=True)

    init_p = subparsers.add_parser("init", help="Initialize a new bundlestore directory")
    init_p.add_argument("path", help="Path to store directory")
    init_p.add_argument("--default-branch", default="refs/heads/main", help="Default branch name")
    init_p.set_defaults(func=cmd_init)

    status_p = subparsers.add_parser("status", help="Show summary status of a bundlestore")
    status_p.add_argument("path", help="Path to store directory")
    status_p.set_defaults(func=cmd_status)

    refs_p = subparsers.add_parser("refs", help="List reconciled references in a bundlestore")
    refs_p.add_argument("path", help="Path to store directory")
    refs_p.set_defaults(func=cmd_refs)

    compact_p = subparsers.add_parser(
        "compact", help="Run minor or major compaction on a bundlestore"
    )
    compact_p.add_argument("path", help="Path to store directory")
    compact_p.add_argument(
        "--major", action="store_true", help="Perform major compaction into snapshot"
    )
    compact_p.set_defaults(func=cmd_compact)

    upgrade_p = subparsers.add_parser(
        "upgrade", help="Upgrade store metadata to the latest supported schema version"
    )
    upgrade_p.add_argument("path", help="Path to store directory")
    upgrade_p.add_argument(
        "--enable",
        action="append",
        default=[],
        help="Activate a writer capability feature (e.g. worm-gc)",
    )
    upgrade_p.set_defaults(func=cmd_upgrade)

    gc_p = subparsers.add_parser(
        "gc", help="Reclaim superseded bundles, journal entries, and manifests after grace window"
    )
    gc_p.add_argument("path", help="Path to store directory")
    gc_p.add_argument(
        "--older-than",
        default="24h",
        help="Minimum file age before deletion (e.g. 0s, 30m, 24h, 7d; default: 24h)",
    )
    gc_p.add_argument(
        "--dry-run", action="store_true", help="Report eligible files without deleting them"
    )
    gc_p.set_defaults(func=cmd_gc)

    ingest_p = subparsers.add_parser(
        "ingest", help="Adopt raw git bundles dropped into drop/ into incoming/ and journal/"
    )
    ingest_p.add_argument("path", help="Path to store directory")
    ingest_p.set_defaults(func=cmd_ingest)

    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    return args.func(args)  # type: ignore[no-any-return]

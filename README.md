# git-remote-bundlestore

> **LSM-tree / SSTable storage architecture for Git repositories over dumb cloud storage.**

`git-remote-bundlestore` is a Git remote helper (`bundlestore::...`) that eliminates the corruption, race conditions, and inode explosion of hosting Git bare repositories on cloud-synced folders (Dropbox, iCloud Drive, Google Drive, OneDrive, Syncthing, Nextcloud, or NAS shares).

---

## 1. Why Bare Repositories Fail on Cloud Drives

Sync engines are designed for document sync, not POSIX filesystem semantics. Placing standard Git bare repositories inside cloud folders causes catastrophic failure modes:

1. **In-Place Ref Mutation**: When multiple machines push, Git overwrites ref files (or `packed-refs`). Cloud sync engines detect concurrent edits and generate conflict copies (e.g. `main (MacBook Pro's conflicted copy 2026-09-23).txt`), destroying ref continuity.
2. **Missing Distributed Locking**: Git relies on local advisory or hard-link locks (`HEAD.lock`, `refs/heads/main.lock`). Cloud sync does not propagate filesystem locks in real time, leading to silent overwrites and corrupted tip pointers.
3. **Inode Explosion**: A standard Git repository generates thousands of loose object files (`objects/xx/yyyy...`). Cloud sync engines choke, queue indefinitely, or throttle sync operations when handling tens of thousands of tiny files.

---

## 2. The Solution: LSM-Tree / SSTable Architecture

Instead of mutating refs and writing loose objects in place, `git-remote-bundlestore` treats the cloud store as an **immutable, append-only Log-Structured Merge-tree (LSM-tree)**:

```text
<project>.bundlestore/
├── manifest.json              <- Initial/bootstrap manifest and local pointer
├── manifests/                 <- WORM compaction manifest generations
│   └── 000005-macbook-a1b2c3d4.json
├── journal/                   <- Append-only log of applied bundle generations
│   ├── 000001-macbook.json
│   └── 000002-workstation.json
├── snapshots/                 <- Major compaction: consolidated base bundles (SSTables)
│   └── base-20260923-a1b2c3.bundle
├── deltas/                    <- Minor compaction: peer-unique WORM increments
│   ├── delta-1727045200-macbook-c3d4e5f6.bundle
│   └── delta-1727045300-workstation-a1b2c3d4.bundle
├── incoming/                  <- Lock-free inbox for client pushes
│   ├── macbook-1727045000-d8329f.bundle
│   └── workstation-1727045120-f47a1b.bundle
└── drop/                      <- No-software dropbox for raw `git bundle create` files
    └── manual-fix.bundle
```

### Storage Invariants

1. **Write Once, Read Many (WORM)**: Files in `incoming/`, `deltas/`, `snapshots/`, `journal/`, and `manifests/` are strictly immutable. Once written, they are never edited in place.
2. **Lock-Free Pushes**: Clients push by writing a unique bundle into `incoming/` along with an atomic generation claim. No client ever takes a global repository lock.
3. **Eventual Consistency & Deterministic Divergence Handling**: Over async cloud storage with no central coordinator, branch tips are **eventually consistent**—two disconnected peers can each temporarily see their own push as `main` until `journal/*.json` syncs. Once synced, journal entries are ordered deterministically by `(timestamp, new_oid, entry_id)` (independent of local `seq` guesses) so every peer converges to the exact same state: the earliest entry updates the main branch tip, and any concurrent branch head appears as `refs/remotes/<remote>/<branch>-diverged-<client>-<hash>`, allowing clean Git-native merges with zero data loss.
4. **Two-Tier Compaction & Peer-Safe Manifests**:
   - **Minor Compaction**: Consolidates active `incoming/` pushes into strictly incremental, peer-unique WORM `deltas/delta-<timestamp>-<client>-<uuid>.bundle` files (excluding both `base_snapshot` and prior active delta tips so deltas never duplicate commits).
   - **Major Compaction**: Unpacks snapshots, deltas, and any pending `incoming/` pushes into a consolidated `base-<timestamp>-<hash>.bundle`, records every folded journal entry in `compacted_entry_ids`, writes an immutable WORM manifest generation to `manifests/<seq>-<client>-<id>.json` (plus updates `manifest.json`), and retires superseded bundles. Tracking `compacted_entry_ids` ensures `reconcile_refs()` only skips entries already folded into the active `base_snapshot`, never dropping a delayed peer's push due to a colliding or lower `seq`.
   - **Grace-Period Garbage Collection (`worm-gc`)**: When `worm-gc` is enabled on a v2 store (`bundlestore upgrade --enable worm-gc`), compaction is strictly additive (no immediate `unlink()`), `fetch` and `compact` skip already-compacted bundles via `compacted_entry_ids`/`compacted_bundles` and delta sidecars, and `bundlestore gc --older-than <duration>` safely reclaims superseded snapshots, deltas, incoming bundles, compacted journal entries, and old manifest generations after a sync grace window.
5. **Capability Negotiation & Two-Phase Store Upgrades**:
   - Stores support `schema_version = 1` (legacy-compatible) and `schema_version = 2` (capability-negotiated, default for new stores).
   - `schema_version = 2` manifests track operation-scoped feature gates: `required_reader_features` (required for `list`, `fetch`, `reconcile_refs`, `status`) and `required_writer_features` (required for `push`, `compact`, `gc`, `upgrade`), plus `client_version` telemetry on manifests and journal entries.
   - If a client encounters an unknown writer feature, it remains read-only (`fetch`/`list` still work) and refuses writes/compactions with an actionable upgrade error rather than silently stripping fields or clobbering newer conventions.
   - Existing `schema_version = 1` stores stay v1-compatible until explicitly upgraded via `bundlestore upgrade <store>`.
6. **Graceful Sync-Lag & Partial-Arrival Handling**:
   - **Unjournaled Bundles**: Bundles in `incoming/` without a matching `journal/*.json` entry are ignored during `list` until their journal entry syncs.
   - **Out-of-Order / Lagged Bundles**: `fetch` unbundles in multi-pass dependency order and verifies all requested commits exist locally. If a bundle or prerequisite hasn't finished syncing yet, `fetch` aborts cleanly with a retryable sync-incomplete message without corrupting local refs; retrying once sync completes converges deterministically.
   - **Safe Compaction**: Compaction validates all reconciled ref tips exist in the unpacked bundle set before creating or retiring any files.

---

## 3. Git-Native Ergonomics

`git-remote-bundlestore` requires no server daemons, no background workers, and no SSH setup. It is a standard Git remote helper invoked automatically by Git when using the `bundlestore::` protocol prefix.

### Adding a Remote
```bash
# Add a cloud-synced folder as a remote
git remote add cloud bundlestore:///Users/tim/Dropbox/GitStores/myproject.bundlestore

# Push branches
git push cloud main

# Fetch and pull
git fetch cloud
git pull cloud main

# Clone directly from a store
git clone bundlestore:///Users/tim/Dropbox/GitStores/myproject.bundlestore myproject
```

### Store Management CLI
The `bundlestore` utility inspects and compacts stores directly:
```bash
# Initialize a store explicitly (optional; first push also initializes)
bundlestore init /Users/tim/Dropbox/GitStores/myproject.bundlestore

# Inspect store manifest, journal sequence, and bundle counts
bundlestore status /Users/tim/Dropbox/GitStores/myproject.bundlestore

# List reconciled remote references
bundlestore refs /Users/tim/Dropbox/GitStores/myproject.bundlestore

# Consolidate incoming pushes into a delta bundle (or add --major for a base snapshot)
bundlestore compact /Users/tim/Dropbox/GitStores/myproject.bundlestore
bundlestore compact --major /Users/tim/Dropbox/GitStores/myproject.bundlestore

# Explicitly upgrade a schema v1 store to schema v2 (or activate new features)
bundlestore upgrade /Users/tim/Dropbox/GitStores/myproject.bundlestore
bundlestore upgrade --enable worm-gc /Users/tim/Dropbox/GitStores/myproject.bundlestore

# Reclaim superseded bundles, journal entries, and manifests older than the grace window
bundlestore gc --older-than 24h /Users/tim/Dropbox/GitStores/myproject.bundlestore

# Adopt raw `git bundle create` files dropped into drop/ by no-software machines
bundlestore ingest /Users/tim/Dropbox/GitStores/myproject.bundlestore
```

### No-Software Mode (Plain `git` + Cloud Folder)
On a machine without `git-remote-bundlestore` installed:
- **Read / clone**: Run `git clone <store>/snapshots/base-*.bundle myrepo` to clone the latest consolidated snapshot directly, and inspect `manifest.json` (or `git bundle unbundle` newer files in `deltas/` and `incoming/`) to reach the exact tip.
- **Push**: Run `git bundle create <store>/drop/my-fix.bundle origin/main..main` and let the cloud folder sync. The next time a `bundlestore`-equipped machine runs `bundlestore ingest <store>`, the bundle is validated, promoted idempotently into `incoming/` + `journal/`, and reconciled through the same divergence-safe path without weakening sync-lag safety on `incoming/`.

### Compaction & Lifecycle Guide
- **When compaction runs automatically (`auto-compact`)**: After a successful `push`, `git-remote-bundlestore` runs best-effort, non-fatal compaction when active `incoming/` reaches `10` bundles (`BUNDLESTORE_MINOR_THRESHOLD`, running minor compaction) or active `deltas/` reaches `5` bundles (`BUNDLESTORE_MAJOR_THRESHOLD`, running major compaction), subject to a `60s` cooldown (`BUNDLESTORE_COMPACT_COOLDOWN`) to avoid multi-peer storms. Set `BUNDLESTORE_AUTO_COMPACT=0` to disable auto-compaction. If compaction encounters transient sync lag, the push still succeeds and logs a non-fatal notice to `stderr`.
- **When to run manually**: Run `bundlestore compact --major <store>` anytime you want a fresh single-file snapshot in `snapshots/` (ideal before a new machine clones).
- **WORM + GC**: On stores upgraded with `bundlestore upgrade --enable worm-gc`, compaction never deletes files immediately; run `bundlestore gc --older-than 24h <store>` (or `--dry-run` first) to reclaim superseded snapshots, deltas, incoming bundles, compacted journal entries, and old manifest generations after your cloud sync grace window.

---

## 4. Architecture & Wire Protocol

When Git executes any network command against a `bundlestore::` remote, it executes `git-remote-bundlestore <remote> <url>` and communicates over stdin/stdout using Git's remote helper wire protocol:

```text
Git                              git-remote-bundlestore
 │                                       │
 │  capabilities                         │
 ├──────────────────────────────────────>│
 │  *push                                │
 │  *fetch                               │
 │  \n                                   │
 │<──────────────────────────────────────┤
 │                                       │
 │  list                                 │
 ├──────────────────────────────────────>│
 │  [Reconcile manifest & journal]       │
 │  4f8a1b2c3d4e5f... refs/heads/main    │
 │  @refs/heads/main HEAD                │
 │  \n                                   │
 │<──────────────────────────────────────┤
 │                                       │
 │  push refs/heads/main:refs/heads/main │
 ├──────────────────────────────────────>│
 │  [Generate bundle remote_tip..HEAD]   │
 │  [Write incoming/<id>.bundle]         │
 │  ok refs/heads/main                   │
 │  \n                                   │
 │<──────────────────────────────────────┤
```

---

## 5. Development Disciplines

- **Zero External Runtime Dependencies**: Built strictly using the Python 3.10+ standard library (`pathlib`, `subprocess`, `json`, `hashlib`, `uuid`, `shutil`, `sys`, `argparse`).
- **100% Statement and Branch Test Coverage**: Enforced on every build via `pytest --cov=bundlestore --cov-fail-under=100`.
- **Concentric Rhythm**: Readme-Driven Development (RDD) $\rightarrow$ Behavior-Driven Acceptance Scenarios (BDD) $\rightarrow$ Test-Driven Unit Red/Green Cycles (TDD).
- **Colocated Jujutsu (`jj`) & Conventional Commits**: Colocated `.jj` repository with strict task-tracking workboards (`tasks/`).

---

## 6. Verification Commands

```bash
# Run test suite with 100% test and branch coverage enforcement
uv run pytest

# Linting
uv run ruff check .

# Formatting
uv run ruff format --check .

# Type checking
uv run mypy src tests

# Update task workboard
python3 tasks/scripts/sync_workboard.py
```

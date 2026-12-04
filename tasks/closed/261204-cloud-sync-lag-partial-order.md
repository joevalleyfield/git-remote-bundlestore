Filed as: 261204-cloud-sync-lag-partial-order
FKA:
AKA: sync lag; partial sync; out-of-order journal arrival; graceful retry
Legacy index:

keywords: store, journal, bundle, remote-helper, hardening, active, correctness

Parent:
Depends on:
Blocks:
Blocked by:
Related: `261204-concurrent-push-race-and-stress`, `261204-disconnected-root-history-divergence`

# Graceful Handling of Cloud Sync Lag, Partial Sync, and Out-of-Order Arrival

Handle partial and out-of-order cloud-folder synchronization (journal entries arriving before bundles, bundles arriving before journal entries, or partial/lagged subsets across clients) gracefully with deterministic try/fail/retry semantics.

## Current Reality
- `BundleStore.list_journal_entries()` reads all `journal/*.json` files and sorts by `(seq, timestamp, entry_id)`.
- `BundleStore.reconcile_refs()` replays all journal entries after `manifest.last_journal_seq` without checking whether the referenced `bundle_file` in `incoming/`, `deltas/`, or `snapshots/` has actually finished syncing to disk.
- `RemoteHelper.handle_fetch()` unbundles all `.bundle` files in `snapshots/`, `deltas/`, and `incoming/` without verifying journal/bundle consistency or distinguishing transient sync-lag gaps from permanent corruption.
- No tests currently simulate partial sync, out-of-order arrival, or retry-after-sync-completion.

## Desired Reality
- When cloud sync is mid-flight or lagged (e.g., `journal/*.json` is present before its `incoming/*.bundle`, or `incoming/*.bundle` is present without its journal entry, or a prerequisite bundle hasn't synced yet), `bundlestore` fails/defers cleanly with a clear, actionable retryable status/message rather than crashing or corrupting refs.
- Once the missing files finish syncing, retrying `list`/`fetch`/`push` converges deterministically to the exact expected refs and history.
- Out-of-order journal arrival across clients (Client A and Client B seeing different partial subsets of `journal/` at different times) converges deterministically once sync completes.

## Gap Analysis
- Need explicit handling for:
  1. Journal entry present, referenced `bundle_file` missing or incomplete (transient sync lag vs corrupt JSON/bundle).
  2. Bundle file present in `incoming/`, corresponding `journal/*.json` not yet synced.
  3. Out-of-order `journal/*.json` arrival where an entry with a higher `seq` (or later timestamp) arrives before an earlier entry it builds on (`old_oid` not yet present in `reconcile_refs()`).
  4. `handle_fetch()` / `reconcile_refs()` behavior when a ref's tip commit is not yet unbundled locally due to a lagged bundle.
- Need simulated sync-lag harness and BDD/unit tests covering partial, delayed, and out-of-order sync followed by retry.

## Known Facts / Assumptions / Unknowns
- **Fact**: Cloud sync engines (Dropbox, iCloud Drive, Google Drive, Syncthing) sync individual files independently and do not guarantee atomic multi-file ordering between `incoming/*.bundle` and `journal/*.json`.
- **Assumption**: Writing `.tmp` + `os.replace` prevents half-written files on the originating machine, but remote machines can still observe one file before the other.
- **Unknown**: Whether `reconcile_refs()` should skip/defer journal entries whose `bundle_file` is missing on disk, or expose them only once the bundle is present (or surface a diagnostic warning/retryable error).

## Investigations
- Audit `reconcile_refs()`, `handle_fetch()`, `handle_list()`, and `unbundle()` failure modes when `bundle_file` is missing, truncated, or lacks a prerequisite commit.
- Design deterministic ordering / deferral rules when `journal/*.json` entries arrive out of causal order (`old_oid` not yet seen).

## Models / Forecasts / Risks
- **Risk**: If `reconcile_refs()` advertises a ref tip whose bundle hasn't synced yet, `git fetch` will fail with a missing object error; conversely, deferring or gating on bundle availability avoids advertising unfetchable tips during transient lag.
- **Risk**: Out-of-order `journal/*.json` arrival could misclassify a valid linear fast-forward as `-diverged-` if `seq=2` is reconciled before `seq=1` arrives—needs clear semantics on whether `reconcile_refs()` is purely a function of currently visible state or defers/re-evaluates cleanly on retry.

## Transformations
- Define and document sync-lag / partial-arrival semantics in `README.md` (RDD).
- Harden `store.py` and `remote_helper.py` for graceful try/fail/retry on missing/lagged bundles and out-of-order journal entries.
- Add unit and BDD tests simulating partial sync, out-of-order arrival, and retry convergence.

## Evidence
- `uv run pytest`: 60 passed with 100.00% statement and branch coverage (718 statements, 202 branches, 0 missing).
- `uv run ruff check .`, `uv run ruff format --check .`, and `uv run mypy src tests` all pass with zero issues.
- Added BDD scenarios in `tests/features/multi_client_sync.feature` and `tests/test_bdd_sync.py` for partial sync (journal before bundle) and out-of-order arrival (`Step-2` before `Step-1`) with retry convergence, plus compaction & remote-helper unit tests in `tests/test_concurrency_stress.py`.

## Decisions
- `RemoteHelper.handle_fetch()` unbundles in multi-pass dependency order and verifies via `git cat-file -e` that every requested SHA exists locally; if any are missing, it prints a retryable `sync incomplete` error to `err_stream` and exits `1` from `run()` so Git aborts cleanly without mutating local tracking refs.
- `minor_compaction()` and `major_compaction()` catch `subprocess.CalledProcessError` on `git update-ref` and raise `CompactionError` before creating or retiring any bundles if a reconciled ref's objects haven't synced yet.
- Documented the sync-lag and partial-arrival guarantees in `README.md`.

## Open Fronts

## Next Actions
- [x] Design the exact try/fail/retry and out-of-order reconciliation rules in `README.md` / design notes.
- [x] Implement sync-lag resilience in `store.py` and `remote_helper.py` with 100% test coverage.
- [x] Add simulated cloud sync lag & out-of-order arrival scenarios to `tests/features/multi_client_sync.feature` and `tests/test_bdd_sync.py`.

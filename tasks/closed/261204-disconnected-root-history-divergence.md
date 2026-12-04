Filed as: 261204-disconnected-root-history-divergence
FKA:
AKA: colliding root commits; independent init push; old_oid None overwrite
Legacy index:

keywords: store, journal, hardening, active, correctness

Parent:
Depends on:
Blocks:
Blocked by:
Related: `261204-cloud-sync-lag-partial-order`, `261204-concurrent-push-race-and-stress`

# Preserve Divergent Ref When Disconnected Root Histories Collide

Fix `BundleStore.reconcile_refs()` so two independent root pushes (`old_oid=None`) to the same branch do not silently overwrite each other, instead preserving the second head as a `-diverged-` ref.

## Current Reality
- In `src/bundlestore/store.py:270`, `reconcile_refs()` computes:
  `is_initial = current_tip is None or entry.old_oid in (None, "", NULL_OID)`
- If Client A and Client B both initialize independent repositories (`old_oid=None`) and push to `refs/heads/main` before fetching from each other, Client B's entry has `entry.old_oid is None`, so `is_initial` evaluates to `True` even though `current_tip` is already set to Client A's commit.
- Client B silently overwrites `refs/heads/main`, stranding Client A's root commit.

## Desired Reality
- When `current_tip is None`, an initial push (`old_oid` in `(None, "", NULL_OID)`) sets `refs[entry.ref_name] = entry.new_oid`.
- When `current_tip is not None` and an entry arrives with `old_oid` in `(None, "", NULL_OID)` (and `new_oid != current_tip`), it is treated as a divergence and recorded at `refs/heads/<branch>-diverged-<client_id>-<new_oid[:8]>`.

## Gap Analysis
- Update the `is_initial` condition in `BundleStore.reconcile_refs()` so `current_tip is None` is required for an initial push to claim `entry.ref_name`.
- Verify ref deletion (`new_oid in ("", NULL_OID)`) still works as expected when `old_oid` matches `current_tip` (or check if force-delete with `old_oid=None` should still delete or require matching `old_oid`).
- Add unit test in `tests/test_store.py` and BDD scenario in `tests/features/multi_client_sync.feature` for two disconnected root histories colliding on `main`.

## Known Facts / Assumptions / Unknowns
- **Fact**: `handle_push()` in `src/bundlestore/remote_helper.py:186` records `old_oid=store.reconcile_refs().get(dst)` on deletion, so normal deletions already populate `old_oid`.
- **Fact**: `test_reconcile_refs_linear_and_divergence` in `tests/test_store.py` tests divergence from a shared base (`old_oid="aaaa"*10` vs `current_tip="bbbb"*10`), not from `old_oid=None`.

## Investigations
- Check all existing tests in `tests/test_store.py` and `tests/test_remote_helper.py` to ensure no test relies on `old_oid=None` overwriting an existing `current_tip`.

## Models / Forecasts / Risks
- **Risk**: Low; changing `is_initial` to `current_tip is None` directly aligns with the documented invariant that pushes never silently overwrite an existing tip.

## Transformations
- Update `BundleStore.reconcile_refs()` in `src/bundlestore/store.py`.
- Add unit and BDD tests for colliding independent root commits.

## Evidence
- `uv run pytest`: 53 passed with 100.00% statement and branch coverage (682 statements, 188 branches, 0 missing).
- Added unit test `test_reconcile_refs_colliding_disconnected_roots` in `tests/test_store.py` and BDD scenario `Colliding disconnected root histories on the same branch` in `tests/features/multi_client_sync.feature`.

## Decisions
- Changed `is_initial = current_tip is None` in `BundleStore.reconcile_refs()` so a push with `old_oid=None` only claims `entry.ref_name` when the ref does not yet exist; if `current_tip` is already set and `new_oid != current_tip`, it branches to `<ref>-diverged-<client_id>-<oid[:8]>`.

## Open Fronts

## Next Actions
- [x] Update `is_initial` in `src/bundlestore/store.py` (`reconcile_refs()`).
- [x] Add unit test in `tests/test_store.py` for colliding `old_oid=None` pushes.
- [x] Add BDD scenario for two independent repos pushing initial commits to `main`.

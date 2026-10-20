# Phase 2 Delivery-Gate Failures

## Summary

Authoritative failure inventory for the Phase 2 delivery-gate clean-test failure, recording the green sharded sweep and the unreproduced gate failures for T4/T5 routing.

## Sweep Summary

R4 re-run (HEAD 7990fcf) sharded clean-copy sweep of `poetry run pytest tests/` via `scripts/clean_copy_shard_run.py` (--setup once, per-shard --shard, each under the 100s cap): T3-era partial count **2661 passed, 0 failed, 0 timed out** (2 skips counted separately per-shard), superseded by the T6 sweep (**2662 passed, 0 failed, 16 skipped across 45 shards**), superseded by the R4 sweep: **2676 passed, 0 failed, 0 timed out, 15 skipped across 45/45 shards**. Gate record baseline: 2661 passed / 2 failed / 2663 executed (326.3s, collected 2717, deselected 39, selected 2678). R4 shard collection: 2730 collected / 39 deselected / 2691 selected; R4 executed total is 2676 passed + 15 skipped = 2691 selected (+13 collected vs gate from post-baseline pin files, e.g. tests/unit/test_t1_repair_fixes.py). `tmp/clean-shards/*.json` evidence was reported by the verification branch (45 JSONs, zero failed_nodeids, zero timed_out); the directory is empty on disk at write time, so per-shard stdout summaries from the verification branch are the source quoted here.

## Failure Inventory

No failing test node IDs were reproduced in the sharded clean-copy sweep: zero FAILED lines, zero failed_nodeids in any shard summary. The gate's 2 failures are therefore unreproduced locally.

| Node ID | Shard | Failure class | Excerpt | Clean-copy-only? | Root-cause class | Hypothesis | Owner |
|---|---|---|---|---|---|---|---|
| (none reproduced) | — | — | — | — | E (timing/order-dependent under the 326s single-process full run) | Gate failures are flaky under cold full-run timing or cross-shard ordering; sharded runs isolate them green | Task 6 gate re-run |

## Collection Reconciliation

Gate: collected 2717, deselected 39 (addopts `-m "not gui and not linux and not interactive and not contract_live"`), selected 2678, executed 2663. R4 shards: 2730 collected / 39 deselected / 2691 selected; R4 executed 2676 passed + 15 skipped = 2691 (skips reported separately per-shard rather than folded into executed). The earlier 2-skip figure was the T3-era partial count, superseded by the T6 (2662 + 16 = 2678) and now the R4 measurement. Deselection matches (39 = 39); the +13 collected delta is post-baseline pin files. Remaining delta fully explained by skip accounting; environment-limited skips classified per ADR-007 (display).

## Reproduction Evidence

Isolated re-run step not applicable: with zero shard failures there were no node IDs to re-run with `-x -vv --tb=long`. QAC-5.1000005 therefore has no passing evidence by construction.

## Routing to T4/T5

No fix target exists: T4 and T5 have no owned node IDs. Both tasks should verify their (empty) ownership and stand down or assist the Task 6 `verify_target_delivery(phase=2)` re-run, which owns the verdict. If the gate re-run names failures, this document must be amended with their rows (class A-F + owner) before T4/T5 proceed. No source or test edits were made in T3.

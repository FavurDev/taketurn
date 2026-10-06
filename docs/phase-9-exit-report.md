# Phase 9 Exit Report

## Summary

Phase 9 (Reference integrations and instrumentation authoring guidance) exit record: per-AC verdicts AC-1..AC-9 with evidence linkage, standing-directive confirmations, the honest gate record, and gaps carried to Phase 10.

**Version**: 1.0
**Date**: 2026-10-06
**Status**: Active

## Verdict Summary

| AC | Verdict | One-line evidence |
|---|---|---|
| AC-1 | VERIFIED | Transcript 7/7 rows PASS incl. auth_reject ok; matrix CT rows green |
| AC-2 | VERIFIED | Transcript list/call_ok/call_error ok on all 7 rows; IT-9.2.1 add(2,3)=5 |
| AC-3 | VERIFIED | Transcript disconnect+reap ok on all 7 rows; launcher reap check green |
| AC-4 | VERIFIED | Isolation scan empty over fixtures/ttic/; ST-9.1.1..ST-9.1.6 red-proof 8/8 |
| AC-5 | VERIFIED | Baseline profile labelled RECOMMENDED/NON-MANDATORY; IT-9.2.1 none-mode lists {echo,add} |
| AC-6 | VERIFIED | UT-9.2.6: 27/27 cited paths resolve; 7 language sections present |
| AC-7 | VERIFIED | Public-import + private-access audits pass over workflow_1..9; 34 passed |
| AC-8 | VERIFIED | workflow_9 exits 0, run_id=run_ef577e5f830a56ac listed by tt.runs and loadable |
| AC-9 | DEFERRED | Targeted 2-identity gauntlet not dispatched at step-19; TD-GP9-1 OPEN deferred; debt slice dispositioned |

## Per-AC Verdicts

### AC-1 (connect + authenticate + wrong-token rejection, all seven fixtures)
**Verdict**: VERIFIED
**Evidence**: visual-proof/phase-9/lifecycle-transcript.json rows csharp/cpp/python/typescript/java/go/rust all PASS with connect ok and auth_reject "rejected and terminated cleanly"; tests/contract/test_ttic_lifecycle_matrix.py CT-9.1.1/CT-9.1.2 and CT-9.2.1..CT-9.2.5 green; IT-9.1.1 wrong-token refusal with non-zero exit within 5 s.

### AC-2 (two tools listed and called, valid result + documented error)
**Verdict**: VERIFIED
**Evidence**: Transcript list "expected tools advertised", call_ok "tool returned expected output", call_error "received expected error code" on all 7 rows; IT-9.1.2 add with non-numeric argument returns -32602 and subsequent echo succeeds; IT-9.2.1 none-profile mode add(2,3) returns 5.

### AC-3 (clean disconnect, no orphan process, binding released)
**Verdict**: VERIFIED
**Evidence**: Transcript disconnect "disconnected cleanly" and reap "process reaped successfully" on all 7 rows; UT-9.1.8 reap-failure detection and UT-9.1.9 reap-on-exception green (commit 102faee, 15/15).

### AC-4 (no TakeTurn import, vendoring, or linkage in any fixture tree)
**Verdict**: VERIFIED
**Evidence**: tests/unit/test_isolation_scan.py ST-9.1.1..ST-9.1.6 8/8 green (commit d87f0c2): planted taketurn/ dir, byte-identical module copy, and escaping symlink each flagged by kind; real fixtures/ttic/ scan returns empty; ST-9.2.1 confirms empty after M2 fixture changes.

### AC-5 (baseline profile recommended-only and proven optional)
**Verdict**: VERIFIED
**Evidence**: docs/ttic/baseline-profile.md carries the NON-MANDATORY label (red-proof UT-9.2.4); IT-9.2.1 PASSED: TAKETURN_FIXTURE_PROFILE=none mode lists exactly {echo, add} and add(2,3) returns 5 with no error; IT-9.2.2/IT-9.2.3 PASSED fresh 2026-10-06 (commit 94f39c7).

### AC-6 (per-language authoring guide, every cited path resolves)
**Verdict**: VERIFIED
**Evidence**: tests/unit/test_ttic_guidance_docs.py 8/8 green (commit fa8be9e, docs commit 12657ad): UT-9.2.6 all 27/27 cited paths resolve; UT-9.2.7 all 7 language sections present; red-proof UT-9.2.2/9.2.3/9.2.4 fail on broken citation, missing language, missing NON-MANDATORY label.

### AC-7 (examples workflow_1..9 public-API-only)
**Verdict**: VERIFIED
**Evidence**: ST-9.3.1..ST-9.3.4 green fresh 2026-10-06 (commits 203e2b1/d840900): public-import and private-access audits pass over real examples/workflow_1..9, 34 passed exit 0; ST-9.3.5 scope guard flags synthetic private window.target imports and passes over src/taketurn/facades/.

### AC-8 (workflow_9 reference integration drives one fixture end to end)
**Verdict**: VERIFIED
**Evidence**: FT-9.3.1 green (commit d840900): examples/workflow_9_ttic_reference.py exits 0, prints run_id=<non-empty>, echo and add results, no fixture process left; IT-9.3.1 printed run id listed by tt.runs and loads; transcript workflow_9 exit_code=0 run_id=run_ef577e5f830a56ac; demo-carrier tests/unit/test_demo_carrier_phase9.py 5/5 exit 0.

### AC-9 (targeted 2-identity gauntlet re-verification + TD-GP8 slice disposition)
**Verdict**: DEFERRED
**Rationale**: The operator-dispatched targeted software_architect + release_engineer gauntlet (ADR-908, step-19) was not dispatched during Sprint 4, so no per-critic scores exist to record. Sprint 4 Task 4 was contingent and non-blocking: no HIGH gauntlet findings exist. Debt-slice disposition is complete: TD-GP8-5/6 CLOSED (commit 14c052f), TD-GP8-11 CLOSED (commit 688fe5f), TD-GP8-9/10/12/13/14 verify-closed vs d2c7a7f (commit d211f27), TD-GP8-1/2/3/4/7/8/15 recorded deferred to Phase 10 with rationale (commit b07f3b6); TD-GP9-1 OPEN deferred to next phase. AC-9 closes when the step-19 gauntlet runs and its findings are registered.

## Standing-Directive Confirmations

1. Demo/fixture windows never hang: CONFIRMED. Every fixture launch runs through the reaping launcher with bounded timeouts; transcript reap steps ok on all 7 rows; workflow_9 reaps on timeout and injected TakeTurnError (UT-9.3.3/UT-9.3.4); zero hangs observed in any Sprint 4 run.
2. Zero nested pytest: CONFIRMED. tools/capture_phase9_transcript.py contains no pytest import, subprocess, or shell invocation (UT-9.4.x source-scan green); tests/gate/nested_pytest_guard.py green; FT-9.4.1 invokes main() in-process.
3. Honest ENVIRONMENT_LIMITED verdicts: CONFIRMED. Transcript records engine-reported outcomes only (all 7 rows PASS because the engine reported 7 ok steps each); UT-9.1.4 proves absent toolchains report ENVIRONMENT_LIMITED naming the toolchain with zero launcher calls; the gate record reports HONEST-FAIL at repo level instead of a false green.

## Gate Record

Verdict: HONEST-FAIL at repo level; GREEN on the Sprint-4 surface. Source: docs/platform/phase-9-sprint-4-gate.md (commit 87b76d9). Full suite: 2320 passed / 38 failed / 12 skipped, exit 1; all 38 failures classified with names as pre-existing environmental (known GUI hang baseline tests/gui/test_visual_proof_artifacts.py, toolchain-LIMITED rows) or sibling-residue in files owned by other in-flight directives; zero Sprint-4-attributable. mypy --strict: 4 errors, all pre-existing in untouched src/taketurn/facades/window_facade.py. ruff check: 14 errors (13 repo-wide pre-existing baseline in non-Phase-9 files + E402 sys.path bootstrap). ruff format: 28 files would reformat, none Sprint-4. Artifact parse: visual-proof/phase-9/lifecycle-transcript.json parses, 7 rows all PASS, workflow_9 exit_code=0 run_id=run_ef577e5f830a56ac. poetry build: exit 0 (sdist + wheel). Nothing was xfailed, deselected, or laundered. This report records the gate as HONEST-FAIL, never as full-suite green.

## Gaps and Deferrals

1. AC-9 DEFERRED: targeted 2-identity gauntlet (software_architect + release_engineer) pending orchestrator step-19 dispatch; TD-GP9-1 OPEN deferred to next phase. No HIGH findings exist, so nothing is blocked.
2. Repo-level gate HONEST-FAIL: 38 pre-existing failures (environmental + sibling-residue, all named in the gate record) carry to their owning directives; Phase 10 owns the TD-GP8-1/2/3/4/7/8/15 deferrals, the CI/release follow-through (TD-GP8-15), and live Linux validation.
3. Accepted residuals carried: TD-607/608/609/610 (synthetic-only test-scope edges), ~11 pre-existing except-pass sites in listener.py outside the TD-GP8-6 blueprint, emitter _step_line per-verb branching, tests/regression TT-080 remainder recipe (real session + attach monkeypatch, concern f56ff569).

# Phase 6 Exit Report Inputs (Sprint 4 Task 5)

**Status**: INPUTS — gate fields pending Task 6
**Date**: 2026-10-02
**Milestone**: M4 — Real-Desktop Exit Proof (AC-8)

Traceable to registry://docs/phase-6-milestones.md.

## Per-AC Evidence Table (AC-1..AC-8)

| AC | Proved by | Status | Evidence |
|----|-----------|--------|----------|
| AC-1 | VC-1.1, VC-1.2, VC-1.3, VC-1.4 | PASS (Sprint 1 review) | tests/integration/test_sessions_facade.py |
| AC-2 | VC-1.5 | PASS (Sprint 1 review) | tests/unit/test_sequence_builder.py |
| AC-3 | VC-1.6 | PASS (Sprint 1 review) | ManualClock timing suites |
| AC-4 | VC-1.7, VC-2.7 | PASS (Sprint 1 + Sprint 2 reviews) | tests/integration/test_sequence_ac_suites.py; tests/unit/test_sequence_executor.py |
| AC-5 | VC-2.1, VC-2.2, VC-2.3, VC-2.4, VC-2.5, VC-2.6, VC-4.2 | PARTIAL — VC-2.1..VC-2.6 PASS (Sprint 2); VC-4.2 landed commit 6c9de22, desktop gate pending Task 6 | tests/integration/test_sequence_concurrency.py; tests/gui/test_sequence_real_desktop.py |
| AC-6 | VC-3.1, VC-3.2, VC-3.3, VC-3.4, VC-4.3 | PARTIAL — VC-3.1..VC-3.4 PASS (Sprint 3); VC-4.3 landed, desktop gate pending Task 6 | tests/integration/test_sequence_evidence.py; tests/gui/test_sequence_real_desktop.py |
| AC-7 | VC-3.5, VC-3.6, VC-3.7, VC-3.8, VC-3.9, VC-3.10 | PASS (Sprint 3 review); TD-403 CLOSED commit f2a8289 | tests/unit/test_sequence_recording.py; probes/spikes/reports/spike_a/a2_single_session.json |
| AC-8 | VC-4.1, VC-4.2, VC-4.3, VC-4.4, VC-4.5, VC-4.6 | PENDING Task 6 gate — VC-4.1/VC-4.3 landed; VC-4.2 landed commit 6c9de22; VC-4.4 landed commit d9bf126; VC-4.5/VC-4.6 pending | tests/gui/test_sequence_real_desktop.py; visual-proof/phase-6/manifest.json |

## VC-4.1..VC-4.6 Statuses

- VC-4.1: LANDED — mixed sequence 3/3 consecutive runs in tests/gui/test_sequence_real_desktop.py, desktop verification pending Task 6.
- VC-4.2: LANDED commit 6c9de22 — second-session concurrent scenario, desktop verification pending Task 6.
- VC-4.3: LANDED — per-run evidence dirs with operation-linked PNGs, honest video outcome, desktop verification pending Task 6.
- VC-4.4: LANDED commit d9bf126 — visual-proof/phase-6/manifest.json with per-run operation IDs and honest outcomes.
- VC-4.5: PENDING Task 6 — test_no_nested_pytest.py, test_demo_window_responsiveness.py, no window left open.
- VC-4.6: PENDING Task 6 — full suite 0 failures/no deselection, mypy --strict, scope guard, frozen manifest, poetry.lock.

## Spike A Cadence Re-run Decision Record

- Verdict file: probes/spikes/reports/spike_a/a2_single_session.json
- Verdict: NEGATIVE_RESULT
- Diagnostic: [TT-010] No window found matching selector title_contains='TakeTurn Fixture' (interactive desktop true).
- Decision: The conditional T4.4 desktop cadence re-run applies only to an ENVIRONMENT_LIMITED verdict and is therefore not triggered. The NEGATIVE_RESULT verdict stands and is recorded honestly with no laundered pass (C-13).
- Rationale: T4.4 trigger condition = verdict ENVIRONMENT_LIMITED. Actual verdict = NEGATIVE_RESULT. Condition false, re-run not triggered.

## Linux Note

- Status: ENVIRONMENT_LIMITED. No live Linux claim is made in this report.
- Re-run instructions: defer live Linux validation to Phase 10 on a native Linux host (X11/Wayland/Xvfb); re-run probes/linux/capture.py and the Linux suites there.

## TD Register State

- TD-603 (direct3d teardown crash): CLOSED by Task 1 commit e5ca449 with regression tests.
- TD-604 (full-suite teardown hang): CLOSED by Task 1 commit e5ca449 (bounded teardown).
- Knowingly carried OPEN: TD-521, TD-522, TD-523, TD-527, TD-404, TD-405, TD-406.

## Gate Inputs (Task 6 gate run 2026-10-02 — RED full suite, static guards green, honest per C-13)

- Suite count: FULL SUITE RED — prior branch run 1762 passed / 2 failed / 11 skipped / 0 deselected, 1775 collected, 305.47s single process. Failures: (1) tests/gui/test_phase6_visual_proof.py::test_live_visual_proof_generation_desktop — RuntimeError ENVIRONMENT_LIMITED WinSta0 unavailable under detached runner; (2) tests/gui/test_sequence_real_desktop.py::test_concurrent_independent_sessions_real_desktop — per-window isolation assert False (focus race) after 3 bounded attempts. This session's full-suite attempt collected 1775 items but was killed by the 300s runner cap at ~70% with zero FAILED lines emitted before the kill. No child pytest launched in any run.
- mypy --strict: 0 errors over 60 source files — verified this session (`poetry run mypy src/`, exit 0, "Success: no issues found in 60 source files").
- ruff check: clean — verified this session (`poetry run ruff check`, exit 0, "All checks passed!").
- ruff format --check: clean — verified this session (`poetry run ruff format --check`, exit 0, "278 files already formatted").
- Scope guard: GREEN — verified this session (tests/unit/test_sequence_scope_guards.py 35 passed within combined 40-passed run, exit 0).
- Frozen manifest vs 32d7937: scope-guard manifest test green this session (covered by the 35 scope-guard passes); no frozen-substrate edit made by this task.
- poetry.lock diff vs 32d7937: EMPTY — verified this session (`git diff 32d7937 -- poetry.lock`, exit 0, empty output).
- Directive tests: GREEN this session — tests/unit/test_no_nested_pytest.py 1 passed, tests/gui/test_demo_window_responsiveness.py 5 passed (combined 40 passed, exit 0); post-suite window check: no fixture/demo window left open (suite processes exited; demo carrier exited 0 bounded).
- Desktop-suite note: isolated retry of tests/gui/test_sequence_real_desktop.py passed 3 passed/2 skipped in 31.92s exit 0 after one earlier flake (run 3 entry-reset never observable) — transient fixture/focus state under detached runner, reported per C-13, not counted toward 3/3.
- Demo carrier: exit 0 bounded — verified this session (`poetry run python examples/workflow_6_sequence.py`, exit 0, status=completed all interactions, cleanup completed).
- Verdict: GATE RED on full suite (VC-4.6 NOT met); static/structural/directive/demo gates GREEN this session. No production code changed by this task.
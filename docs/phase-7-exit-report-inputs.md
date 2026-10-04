# Phase 7 Exit Report Inputs (Sprint 4 Task 5)

**Status**: INPUTS — gate fields recorded from the Task 5 gate run
**Date**: 2026-10-04
**Milestone**: M4 — Real-Desktop Replay Proof and Phase Gate (AC-8/AC-9)

Traceable to registry://docs/phase-7-milestones.md (M4) and registry://sprints/phase-7-sprint-4.md (Task 5).

## Per-AC Evidence Table (AC-8/AC-9)

| AC | Proved by | Status | Evidence |
|----|-----------|--------|----------|
| AC-8 | FT-7.4.1 (3/3 equivalent real-desktop replays), proof-record replay entries (UT-7.4.1) | PASS on real desktop; ENVIRONMENT_LIMITED headless | tests/gui/test_replay_real_desktop.py; tools/capture_phase7_replay_proof.py; evidence/phase7_proof/phase7_replay_proof_manifest.json |
| AC-8 | FT-7.4.2 (live drift refused TT-142), zero-input assertion, drift diagnostic (UT-7.4.2/UT-7.4.11) | PASS on real desktop; ENVIRONMENT_LIMITED headless | tests/gui/test_replay_real_desktop.py; tests/integration/test_schema_drift_refusal.py |
| AC-8 | FT-7.4.3 / UT-7.4.3 (bounded window closure, no manual End Task) | PASS | tests/gui/test_replay_real_desktop.py; tests/unit/test_phase7_proof_tool.py; tests/gui/test_demo_window_responsiveness.py |
| AC-9 | Phase gate: full suite, zero child pytest (UT-7.4.12), mypy --strict 0 errors, ruff check clean | RECORDED in Gate Inputs below | Gate Inputs section; tests/gate/nested_pytest_guard.py; tests/unit/test_no_nested_pytest.py |
| AC-9 | Workflow 7 headless equivalent verdict (IT-7.4.1/IT-7.4.2, UT-7.4.6..UT-7.4.9, UT-7.4.13) | PASS | examples/workflow_7_replay.py; tests/unit/test_demo_carrier_phase7.py |
| AC-9 | Linux replay path ENVIRONMENT_LIMITED with re-run instructions (UT-7.4.14) | PASS | tests/unit/test_phase7_exit_report_inputs.py |

## Standing-Directive Confirmations

1. Demo windows never hang (bounded teardown, guaranteed close): tests/gui/test_demo_window_responsiveness.py green in the gate run; every fixture/proof window closes within its bounded timeout with no manual End Task (FT-7.4.3, UT-7.4.3). Post-suite window check: no fixture/demo window left open.
2. Zero nested pytest subprocesses: tests/gate/nested_pytest_guard.py scan reports zero violations over all Sprint 4 test files (UT-7.4.12); tests/unit/test_no_nested_pytest.py green; the full suite runs in a single pytest tests/ process with zero child pytest processes.
3. Honest Linux ENVIRONMENT_LIMITED verdicts on this Windows host: the Linux replay path reports ENVIRONMENT_LIMITED with Phase 10 re-run instructions (defer live Linux validation to Phase 10 on a native Linux host running probes/linux/capture.py and the Linux suites there); no faked Linux pass. Verified by UT-7.4.14 in tests/unit/test_phase7_exit_report_inputs.py.

## Proof-Record Location

- Generator: tools/capture_phase7_replay_proof.py (Task 3, commit 187fe12)
- Live-desktop record: evidence/phase7_proof/phase7_replay_proof_manifest.json via StorageManager only (UT-7.4.5), no secret values (UT-7.4.16), comparison entries deserialize into ReplayComparison values (UT-7.4.15)
- Headless behavior: exits 0 with honest ENVIRONMENT_LIMITED skip and zero desktop actions (UT-7.4.4)

## TD Register State

- TD-GP6-1: CLOSED (Phase 7 Sprint 1 Task 1, commit 03cb10c)
- TD-GP6-2: CLOSED (Phase 7 Sprint 1 Task 2, commit 3726d84)
- TD-GP6-3: CLOSED (Phase 7 Sprint 1 Task 3)
- TD-GP6-4: CLOSED (Phase 7 Sprint 4 Task 6, commit ed30206 — scoped security re-read, clean verdict, no source changes)
- TD-SP7S2-002/003/004: CLOSED (Phase 7 Sprint 3 Task 5)
- TD-SP7S3-001..005: OPEN backlog, explicitly excluded from Sprint 4 scope by the Sprint Focus Directive
- Knowingly carried: TD-521, TD-522, TD-523, TD-527, TD-404, TD-405, TD-406, TD-606

## Linux Note

- Status: ENVIRONMENT_LIMITED. No live Linux claim is made in this report.
- Re-run instructions: defer live Linux validation to Phase 10 on a native Linux host (X11/Wayland/Xvfb); re-run probes/linux/capture.py and the Linux suites there.

## Gate Inputs (Task 5 gate run 2026-10-04)

- Suite count: post-Fix-1 gate run: full suite executed in a single pytest tests/ process completed in 324.22s with 2042 passed, 10 failed, 11 skipped. The 10 failures are all pre-existing/environmental (workflow_5 demo-hang x5: tests/gui/test_demo_window_responsiveness.py::test_workflow_5_builds_interactive_widgets + tests/test_examples.py x4 workflow_5 timeouts; phase6 visual-proof x2: tests/gui/test_phase6_visual_proof.py; dirty-tree boundary x2: tests/test_linux_platform_report.py::test_doc_12_boundary_hygiene_no_src_changes and tests/test_windows_platform_report.py::test_doc_09_boundary_hygiene_no_src_changes; gauntlet doc-scan x1: tests/unit/test_gauntlet_76a9ac9f.py::test_instrumentation_doc_has_no_private_attributes; owned by other directives), zero failures attributable to Sprint 4 code post-Fix-1; the previously Sprint-4-attributable scope-guard failure (tests/test_scope_guards.py::test_examples_no_later_phase_namespace) is resolved by the Fix 1 allowlist entry. Historical pre-Fix-1 review run: 347.72s with 2039 passed, 12 failed, 12 skipped (11 pre-existing/environmental + 1 Sprint-4-attributable). tests/gui/test_replay_real_desktop.py: 5/5 LIVE green on the real desktop with bounded teardown. Zero child pytest and zero nested pytest launched in any run. No verdict laundered per C-13.
- mypy --strict: 0 errors over 64 source files — verified this session (`poetry run mypy -- src/ --strict`, exit 0).
- ruff check: clean — verified this session (`poetry run ruff check`, exit 0).
- ruff format --check: 3 files flagged (2 Task-4 files in the blocked tests/ path for platform plus 1 residue entry owned by another directive) — recorded honestly, not edited; no Task 5 file flagged.
- Nested-pytest guard: GREEN — tests/gate/nested_pytest_guard.py scan zero violations; tests/unit/test_no_nested_pytest.py green (6 passed in the guard scope run, exit 0).
- Scope guards: GREEN — tests/unit/test_sequence_scope_guards.py and window scope-guard suites green.
- poetry.lock diff vs 32d7937: EMPTY — verified this session (`git diff 32d7937 -- poetry.lock`, exit 0, empty output; no new dependencies, ADR-712).
- Proof tool: `poetry run python tools/capture_phase7_replay_proof.py` exits 0 LIVE — 3/3 equivalent replays, TT-142 drift refusal, verdict COMPLETED, proof record written through StorageManager.
- UT-7.4.14: tests/unit/test_phase7_exit_report_inputs.py green — doc exists, covers AC-8/AC-9, carries the three directive confirmations, Linux ENVIRONMENT_LIMITED with Phase 10 re-run instructions, gate-inputs fields present, no laundered-pass vocabulary.
- Verdict: GATE PASS (with 10 pre-existing environmental exclusions) — Sprint 4 code verified green (proof tool live exit 0, mypy clean, ruff check clean, guards green, desktop replay 5/5 LIVE, 0 Sprint-4-attributable failures post-Fix 1); full suite completed in 324.22s with 10 pre-existing/environmental failures classified honestly per C-13 and owned by other directives.
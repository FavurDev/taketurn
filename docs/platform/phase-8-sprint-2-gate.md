# Phase 8 Sprint 2 Leave-It-Green Gate Record (Task 8)

Version: 1.0.0 | Date: 2026-10-05 | Status: CONDITIONAL PASS (suite red vs baseline; mypy + ruff-check + smoke green)

## Prerequisites

1. T1–T7 committed (1f13a08, 4adece8, 4f3cc3a, 6be1a62, f21b0a8, 6c50e91).
2. Poetry toolchain with `.venv`; Windows 11 host.
3. Baseline from Sprint 1 review: 2093 passed / 16 environmental failures.

## Gate Steps

1. Classified dirty tree: `M src/taketurn/regression/emitter.py`, `M tests/regression/test_emitter_lifecycle.py` (uncommitted, Sprint-2-scoped, owned by another directive — left untouched), `?? failure_evidence_ses_exc_04.json` (test residue — deleted).
2. Full suite: `poetry run pytest tests/` (no `-m`), 343s. Result: 18 failed, 2137 passed, 12 skipped, 0 deselected.
3. mypy: `poetry run mypy -- src/ --strict` → 0 errors, 69 files.
4. ruff: `poetry run ruff check .` → clean; `ruff format --check .` flagged 6 files → reformatted only Sprint-2-scoped `tests/regression/test_write_atomic_regression.py`; other 5 left untouched.
5. Stray artifact deleted: `failure_evidence_ses_exc_04.json` (repo root, `ses_exc_04` failure-evidence residue, 18 lines).
6. Smoke: `poetry run python tmp/smoke_t8.py` (imports `taketurn.regression`, checks `FailureSummary`/`FailureEvidenceRecorder` exports) → exit 0, ~1s bounded.

## Per-Failure Classification (18 total)

Pre-existing environmental / stale-boundary (14, not Sprint-2-attributable):

- tests/gui/test_demo_window_responsiveness.py::test_workflow_5_builds_interactive_widgets — headless desktop.
- tests/gui/test_phase6_visual_proof.py (2 tests) — live-desktop proof generation.
- tests/gui/test_replay_real_desktop.py::test_real_desktop_replay_3_of_3_equivalent — real desktop.
- tests/gui/test_sequence_real_desktop.py::test_mixed_sequence_real_desktop — real desktop.
- tests/test_examples.py (4 workflow_5 tests) — `examples/workflow_5_window.py` needs interactive desktop (30s timeout).
- tests/test_mcp_pin.py::test_env6_no_library_code_boundary — stale Phase-1 boundary (asserts minimal src/taketurn).
- tests/test_mcp_support_matrix.py::test_clean_workspace_no_src_taketurn_created — stale Phase-1 boundary.
- tests/test_ttic_v1_contract.py::test_doc_11_adr_013_boundary_clean — stale Phase-1 boundary.
- tests/test_ttic_v1_verification_cases.py::test_adr013_boundary_and_probe_isolation — stale Phase-1 boundary.
- tests/unit/test_gauntlet_76a9ac9f.py::test_instrumentation_doc_has_no_private_attributes — doc-drift, outside Sprint 2 surface.

Dirty-tree-induced (2, caused by uncommitted `emitter.py` modification, not T1–T7 commits):

- tests/test_linux_platform_report.py::test_doc_12_boundary_hygiene_no_src_changes.
- tests/test_windows_platform_report.py::test_doc_09_boundary_hygiene_no_src_changes.

Sprint-2-attributable (2, follow-up required):

- tests/unit/test_no_globals_audit.py — mutable module-level `_logger` in `src/taketurn/regression/__init__.py:44`.
- tests/unit/test_regression_expectations.py::test_regression_module_exports_and_isolation — asserts `FailureEvidenceRecorder` absent from exports; contradicts T1/T2 design (deliberate export).

## Revert Path

Gate commit reverts cleanly on its own (`git revert <gate-hash>` removes only the gate record + format fix). Full Sprint 2 rollback, reverse-chronological: gate commit → T7 6c50e91 → T6 f21b0a8 → T5 6be1a62 → T4 4f3cc3a → T3 4adece8 → T2 → T1 1f13a08. Uncommitted dirty files (`emitter.py`, `test_emitter_lifecycle.py`) are untouched by any revert; stash separately if needed.

## Rollback / Recovery

1. If the gate commit must be rolled back: `git revert <gate-hash>`.
2. If Sprint 2 must be rolled back: revert in the order above; re-run `poetry run pytest tests/regression/` after each revert.
3. Do not delete or commit the uncommitted `emitter.py` / `test_emitter_lifecycle.py` modifications — they belong to another directive.

# Phase 10 Sprint 1 Task 1 — R1 Triage Register

**Version**: 1.0
**Date**: 2026-10-08
**Status**: Active
**Authoritative runs**: 2026-10-08, Windows 11 host, `poetry run pytest`
**Template status**: clean markdown (no registry template applies to this register)

## Method

1. Full default run `poetry run pytest tests/ --tb line -q` was executed. It did not
   complete: killed at MAX_RUNTIME_EXCEEDED 300 s while hung in
   `examples/workflow_5_window.py` (TD-GP9-2 confirmed live). Partial output showed
   failures accumulating before the hang.
2. Scoped runs (data collection only, not masking — no code changed, nothing
   deselected from the record) covered every directory:
   - `tests/unit tests/regression`: 24 failed, 1678 passed
   - `tests/integration -k "not clean_venv and not cross_process and not catalog_cross"`: 144 passed
   - `tests/contract tests/functional tests/gui/test_marker_discipline.py tests/test_examples.py tests/test_scope_guards.py tests/test_full_suite_gate.py`: 7 genuine failures (+3 gate self-trigger artifacts of the `-k` flag, excluded from the count)
   - `tests/gui tests/linux`: 3 failed, 59 passed, 7 skipped
   - 30 Phase-1 boundary/probe root files: 4 failed, 346 passed, 4 skipped
   - `tests/test_examples_settle_hardening.py tests/gate tests/helpers`: 6 passed
3. Unrun in this triage (slow suites, deferred to Task 9's final run):
   16 integration items (`clean_venv`, `cross_process`, `catalog_cross`) and
   58 contract items (`toolchain`, `ttic_matrix`, `provider_equivalence`, `transcript`).

## Totals

- **Total classified failures: 38**
- **Defect: 31** (remediation disposition: fix in Task 3)
- **Environment: 7** (ENVIRONMENT_LIMITED with missing-capability citation)
- **Unclassified: 0**
- No convenience classification: every environment item names a concrete missing
  capability evidenced by timeout/desktop-gated output; every stale-assertion item
  is classified defect even where the fix is test-code-only.

## Run-level finding (not a test failure)

- RF-1 `ENVIRONMENT` — full default run hangs on `examples/workflow_5_window.py`
  and was killed at MAX_RUNTIME_EXCEEDED 300 s. Missing capability:
  interactive desktop event loop for the demo window (ENVIRONMENT_LIMITED:display).
  Maps to absorbed TD-GP9-2. Disposition: Task 4 marker-scoped exclusion.

## Defect register (31)

| # | Node id | Evidence (excerpt) | Suspected root-cause component | Disposition |
|---|---------|--------------------|-------------------------------|-------------|
| D-1 | tests/unit/test_gauntlet_76a9ac9f.py::test_instrumentation_doc_has_no_private_attributes | `'_ttic_listener' not in ...` docs contain private attr | docs instrumentation text vs test_docs guard | fix in Task 3 |
| D-2 | tests/unit/test_gauntlet_9d99f518_fix.py::test_6_arena_buttons_size_and_contrast | `assert None == '#FFB703'` | demos/taketurn_arena.py button styling | fix in Task 3 |
| D-3 | tests/unit/test_gauntlet_9d99f518_fix.py::test_10_arena_wins_at_10s_score_positive | `assert 'playing' == 'win'` | demos/taketurn_arena.py win condition | fix in Task 3 |
| D-4 | tests/unit/test_gauntlet_fix_arena.py::test_restart_resets_all_run_state | `assert 3 == 2` | demos/taketurn_arena.py restart reset | fix in Task 3 |
| D-5 | tests/unit/test_gauntlet_fix_arena.py::test_one_time_state_announcement_trigger | `assert 'playing' == 'game_over'` | demos/taketurn_arena.py state machine | fix in Task 3 |
| D-6 | tests/unit/test_gauntlet_fix_arena.py::test_end_state_overlay_drawn_on_canvas | `assert False` | demos/taketurn_arena.py overlay draw | fix in Task 3 |
| D-7 | tests/unit/test_gauntlet_fix_arena.py::test_control_legend_present_and_visible | `assert None is not None` | demos/taketurn_arena.py legend widget | fix in Task 3 |
| D-8 | tests/unit/test_lifecycle_spec.py::test_stdlib_only | `no imports allowed in constants module` | src/taketurn/regression/lifecycle_spec.py imports | fix in Task 3 |
| D-9 | tests/unit/test_no_globals_audit.py::test_no_mutable_module_level_state_in_src_taketurn | `Forbidden mutable module-level variable 'OpDescriptor' ... window/__init__.py:21` (+3 siblings) | src/taketurn/window/__init__.py public re-export aliases (TD-GP8-11 closure residue) | fix in Task 3 |
| D-10 | tests/unit/test_readme_verification.py::test_readme_referenced_relative_paths_exist | `Referenced paths do not exist: ['examples/workflow_9_arena.py']` | README.md stale path reference (or missing example file) | fix in Task 3 |
| D-11 | tests/unit/test_run_lifecycle_matrix.py::test_runner_lint_and_typing_cleanliness | `"LifecycleRow" has no attribute "name" [attr-defined]` tools/run_lifecycle_matrix.py:233 | tools/run_lifecycle_matrix.py vs LifecycleRow schema | fix in Task 3 |
| D-12 | tests/unit/test_sequence_scope_guards.py::TestFrozenSubstrateManifest::test_frozen_files_match_manifest | `frozen file changed: src/taketurn/window/__init__.py` hash mismatch | stale frozen hash manifest (test-code) after window/__init__ change | fix in Task 3 |
| D-13 | tests/unit/test_sequence_scope_guards.py::test_explicit_concurrency_timing_and_window_hashes_match_baseline | `Hash mismatch for src/taketurn/window/__init__.py` | stale baseline hash (test-code) | fix in Task 3 |
| D-14 | tests/unit/test_sequence_scope_guards.py::test_explicit_window_hashes_match_32d7937 | `Hash mismatch for src/taketurn/window/__init__.py` | stale baseline hash (test-code) | fix in Task 3 |
| D-15 | tests/unit/test_spike_b_page_server.py::test_page_server_serves_identical_body_modulo_ws_url | token diff `XemAyrrf3AOSohXf2tKzsA` vs `0O1AaHFoViPkHdnuujQqpQ` | probes/spikes/spike_b_page_server.py nondeterministic token in body | fix in Task 3 |
| D-16 | tests/unit/test_spike_b_page_server.py::test_html_contains_skip_link_and_main_landmark | `<h1> not inside main landmark` | spike_b page template landmark structure | fix in Task 3 |
| D-17 | tests/unit/test_spike_b_page_server_conditions.py::test_page_server_serves_identical_body_modulo_ws_url | token diff in served body | probes/spikes/spike_b_page_server.py (same as D-15) | fix in Task 3 |
| D-18 | tests/regression/test_generated_module_it.py::test_generated_module_direct_run_regression_passes | `SessionNotFoundError: [TT-080] Session 'ses_it811_pass_101' not found` | tests/regression generated-module session setup (TD-GP8-11 remainder recipe exists) | fix in Task 3 |
| D-19 | tests/regression/test_generated_module_it.py::test_generated_module_spawns_no_subprocess | `SessionNotFoundError: [TT-080] Session 'ses_it811_nosub_102' not found` | tests/regression (same as D-18) | fix in Task 3 |
| D-20 | tests/regression/test_generated_module_it.py::test_generated_module_import_isolation | `SessionNotFoundError: [TT-080] Session 'ses_it811_iso_103' not found` | tests/regression (same as D-18) | fix in Task 3 |
| D-21 | tests/regression/test_lifecycle_integration.py::test_headless_regression_pass_and_detach_create_mode | `SessionNotFoundError: [TT-080] Session 'ses_ac3_pass_create_01' not found` | tests/regression (same as D-18) | fix in Task 3 |
| D-22 | tests/regression/test_lifecycle_integration.py::test_headless_regression_pass_and_detach_attach_mode | `SessionNotFoundError: [TT-080] Session 'ses_ac3_pass_attach_02' not found` | tests/regression (same as D-18) | fix in Task 3 |
| D-23 | tests/regression/test_lifecycle_integration.py::test_failing_regression_writes_redacted_evidence_artifact | `SessionNotFoundError: [TT-080] Session 'ses_ac4_fail_01' not found` | tests/regression (same as D-18) | fix in Task 3 |
| D-24 | tests/regression/test_lifecycle_integration.py::test_failing_regression_preserves_run_package_immutability | `SessionNotFoundError: [TT-080] Session 'ses_ac4_immutable_02' not found` | tests/regression (same as D-18) | fix in Task 3 |
| D-25 | tests/test_examples.py::test_examples_mypy_strict_clean | `window_facade.py:130-132,158: str \| None vs str [arg-type, assignment]` | src/taketurn/facades/window_facade.py Optional narrowing | fix in Task 3 |
| D-26 | tests/test_examples.py::test_examples_ruff_check_and_format_clean | `Would reformat: examples/workflow_5_window.py` | examples/workflow_5_window.py formatting drift | fix in Task 3 |
| D-27 | tests/test_scope_guards.py::test_examples_no_later_phase_namespace | `workflow_9_ttic_reference.py:139-215 forbidden attribute 'instrument'/'runs'` | stale scope-guard allowlist vs Phase 9 public facade namespaces (test-code) | fix in Task 3 |
| D-28 | tests/test_mcp_pin.py::test_env6_no_library_code_boundary | `unexpected files under src/taketurn/` (full tree) | stale Phase-1 boundary assertion (test-code, superseded by architecture) | fix in Task 3 |
| D-29 | tests/test_mcp_support_matrix.py::test_clean_workspace_no_src_taketurn_created | `src/taketurn must contain only Phase 2 modules` | stale Phase-2 boundary assertion (test-code) | fix in Task 3 |
| D-30 | tests/test_ttic_v1_contract.py::test_doc_11_adr_013_boundary_clean | `ADR-013 boundary violated` (full tree) | stale ADR-013 boundary assertion (test-code) | fix in Task 3 |
| D-31 | tests/test_ttic_v1_verification_cases.py::test_adr013_boundary_and_probe_isolation | `ADR-013: src/taketurn must stay empty` | stale ADR-013 boundary assertion (test-code) | fix in Task 3 |

## Environment register (7)

| # | Node id | Evidence (excerpt) | Missing capability (honest citation) |
|---|---------|--------------------|--------------------------------------|
| E-1 | tests/test_examples.py::test_workflow_5_window_execution | `Script examples/workflow_5_window.py timed out after 30.0s` after `Window focus acquired: True` | ENVIRONMENT_LIMITED:display — interactive desktop event loop; demo window never reaches close headlessly |
| E-2 | tests/test_examples.py::test_workflow_5_output_contract | same 30 s timeout | ENVIRONMENT_LIMITED:display — same as E-1 |
| E-3 | tests/test_examples.py::test_workflow_5_exit_code_zero_and_clean_stderr | same 30 s timeout | ENVIRONMENT_LIMITED:display — same as E-1 |
| E-4 | tests/test_examples.py::test_workflow_5_bounded_window_lifecycle_regression | same 30 s timeout | ENVIRONMENT_LIMITED:display — same as E-1 |
| E-5 | tests/gui/test_demo_window_responsiveness.py::test_workflow_5_builds_interactive_widgets | `assert 'Primary Button Clicked' in 'Status: Validation Error - Input cannot be empty'` | ENVIRONMENT_LIMITED:display — real tkinter widget interaction requires an interactive desktop session |
| E-6 | tests/gui/test_phase6_visual_proof.py::test_live_visual_proof_generation_desktop | `[TT-014] Window '114959662' is unrenderable: minimized or not visible` at op_0009 | ENVIRONMENT_LIMITED:display — live visible-window capture; headless window is unrenderable |
| E-7 | tests/gui/test_phase6_visual_proof.py::test_manifest_operation_ids_live_parity_desktop | `TypeError: string indices must be integers, not 'str'` (downstream of unrenderable live capture) | ENVIRONMENT_LIMITED:display — same live-desktop precondition as E-6 |

## Cross-check against absorbed debt set

- TD-GP9-2 (default run hangs on interactive examples): confirmed live by RF-1 + E-1..E-4. Task 4 reclassification input.
- TD-GP9-3 / TD-GP8-4 (error tests assert construction/private state): no error-band test failed; Task 5 proceeds on register evidence of zero error-test failures.
- TD-GP9-4 (sprint-named regression files lack citations): D-18..D-24 files are the citation targets for Task 8.
- TD-606/607 (D3D teardown fake loop; determinism seam bypass): neither test failed — both pass in current form; Tasks 6 closes via strengthened regression tests.
- TD-608/609/610 (runner gate scope; ImportError allow; relative-import level): no failures; Task 7 closes via strengthened tests.
- TD-GP8-11 remainder (TT-080 in tests/regression): D-18..D-24 confirm the remainder is still live; remediation recipe on record.

## Measurement notes

- `tests/test_full_suite_gate.py` live-reconciliation tests failed only because this
  triage's own scoped runs used `-k` to exclude slow suites; the gate correctly
  flagged the flag. These 3 are measurement artifacts, not product failures, and
  are excluded from the 38-count.
- No new TD entries created: all 31 defects carry a Task 3 fix disposition with an
  identified component; the one pre-existing remainder (D-18..D-24) already has a
  TD entry and remediation recipe.

## Risks and discoveries for Tasks 3–9

1. Task 3 scope is large (31 defects) but clustered: arena game logic (D-2..D-7),
   stale guards/manifests (D-12..D-14, D-27..D-31), regression session setup
   (D-18..D-24), spike-B template (D-15..D-17). Severity order: D-25 (mypy gate),
   D-18..D-24 (regression core), D-9 (globals audit), then clusters.
2. Full default run cannot complete until Task 4 excludes the hanging workflow_5
   path — Task 9's final run depends on Task 4 landing first.
3. Slow suites (clean_venv, cross_process, catalog_cross, toolchain, ttic_matrix,
   provider_equivalence, transcript) were not executed in triage; Task 9 must run
   them or classify them.
4. D-9 and D-12..D-14 share a root cause area (window/__init__.py re-exports);
   fixing D-9 may require re-baselining D-12..D-14 manifests in the same commit.

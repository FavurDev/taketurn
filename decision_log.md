# Decision Log

## Fix 5 — 4x4 refactor baseline forensics and honest waivers (2026-10-16)

**Baseline revision:** `220a546^` = `8dc66dcb442783cdfa52be86db3b1cba27a9b1e8` (via `git rev-parse`).
**Method:** `git worktree` is banned by the execution sandbox, so the baseline was
materialized without checkout: every tracked `demos/2048game/**` file at `220a546^`
was extracted via `git show` into `tmp/fix5base/` (plus the untracked `spikes/`
helper dir, which the refactor did not touch), the suite ran there headlessly
(SDL dummy drivers), and the tree plus throwaway helpers were removed afterward.
The main working tree was never detached. Worktree-equivalent path:
`tmp/fix5base` (removed; removal confirmed — `tmp/` holds no fix5 artifacts).

**Counts:**
- Baseline `220a546^`: 47 failed, 350 passed, 2 skipped.
- HEAD (final): 38 failed, 381 passed, 2 skipped.
- Fixed between baseline and HEAD (10): `test_pyi_verify_integrity` (this task's
  `pyi_verify.py`), `test_forbidden_files_unchanged_shape`,
  `test_onefile_entry_path_uses_existing_entry`, and 7× `test_spec_validity_task2`
  (spec surface completed after the refactor).
- HEAD-only, zero refactor-introduced grid failures: 1 test
  (`test_no_mock_escalation_never_opens_window`, environmental — see waiver row).

**Fixes applied by this task:** created `demos/2048game/scripts/pyi_verify.py`
(stdlib-only, `verify_signature` returns False on missing/empty `.sig`);
sorted the import block of `demos/2048game/tests/conftest.py` (ruff I001 clean,
fixtures unchanged). No visual-proof artifact fabricated; no test
deleted/skipped/xfailed. No-touch paths (`pyproject.toml`,
`tests/test_legibility_task3.py`, `src/taketurn/**`, `taketurn-demo/**`,
`demos/2048game/src/game/**`) unmodified.

### Waiver table (one row per remaining HEAD failure)

Reason codes: A = cwd-relative path scan (suite run from repo root; test assumes
`demos/2048game` cwd — fails identically at both revisions); B = missing
visual-proof artifact requiring live pygame window + `tt.observe` capture
(fabrication forbidden); C = repo-wide ruff gate (1612 pre-existing errors
outside this task's scope); D = environmental contamination of shared dirty tree.

| test id | reason | why not headlessly fixable | pre-date evidence |
|---|---|---|---|
| demos/2048game/tests/test_achievements.py::test_no_pygame_import | A: `src/game/achievements.py` not found from repo root | Test hard-codes a cwd-relative path; fixing means editing the test, out of scope | in 220a546^ failure list |
| demos/2048game/tests/test_after_moves_capture.py::test_after_moves_png_exists_and_reads_700x800 | B: `visual-proof/after_moves.png` missing | Requires live GUI capture | in 220a546^ failure list |
| demos/2048game/tests/test_after_moves_capture.py::test_after_moves_pixels_differ_from_start | B: `visual-proof/after_moves.png` missing | Requires live GUI capture | in 220a546^ failure list |
| demos/2048game/tests/test_after_moves_capture.py::test_manifest_row_names_file_seed_keys_and_launch | B: `visual-proof/README.md` missing | Requires live GUI capture + manifest authoring | in 220a546^ failure list |
| demos/2048game/tests/test_board_task1.py::test_purity_no_pygame_systemrandom | A: `src/game/board.py` not found from repo root | Cwd-relative path; test edit out of scope | in 220a546^ failure list |
| demos/2048game/tests/test_feedback_fx.py::test_no_wallclock_reads_in_fx_suites | A: `tests/test_feedback_fx.py` not found from repo root | Cwd-relative path; test edit out of scope | in 220a546^ failure list |
| demos/2048game/tests/test_game_over.py::test_zero_asset_loads_in_rendering | A: `src/game/rendering.py` not found from repo root | Cwd-relative path; test edit out of scope | in 220a546^ failure list |
| demos/2048game/tests/test_gauntlet_ade70eee_docs.py::test_dotted_launch_in_both_manifests_no_wrong_short | B: `visual-proof/README.md` missing | Requires live GUI capture | in 220a546^ failure list |
| demos/2048game/tests/test_gauntlet_ade70eee_docs.py::test_every_png_named_once_canonical_no_planned_no_internals | B: `visual-proof/README.md` missing | Requires live GUI capture | in 220a546^ failure list |
| demos/2048game/tests/test_gauntlet_ade70eee_docs.py::test_single_canonical_manifest_legacy_pointer_root_link | B: `visual-proof/README.md` missing | Requires live GUI capture | in 220a546^ failure list |
| demos/2048game/tests/test_history.py::test_purity_no_pygame_import | A: `src/game/history.py` not found from repo root | Cwd-relative path; test edit out of scope | in 220a546^ failure list |
| demos/2048game/tests/test_history_task2.py::test_purity_no_pygame_import | A: red-phase pin on missing path | Cwd-relative path; test edit out of scope | in 220a546^ failure list |
| demos/2048game/tests/test_hud_band.py::test_no_wallclock_reads_in_fx_suites | A: `tests/test_feedback_fx.py` not found from repo root | Cwd-relative path; test edit out of scope | in 220a546^ failure list |
| demos/2048game/tests/test_legibility_task3.py::test_empty_peek_renders_label_never_dash | A: `src/game/rendering.py` not found from repo root | Cwd-relative path; file owned by parallel platform task | in 220a546^ failure list |
| demos/2048game/tests/test_legibility_task3.py::test_flash_numerals_high_contrast_ink | A: `src/game/rendering.py` not found from repo root | Cwd-relative path; file owned by parallel platform task | in 220a546^ failure list |
| demos/2048game/tests/test_legibility_task3.py::test_popup_enlarged_and_nudge_thickened | A: `src/game/rendering.py` not found from repo root | Cwd-relative path; file owned by parallel platform task | in 220a546^ failure list |
| demos/2048game/tests/test_legibility_task3.py::test_zero_asset_loads_scan | A: `src/game/rendering.py` not found from repo root | Cwd-relative path; file owned by parallel platform task | in 220a546^ failure list |
| demos/2048game/tests/test_phase_exit_gate_task6.py::test_gate_manifest_five_rows | B: `visual-proof/README.md` missing | Requires live GUI capture | in 220a546^ failure list |
| demos/2048game/tests/test_recapture_audit.py::test_dimension_read_all_repaired_files | B: `visual-proof/first_light.png` missing | Requires live GUI capture | in 220a546^ failure list |
| demos/2048game/tests/test_recapture_audit.py::test_dimension_read_rejects_wrong_dimensions | B: `visual-proof/merge_feedback.png` missing | Requires live GUI capture | in 220a546^ failure list |
| demos/2048game/tests/test_recapture_audit.py::test_dimension_read_repaired_png_is_700x800 | B: `visual-proof/first_light.png` missing | Requires live GUI capture | in 220a546^ failure list |
| demos/2048game/tests/test_recapture_audit.py::test_manifest_repaired_row_names_seed_and_keys | B: `visual-proof/README.md` missing | Requires live GUI capture | in 220a546^ failure list |
| demos/2048game/tests/test_recapture_audit.py::test_manifest_unchanged_row_untouched | B: `visual-proof/README.md` missing | Requires live GUI capture | in 220a546^ failure list |
| demos/2048game/tests/test_recapture_audit.py::test_no_mock_escalation_never_opens_window | D: stray `tmp/s6_frames_composite.png` from a parallel in-flight task trips the `tmp/*.png == []` assertion | Must not delete another agent's artifact or edit the test; test file untouched by 220a546 (`git diff --name-only` shows no change); passes in a clean tree | Test file identical at 220a546^ (not in refactor diff); failure is tree-contamination, not grid behavior |
| demos/2048game/tests/test_ruff_gate_fix1.py::test_ruff_check_exits_zero | C: repo-wide `ruff check` reports 1612 pre-existing errors | Whole-repo lint remediation out of scope | in 220a546^ failure list |
| demos/2048game/tests/test_score.py::test_no_pygame_reference | A: `src/game/score.py` not found from repo root | Cwd-relative path; test edit out of scope | in 220a546^ failure list |
| demos/2048game/tests/test_task4_captures_tmp.py::test_achievement_toast_names_unlock_at_700x800 | B: RED-phase `achievement_toast.png` not captured | Requires live GUI capture | in 220a546^ failure list |
| demos/2048game/tests/test_task4_captures_tmp.py::test_full_suite_reports_zero_failures | B: fortress green-rerun evidence missing | Meta-gate over the same waived artifacts | in 220a546^ failure list |
| demos/2048game/tests/test_task4_captures_tmp.py::test_game_over_veil_with_prompt_and_r_restart_at_700x800 | B: RED-phase `game_over.png` not captured | Requires live GUI capture | in 220a546^ failure list |
| demos/2048game/tests/test_task4_captures_tmp.py::test_import_scan_zero_pygame_in_six_core_modules | A: `src/game/board.py` not found from repo root | Cwd-relative path; test edit out of scope | in 220a546^ failure list |
| demos/2048game/tests/test_task4_captures_tmp.py::test_merge_feedback_flash_at_700x800 | B: RED-phase `merge_feedback.png` not captured | Requires live GUI capture | in 220a546^ failure list |
| demos/2048game/tests/test_task5_hardening.py::test_manifest_row_names_seed_and_keys | B: `visual-proof/README.md` missing | Requires live GUI capture | in 220a546^ failure list |
| demos/2048game/tests/test_task5_remediation_tmp.py::test_pending_rows_flipped_with_new_provenance | B: `visual-proof/README.md` missing | Requires live GUI capture | in 220a546^ failure list |
| demos/2048game/tests/test_task5_remediation_tmp.py::test_remediation_pngs_read_700x800 | B: `visual-proof/merge_feedback.png` missing | Requires live GUI capture | in 220a546^ failure list |
| demos/2048game/tests/test_task5_remediation_tmp.py::test_repaired_rows_verified_with_observation_id | B: `visual-proof/README.md` missing | Requires live GUI capture | in 220a546^ failure list |
| demos/2048game/tests/test_toast_overlay.py::test_asset_scan_zero_loads | A: `src/game/rendering.py` not found from repo root | Cwd-relative path; test edit out of scope | in 220a546^ failure list |
| demos/2048game/tests/test_toast_overlay.py::test_no_wallclock_reads_in_fx_suites | A: `tests/test_feedback_fx.py` not found from repo root | Cwd-relative path; test edit out of scope | in 220a546^ failure list |
| demos/2048game/tests/test_toast_relocation_task1.py::test_asset_scan_zero_loads | A: `src/game/rendering.py` not found from repo root | Cwd-relative path; test edit out of scope | in 220a546^ failure list |

**Final counts recorded:** passed=381 failed=38 skipped=2 (HEAD, `pytest demos/2048game/tests/ -q --tb=no`).
**Classification verdict:** 37/38 HEAD failures are set-members of the 220a546^
baseline (pre-existing); the 1 HEAD-only failure is environmental tree
contamination, not a grid regression (its test file is byte-identical across the
refactor). Zero refactor-introduced failures.

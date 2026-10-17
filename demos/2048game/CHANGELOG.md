# CHANGELOG — the2048

## [1.0.0] - 2026-10-10

### Added
- Per-OS onedir default plus onefile alongside bundles, frozen smoke evidence, CI cache plus warnings artifact, SBOM plus provenance records.

### Fixed
- TD-004 stale README-contract assertions remediated to 393 green.

### Breaking Changes
- Breaking changes: none.

### Migration
- Migration steps: no migration required; run documented install plus launch commands.

### Compatibility
- Compatibility matrix: Python 3.11 plus pygame 2.6.1 plus PyInstaller 6.20.0 on ubuntu plus windows plus macos.

## Phase 5 Sprint 1 — APPROVE (re-review, 2026-10-10)

- Verdict: APPROVE (sprint_has_passed_review=true). Build PASS (compileall + ruff F exit 0); tests 324/324 PASS; 6 code reviews PASS 0C/0H.
- T1 a586041: toast relocation — get_toast_rect to Rect(20,82,660,32), clear of board span, 3s fade preserved.
- T2 1812884: Play Again retry wire-or-remove via hit-test + reset_run path.
- T3 e4ea5d3: legibility styling (button fill, preview label, flash numerals), draw signatures unchanged.
- T4 a756f9c: visual-proof/after_moves.png 700x800 live-loop capture (seed 42 LEFT/UP/RIGHT, obs_000005) + README manifest row + capture tests.
- T5 a906570: hardening scans (tests/test_task5_hardening.py, 8 tests) — seeded determinism, zero-pygame-in-core, zero-asset-loads.
- Fix 1 d3173be: R-key contract reconciliation in tests/test_gauntlet_67fbb04a_round2.py — live-board R ignored (False, state unchanged per E-RETRY-02/E-INPUT-01), dead-board R resets (True, fresh run per E-RETRY-01); src/game/app.py untouched.
- Note: registry review doc sprints/phase-5-sprint-1-review.md retains the stale REJECT_WITH_FIXES text; approval recorded here and in sprints/phase-5-sprint-1.md.
- Scope guarantee: no src/**, tests/**, build, config, or asset (incl. visual-proof/after_moves.png) changes in this step; no builds/tests run.
- Review commit: 7d7df87 chore(sprint-review) Sprint 1 complete (APPROVE, M1 verification complete, no carryover fixes).
## Phase 5 Sprint 2 — APPROVE (re-review, 2026-10-10)

- Verdict: APPROVE (sprint_has_passed_review=true). Build PASS (compileall exit 0); tests 357/357 PASS exit 0 SDL dummy; 6/6 code reviews PASS 0C/0H.
- T1 slide matrix + seeded RNG default; T2 per-bug pins + R-restart pinned individually; T3 injected-clock FX (toast fade 0s/3.0s, flash age, no wall-clock).
- T4 five-row visual-proof/README.md manifest finalized; T5 audit + repair re-captures merge_feedback (seed 11, obs_000006) + achievement_toast (rng=7, obs_000008) at 700x800 live loop; T6 phase-exit fortress + zero-pygame-in-core + zero-asset scans.
- Manifest: 5/5 VERIFIED PENDING=0 confirmed in visual-proof/README.md; all 5 PNGs at 700x800.
- Fix 1 0100a93: tests/test_phase_exit_gate_task6.py lines 77-83 to all-VERIFIED (PENDING==0, VERIFIED==5, per-row .png, waiver removed); zero src/visual-proof changes.
- Scope guarantee: no src/**, tests/** (beyond Fix 1 gate), build, config, or asset (incl. visual-proof/*.png) changes in this step; no builds/tests run.
## Phase 5 Sprint 3 — APPROVE (close-out verification, 2026-10-10)

- Verdict: APPROVE (sprint_has_passed_review=true). Verification-only close-out; no product code changes. M1/M2 COMPLETE with phase-exit evidence.
- Fresh Task 1 gates: compileall exit 0; tests 357/357 PASS exit 0 SDL dummy seeded; zero-pygame-in-core 0 matches; zero-asset-load 0 loads; code review PASS reused; tree clean.
- Task 2: five-row visual-proof/README.md manifest 5/5 VERIFIED, all PNGs 700x800, no recaptures, no row edits.
- Task 3: M1/M2 status finalized to COMPLETE with fresh Sprint 3 evidence cited; zero debt into Phase 6 (TD-GP4-1/2/3 closed, OQ-SCOUT-003 closed).
- Commits: baseline 710352b (Sprint 2 APPROVED), 6894446 (Task 2 verification doc), 2baf51f (M1/M2 COMPLETE phase-exit record).
- Scope guarantee: ONLY CHANGELOG.md modified in this step; no src/**, tests/**, build, config, or asset (incl. visual-proof/*.png) changes; prior verification remains valid.
## Phase 6 Sprint 1 — APPROVE (re-review, 2026-10-10)

- Verdict: APPROVE (re-review). M1 CI workflow plus maintained spec COMPLETE; Sprint 2 bundle work unblocked.
- Fresh gate evidence: ruff check exit 0 (All checks passed); pytest 390 passed / 0 failed exit 0 serial; smoke subset 16/16 exit 0; compileall exit 0; spec py_compile exit 0; code review PASS 0C/0H/0M/2L; coverage TOTAL 88% informational per 90% ceiling.
- Landed: .github/workflows/ci.yml (47 lines — push+PR triggers, 3-OS matrix, pytest/ruff/smoke steps); favur2048.spec (109 lines — entry src/game/main.py, datas + hiddenimports, onedir/onefile branches).
- Fixes: Fix 1 ruff 126 to exit 0 (commit 174d12d) verified in tree; Fix 2 manifest alignment verified present in tree (390 green vs prior 380+7 RED).
- TD-GP1-2 CI share retired via landed workflow plus green local rehearsal; no bundle binary, no frozen launch, no core-logic edit (M2 scope honored).
- Note: registry review doc sprints/phase-6-sprint-1-review.md retains stale REJECT_WITH_FIXES text; approval recorded here, in sprints/phase-6-sprint-1.md, and in docs/phase-6-milestones.md (M1 COMPLETE).
- Scope guarantee: ONLY CHANGELOG.md modified in this step; no src/**, tests/**, build (.github/workflows/ci.yml, favur2048.spec), config, or asset (incl. visual-proof/*.png) changes; no builds/tests run.
## Phase 6 Sprint 2 — APPROVE (re-review, 2026-10-10)

- Verdict: APPROVE (re-review, sprint_has_passed_review=true). M2 per-OS bundles plus frozen smoke plus README verification COMPLETE; 12/12 M2 checks PASS.
- Fresh gate evidence: ruff check src exit 0; python -m compileall src exit 0; spec parse exit 0; pytest tests/ 393 passed / 0 failed exit 0 (coverage run TOTAL 88% informational per 90% ceiling); code reviews PASS 0C/0H (T1/T2/T4/T6 0C/0H/0M/5L, T3 0 findings, T5 0C/0H/0M/2L, TD-004 0C/0H/0M/1L).
- Landed: T1 e65ed77 onedir bundle + warnings pin; T2 ceb5420 onefile executable + warnings pin; T3 cb190a5 frozen smoke (obs_000009/010/011 + live obs_000012); T4 c6f8d72 README manual verification; T5 verify-only regression guard; T6 247a3e8 CI cache + warnings artifact.
- TD-004 RESOLVED (commit b9d2aa1, test-only): stale README-contract assertions forbidding src/game/main.py literal updated to permit entry literal; prior 391+2 stale RED remediated to 393/393 green.
- Scope guarantee: ONLY CHANGELOG.md modified in this step; no src/**, tests/**, build (favur2048.spec, requirements.txt), config, or asset (incl. visual-proof/*.png) changes; no builds/tests run (prior Step 5 verification remains valid).
## Phase 2 Sprint 1 — Instrumentation core read path + Phase 1 gauntlet debt retirement (APPROVE, 2026-10-17)

- Verdict: APPROVE (sprint_has_passed_review=true). Build PASS (exit 0); Demo Carrier tests/instrumentation 50 passed / 0 failed; code review PASS 0C/0H/3L; git diff 6e598b0 -- demos/2048game/src/game empty (game code unchanged).
- T1 0469721: DR-005 behavioural pin + mutation test in taketurn-demo/tests/spikes/test_common.py. Closes TD-GP1-1.
- T2 b0d3387: rewrite of taketurn-demo/docs/integration-guide.md (prerequisites, s2-s6 commands, SP-E failure guidance). Closes TD-GP1-2.
- T3 365550f: build_parser() extraction in spikes/s3_mcp_probe.py + spikes/s6_per_move_capture.py, plus tests/docs/test_integration_guide_commands.py.
- T4 3289756: demos/2048game/src/instrumentation package + core/errors.py frozen table of 8 error codes with to_envelope.
- T5 1e46a15: core/bound.py encode_bounded with 64 KiB result limit (raises RESULT_TOO_LARGE, never truncates); CoreError now subclasses Exception, frozen contract intact.
- T6 cc7dac2: core/model_port.py (read-only ModelPort) + core/schema.py (State schema, frozen key order), plus tests/instrumentation/conftest.py.
- T7 5198434: core/tools.py CoreTools read tools get_state, list_achievements, get_ready + 2 resources byte-equal to tool output (Demo Carrier).
- Debt: TD-GP1-1 and TD-GP1-2 closed.
- Known Issues (pre-existing, NOT caused by this sprint): 13 HighScoreError failures in the game suite; TypeError in test_s3_probe.py::test_missing_port_reaps_child plus a hang after that test.
- Scope guarantee: ONLY CHANGELOG.md modified in this step; no .py, tests, build, config, or asset changes; integration-guide.md untouched; no git add/commit.

## Phase 2 Sprint 2 — Instrumentation write path + dispatcher + hook carrier (APPROVE, 2026-10-17)

### Added
- T5-T6: ModelPort writes and setup tools, plus the invalid-input and invariant suites.
- T7-T9: dispatcher constants, emit_line, MainThreadDispatcher and the dispatcher suites.
- T10 ef97390: hook.install/HookHandle Demo Carrier, with the catch-all exception isolation restored.

### Fixed
- T1 b4210d0: s3_mcp_probe None-line TypeError and hang fix, with bounded waits.
- T2-T4: triage and remediation of TD-P2S1-2, TD-GP1-6 and TD-003 (E731).
- T11: Ruff drift cleanup for TD-P2S1-3.

### Changed
- Verdict: APPROVE (re-review cycle 2). tests/instrumentation 170 passed / 0 failed; demos/2048game/taketurn-demo/tests/spikes/test_s3_probe.py 40 passed, self-exits headless; Ruff check and format --check zero findings; code review 0 CRITICAL and 0 HIGH findings.
- Debt resolved: TD-003, TD-GP1-6, TD-P2S1-1, TD-P2S1-3. New debt: TD-P2S2-1 (Low, spike-only literal timeout).
- Scope guarantee: ONLY CHANGELOG.md modified in this step; no .py, tests, build, config, or asset changes; no git add/commit.

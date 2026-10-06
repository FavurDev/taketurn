# Phase 9 Sprint 4 — Task 5 Leave-It-Green Gate Record

Version: 1.0.0 | Date: 2026-10-06 | Status: HONEST-FAIL (Sprint-4 surface GREEN)

## 1. Commands and exit codes

| # | Command | Exit | Result |
|---|---------|------|--------|
| 1 | `poetry run pytest tests/` (plain, no filters) | 1 | 38 failed / 2320 passed / 12 skipped, 422.62s |
| 2 | `poetry run mypy -- src/ --strict` | 1 | 4 errors, all in src/taketurn/facades/window_facade.py (untouched, pre-existing) |
| 3 | `poetry run ruff check .` | 1 | 14 errors = 13 repo-wide pre-existing in non-Phase-9 files + E402 sys.path bootstrap |
| 4 | `poetry run ruff format --check .` | 1 | 28 files would reformat; none Sprint-4 (tools/capture_phase9_transcript.py + transcript tests clean) |
| 5 | Artifact parse visual-proof/phase-9/lifecycle-transcript.json | 0 | Parses; 7 rows all PASS; workflow_9 exit_code=0 run_id=run_ef577e5f830a56ac |

## 2. Honest classifications

- Sprint-4-attributable failures: ZERO. tools/capture_phase9_transcript.py, tests/unit/test_phase9_transcript_tool.py, tests/contract/test_phase9_transcript_real_engine.py all green; transcript artifact honest.
- Pre-existing environmental: known GUI hang baseline (tests/gui/test_visual_proof_artifacts.py), toolchain-LIMITED rows, 4 mypy window_facade.py, 13 ruff + E402, format drift in non-Sprint-4 files.
- Sibling residue: remaining full-suite failures in files owned by other in-flight directives; not Sprint-4.
- Never xfailed / deselected / laundered.

## 3. Gate verdict

HONEST-FAIL at repo level; GREEN on Sprint-4 surface. Task 6 exit report consumes this record as AC-9 evidence.

## 4. Revert path

- Gate record only: `git reset HEAD docs/platform/phase-9-sprint-4-gate.md` then delete file; re-run gate.
- Sprint-4 commits (only if Sprint-4-attributable failure found): `git revert 0fabad6 b07f3b6 52b5662`.
- Sibling residue left unstaged throughout; no source modifications made in Task 5.

# Phase 4 Sprint 2 Task 5 — Hardening Verification Evidence

- Date: 2026-10-10
- Status: HARDENED (verify-only; no product/test edits; no commit — Leave-It-Green hold)
- Deps: T3 commit 1ecdde7, T4 commit d3b9898 (both DONE)

## 1. Suite reruns (fixed seeds)

- `python -m pytest tests/test_toast_overlay.py tests/test_game_over.py tests/test_ghost_marker.py -q`: 17/17 passed, 0 failures.
- Wall-clock scan (`time.sleep|time.time|perf_counter|monotonic|clock`) over the 3 suites: 0 matches.

## 2. Capture robustness

- `visual-proof/merge_feedback.png`: 700x800, manifest row names input sequence.
- `visual-proof/achievement_toast.png`: 700x800, manifest row names input sequence.
- `visual-proof/game_over.png`: 700x800, manifest row names input sequence.
- `visual-proof/manifest.md`: one row per PNG with exact input sequence.

## 3. Lint gate

- `ruff check src/game/rendering.py src/game/app.py tests/test_toast_overlay.py tests/test_game_over.py tests/test_ghost_marker.py`: 0 violations.

## 4. Leave-It-Green

- Full suite `python -m pytest -q`: 259 passed + 1 failed (pre-existing `tests/test_task4_captures_tmp.py` asset-scan flagging reference lines in `test_feedback_fx.py:186` and `test_main_entry.py:113`; out of Task 5 scope, no platform edits to src/tests).
- Launch check `python -m game.main` smoke: loop OK.
- Revert discipline: throwaway helper deleted, working tree clean (`git status` clean), no commit made. Failure recorded here per contract.

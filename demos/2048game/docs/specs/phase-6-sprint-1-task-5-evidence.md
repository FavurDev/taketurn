# Phase 6 Sprint 1 Task 5 — Local CI Gate Rehearsal Evidence

Status: RED (rehearsal ran to record evidence; T3 guard RED BLOCKED not masked).
Host: Windows 11, Python 3.11 floor per ci.yml matrix. Env: SDL_VIDEODRIVER=dummy, SDL_AUDIODRIVER=dummy.
Toolchain pins: pytest==8.3.4, ruff==0.7.2, pytest-xdist==3.6.1.
Command set: exact copy of .github/workflows/ci.yml steps. Date: 2026-10-10.

## Commands + exit codes

| # | Command | Exit | Result |
|---|---------|------|--------|
| 1 | ruff check . | 1 | 126 errors (E402, F401, F841, E501, E722, etc.) |
| 2 | pytest -q -p no:cacheprovider (serial) | 1 | 7 failed, 380 passed |
| 3 | pytest -q -p no:cacheprovider -n auto (parallel) | 1 | 7 failed, 380 passed |
| 4 | pytest -q -p no:cacheprovider tests/test_headless_smoke.py tests/test_regression.py | 0 | 16 passed |
| 5 | Game entry check: python helper importing src.game.main, assert callable(main) + freeze_support present | 0 | main() callable, freeze_support path present |

Failing tests (serial+parallel identical): test_task2_feedback_tmp, test_task2_latches_tmp, test_app_pipeline and related fan-out/latch tests (7 total). Determinism note: serial and parallel counts identical — no order-dependence detected.

## Game entry confirmation

Run recipe per sprint DoD: `python -m game.main` (documented). Headless host: verified via main() import path (src/game/main.py) — entry reached through existing main() + multiprocessing.freeze_support() path. No real window opened on headless host; smoke contract entry confirmed.

## Scope honesty

No onedir/onefile bundle built. No frozen launch. No core-logic edit. No new asset. No bundle binary claimed.

## AC verdicts

- AC-1 (pytest+ruff+smoke exit 0): RED — ruff exit 1, serial exit 1, parallel exit 1; smoke subset exit 0.
- AC-2 (entry via main() path): GREEN — exit 0, main callable + freeze_support present.
- AC-3 (every command + exit code cited, no bundle claimed): GREEN — this record.

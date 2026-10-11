# Phase 6 Sprint 2 Task 3 — Frozen Smoke-Launch Evidence

- Phase: 6 / Sprint: 2 / Task: 3 (Demo Carrier)
- Build OS: Windows 11 (build 22631), AMD64
- Date: 2026-10-10
- Entry: src/game/main.py — main() + multiprocessing.freeze_support()
- Spec: favur2048.spec (entry src/game/main.py; BUNDLE_MODE onedir/onefile)

## Rebuild gate (existence check)

- Onedir build command: python tmp/pyi_build.py (throwaway helper invoking PyInstaller run(['favur2048.spec', '--noconfirm', '--clean']), BUNDLE_MODE unset = onedir default) — exit code 0, ~11s.
- Onefile build command: same helper with BUNDLE_MODE=onefile env — exit code 0, ~19s.
- Onedir path: dist/favur2048/favur2048.exe — PRESENT, size 5004390 bytes.
- Onefile path: dist/favur2048.exe — PRESENT, size 28551392 bytes (~28.5MB).
- Prior state this session: dist/ absent at start (gitignored clean checkout); both artifacts rebuilt on this Windows AMD64 host via favur2048.spec, onedir first per ADR-002.
- Warnings: build/favur2048/warn-favur2048.txt per spec scope notes (224 lines, 0 actionable); datas [] / hiddenimports unchanged.

## Onedir block

- Launch command: ./dist/favur2048/favur2048.exe via execute_structured_command(visual=true), bounded window lifetime.
- Observation ID: obs_000009 (window_observe action=screenshot, grid_enabled=true, 12x8 grid, 706x817 client).
- Observed window: title "Favur 2048", bounds 722x856; running game entry reached — Undo/Restart/Exit buttons, SCORE/BEST/NEXT band, board tiles (2 visible) per screenshot.
- Exit behavior: process exited exit code 1 after close; stderr single line `favur2048: display initialization failed: display Surface quit` (quit-path display release, E-DISP-01 shape; no Traceback).
- Artifact size: dist/favur2048/favur2048.exe 5004390 bytes.
- Status: SMOKE-LAUNCHED — AC-1 met (frozen onedir reaches running game entry with recorded observation_id).

## Onefile block

- Launch command: ./dist/favur2048.exe via execute_structured_command(visual=true), bounded window lifetime.
- Observation outcome: obs_000010 (window_observe action=screenshot, grid_enabled=true, 12x8 grid, 706x817 client); follow-up obs_000011 captured on Escape keypress.
- Observed window: title "Favur 2048"; running game entry reached through existing main()+freeze_support() path — same board chrome with tiles (2 visible) per screenshot. No new flags/wrappers.
- Exit behavior: Escape closed the game; process exited exit code 1; stderr single line `favur2048: display initialization failed: display Surface quit` (quit-path display release, E-DISP-01 shape; no Traceback).
- Artifact size: dist/favur2048.exe 28551392 bytes (~28.5MB).
- Status: SMOKE-LAUNCHED — AC-2 met (frozen onefile reaches running game entry via existing entry path).

## Display-failure block (E-DISP-01, headless contract evidence)

- Command: python tmp/disp_check.py (throwaway helper; forces App.run to raise pygame.error("No available video device") under stubbed pygame, invokes src/game/main.py main() — no real display, no new launch semantics).
- Exit code: 1 (non-zero, contract holds).
- Captured stderr single line: `favur2048: display initialization failed: No available video device`
- Line count: 1; product token prefix `favur2048:` present: True; traceback marker absent: True; pygame.display.quit calls: 1.
- Headless contract tests: tests/test_smoke_frozen_task3.py::test_display_failure_single_line_nonzero_exit PASSED (same assertions: status 1, exactly one line, favur2048: prefix, no Traceback, display release >= 1).

## Verification

- pytest tests/test_smoke_frozen_task3.py tests/test_main_entry.py -q --no-header → 11 passed, exit code 0 (3 smoke contract tests + 8 entry tests; re-run after rebuild + LOW-nit fixes).
- No edits to src/game/main.py, favur2048.spec, core modules, or visual-proof/ (evidence doc + tests LOW nits + throwaway tmp/ helpers only).

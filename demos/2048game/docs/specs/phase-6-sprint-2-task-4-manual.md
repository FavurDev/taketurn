# Operator Manual Verification — Phase 6 Sprint 2 Task 4
**Version**: 1.0
**Date**: 2026-10-10
**Status**: Active

## Decisions

### Command evidence table
**Value**: pip install -r requirements.txt=exit 0; ruff check .=exit 0; pytest -q=exit 0 393 passed; python -m src.game.main=startup green under dummy drivers; spike_slide_merge.py=exit 0; spike_slide_merge.py --seed 7=exit 0; spike_spawn_determinism.py=exit 0; spike_pyinstaller.py=exit 0; spike_pygame_window.py=exit 0
**Type**: string
**Usage**: Executed-command evidence for AC-6; each command run live against the final tree in this session

### Per-command detail
**Value**: pip install confirms pygame==2.6.1 plus PyInstaller==6.20.0 already satisfied; ruff reports All checks passed after Task 4 repaired 4 import-lint errors in scripts/pyi_onedir_build.py plus scripts/pyi_verify.py; pytest reports 393 passed in 14.35s; game entry imports clean and loops 30s with zero traceback under SDL dummy drivers; slide spike passes 28 cases default plus 28 cases seed 7; spawn spike passes twos=882 fours=118 plus 200-outcome replay; packaging spike passes bundle-built plus spec-pinned plus bundle-launched; window spike passes 700x800 plus dispatch plus burst plus tick60 plus screenshot plus teardown
**Type**: string
**Usage**: Detail behind each exit code in the evidence table

### PNG index audit
**Value**: 6 files present (trial_window.png, first_light.png, after_moves.png, merge_feedback.png, achievement_toast.png, game_over.png); visual-proof/README.md 6-row canonical table intact; visual-proof/manifest.md pointer intact; README table 6 rows intact; verdict PASS
**Type**: string
**Usage**: Manifest audit for AC manifest; trial_window.png re-captured byte-identical (8468 bytes) by the executed window spike

### Dependency record verdict
**Value**: requirements.txt is the single install source (pygame==2.6.1, PyInstaller==6.20.0); no pyproject.toml exists in this tree; executed pip install output matches both pins exactly; verdict MATCH
**Type**: string
**Usage**: Dependency-record audit; README prerequisite wording kept to requirements.txt only

### Manual drift fixed
**Value**: README.md CI and Packaging section rewritten to Phase-6 truth (ci.yml matrix plus favur2048.spec dual-format plus build and launch recipes); Scope Note deferral replaced; capture-count wording corrected to one historical plus five current in two places
**Type**: string
**Usage**: In-place manual repair record; 4 line replacements in README.md

### Packaging recipes verified
**Value**: onedir rebuilt via favur2048.spec exit 0 (dist/favur2048/favur2048.exe 5004390 bytes); onefile rebuilt via BUNDLE_MODE=onefile exit 0 (dist/favur2048.exe); warnings build/favur2048/warn-favur2048.txt 224 lines; per-OS venv recipes documented-only on this single-OS host, covered by CI matrix
**Type**: string
**Usage**: Per-OS packaging instruction verification; rebuilds also repaired collateral from the spike run

### Incident and repair
**Value**: Executing spikes/spike_pyinstaller.py regenerated favur2048.spec from the spike entry and wiped dist; Task 4 restored the spec byte-identical (3701 bytes) from session evidence and rebuilt both bundles; full suite plus ruff re-verified green after repair
**Type**: string
**Usage**: Honest record of verification-caused damage and its complete repair

# the2048

## Overview

Favur 2048 is a shipped 4×4 2048 game. Launch it from the repo root with `python -m src.game.main` to open the titled Favur 2048 window at 700x800. Slide tiles with the arrow keys, merge equal tiles, spawn a new tile after every board-changing move, build score with persistent high score, undo with U or Z, reach game over on a dead board, chase 10 achievements, and watch the spawn preview of the next tile.

The game ships with an opt-in instrumentation surface (an MCP server adapter and a TTIC bridge, both off by default) that exposes read and setup tools without moving tiles. See the [taketurn-demo README](taketurn-demo/README.md) for harness setup and clip scripts, the [instrumentation integration guide](taketurn-demo/docs/integration-guide.md) for enablement, the tool/resource catalog, frozen error codes, limits and timeouts, and Sub-suite commands, and [findings](taketurn-demo/docs/findings.md) for observed platform and instrumentation findings.

## Where to find things

- **Integrate your own app over MCP or TTIC**: [Integrate your own app](taketurn-demo/docs/integration-guide.md#integrate-your-own-app)
- **Reproduce a showcase clip**: [Reproduce a clip](taketurn-demo/docs/integration-guide.md#reproduce-a-clip) — [01](taketurn-demo/docs/integration-guide.md#clip-01), [02](taketurn-demo/docs/integration-guide.md#clip-02), [03](taketurn-demo/docs/integration-guide.md#clip-03), [04](taketurn-demo/docs/integration-guide.md#clip-04), [05](taketurn-demo/docs/integration-guide.md#clip-05), [06](taketurn-demo/docs/integration-guide.md#clip-06), [07](taketurn-demo/docs/integration-guide.md#clip-07), [08](taketurn-demo/docs/integration-guide.md#clip-08), [09](taketurn-demo/docs/integration-guide.md#clip-09), [10](taketurn-demo/docs/integration-guide.md#clip-10), [11](taketurn-demo/docs/integration-guide.md#clip-11), [12](taketurn-demo/docs/integration-guide.md#clip-12)
- **Commands not executed live**: [Not-executed register](taketurn-demo/docs/integration-guide.md#commands-not-executed-live)
- **Clip manifest**: [Clip manifest](taketurn-demo/clips/MANIFEST.md)
- **Harness README**: [taketurn-demo/README.md](taketurn-demo/README.md)

## Table of Contents

- [Overview](#overview)
- [Where to find things](#where-to-find-things)
- [Table of Contents](#table-of-contents)
- [Stack](#stack)
- [Prerequisites](#prerequisites)
- [How to Run the Game](#how-to-run-the-game)
- [How to Run the Spikes](#how-to-run-the-spikes)
- [Trial Screenshot](#trial-screenshot)
- [Troubleshooting](#troubleshooting)
- [Controls](#controls)
- [Rules](#rules)
- [Achievements](#achievements)
- [CI and Packaging](#ci-and-packaging)
- [Per-OS Setup](#per-os-setup)
- [Instrumentation setup (dev-only, not shipped)](#instrumentation-setup-dev-only-not-shipped)
- [Visual-Proof Manifest](#visual-proof-manifest)
- [Twist Commitment (Phase 1 Sprint 2 Task 3)](#twist-commitment-phase-1-sprint-2-task-3)
- [Scoring table](#scoring-table)
- [Rejected alternatives](#rejected-alternatives)
- [Invariant gate](#invariant-gate)
- [Provenance](#provenance)
- [License](#license)
- [Scope Note](#scope-note)
- [Twist Playable Rules](#twist-playable-rules)
- [High-Score Path and Corrupt-Save Recovery](#high-score-path-and-corrupt-save-recovery)

## Stack

- Python 3.11+ — spike runtime (stdlib-only model spikes; pygame spike needs an interpreter with display access).
- pygame 2.6.1 — pinned in `requirements.txt`; window spike requires pygame 2.x (`SKIP` exit 2 otherwise).
- PyInstaller 6.20.0 — pinned in `requirements.txt`; packaging spike driver spec check.

## Prerequisites

- Windows, macOS, or Linux with Python 3.11+ installed.
- Install pinned dependencies: `pip install -r requirements.txt` (provides pygame==2.6.1 and PyInstaller==6.20.0).
- A display server for the window spike; headless hosts take the documented `SKIP` exit 2 path.

## How to Run the Game

Run from the repo root:

```bash
python -m src.game.main
# Expected: titled window Favur 2048 at 700x800
```

## How to Run the Spikes

```bash
python spikes/spike_pygame_window.py
# Expected: PASS window 700x800 titled Favur 2048, PASS dispatch KEYDOWN up/down/left/right moves tiles, PASS burst 10-rapid FIFO order preserved, PASS pacing Clock.tick(60), PASS screenshot visual-proof/trial_window.png 700x800, ALL PASS window spike green (exit 0; exit 2 SKIP on headless)
```

```bash
python spikes/spike_slide_merge.py
# Expected: PASS left/right/up/down canonical rows, PASS edge-blocked holds, PASS no-op checkerboard unchanged, PASS all N cases (exit 0)
```

```bash
python spikes/spike_slide_merge.py --seed 7
# Expected: identical resolution plus PASS seed 7 identical resolution (exit 0)
```

```bash
python spikes/spike_spawn_determinism.py
# Expected: PASS distribution twos=~870-930 fours=~70-130, PASS replay identical sequence, PASS spawn spike complete (exit 0)
```

```bash
python spikes/spike_pyinstaller.py
# Expected: packaging driver green (exit 0) or spec-check SKIP exit 2 where the toolchain is unavailable
```

```bash
pytest -q --no-header -p no:cacheprovider
# Expected: all tests pass, zero failures
```

## Trial Screenshot

![Trial window 700x800](visual-proof/trial_window.png)

The window spike saves `visual-proof/trial_window.png` at 700x800. On headless hosts the spike exits 2 (`SKIP`) and the screenshot may be absent; the relative link above is kept regardless.

## Troubleshooting

- `SKIP: no display` (exit 2): the window spike found no display server. Run on a host with a display, or record the exit-2 SKIP as the expected headless result.
- `SKIP: pygame not installed` (exit 2): install pinned deps with `pip install -r requirements.txt` (pygame==2.6.1), then re-run.
- `SKIP: pygame 2.x required` (exit 2): the installed pygame major version is not 2; reinstall the pinned pygame==2.6.1.
- `favur2048: display initialization failed: <detail>` (exit 1): SDL display init failed; single-line stderr message, no traceback.
- Game-over restart recovery: on the game-over board press R or click Play Again on the veil (HUD restart click also works) to start a fresh run.
- Corrupt-save recovery: a missing, empty, or corrupt high-score file degrades to 0 with a stderr warning; the next save overwrites atomically.
- High-score path: the default high-score file is `~/.favur2048/highscore.txt` (see High-Score Path and Corrupt-Save Recovery below).

## Controls

| Key | Action |
|---|---|
| Arrow Up / Down / Left / Right | Slide tiles in that direction (board-changing moves spawn one tile) |
| U or Z | Undo last move (restores exact prior board and score; no-op when history is empty) |
| R | Restart the run, gated to the game-over board only (keyboard) |
| Escape | Quit (clean exit with display teardown) |
| HUD undo button click | Undo last move via mouse |
| HUD restart button click | Restart the run via mouse (unconditional, works on live and game-over boards) |
| HUD exit button click | Quit via mouse |
| Play Again veil click | Restart from the game-over veil via mouse click |

Expected: arrow KEYDOWN dispatches move the tiles; illegal keys print a console notice only; Escape requests quit.

## Rules

- Board is a 4×4 grid of integers (0 = empty) per SOW-REQ-001.
- Tiles slide maximally; equal tiles merge into the next power of two with at most one merge per tile per move (e.g. `[4,4,8,8,0]` left resolves to `[8,16,0,0,0]`, never `[16,0,0,0,0]`).
- After each board-changing move exactly one tile spawns: 2 at 90%, 4 at 10% (seeded 1000-spawn tolerance 870-930 twos / 70-130 fours) per SOW-REQ-002.
- Score increases by the value of each merged tile; high score persists in a single-integer text file (missing/empty/corrupt loads as 0, next save overwrites atomically) per SOW-REQ-003.
- Undo restores the exact prior board and score; undo with no prior state is a silent no-op per SOW-REQ-004.
- Game over only when no empty cell exists and no mergeable adjacent pair remains; a no-op move spawns nothing and changes no score.

## Achievements

Specified behaviour per SOW-REQ-005 (evaluated after each move via `evaluate(board, score, move_count)`; each unlocks once, never re-reported):

1. First Merge — merge any tile.
2. Score 500 — score reaches 500.
3. Tile 128 — a 128 tile exists.
4. Tile 512 — a 512 tile exists.
5. Tile 1024 — a 1024 tile exists.
6. Marathon 100 — 100 moves in one run.
7. Comeback — undo then merge within 3 moves.
8. Big Merge — single move delta reaches 64.
9. Full House — board has zero empty cells without game over.
10. Survivor — 20 consecutive board-changing moves without undo.

## CI and Packaging

```bash
pip install -r requirements.txt
# Expected: installs pygame==2.6.1 and PyInstaller==6.20.0
```

```bash
pytest -q --no-header -p no:cacheprovider
# Expected: all tests pass, zero failures
```

```bash
ruff check .
# Expected: 0 errors
```

Phase 6 ships CI plus packaging: `.github/workflows/ci.yml` (push plus pull-request trigger; pytest plus `ruff check` plus headless smoke on ubuntu-latest, windows-latest, macos-latest with Python 3.11) and `favur2048.spec` (onedir directory bundle as the default production format plus onefile executable alongside; entry `src/game/main.py`). Build onedir with `pyinstaller favur2048.spec`; build onefile with `BUNDLE_MODE=onefile pyinstaller favur2048.spec` (Windows PowerShell: `$env:BUNDLE_MODE='onefile'; pyinstaller favur2048.spec`). Launch `dist/favur2048/favur2048.exe` (onedir) or `dist/favur2048.exe` (onefile) on the build OS. The verified commands are `pip install -r requirements.txt`, `pytest -q --no-header -p no:cacheprovider`, and `ruff check .`.

### Release Versioning

Current release version: 1.0.0 (SemVer; annotated tag v1.0.0 maps to the release commit SHA).

Compatibility matrix: Python 3.11, pygame 2.6.1, PyInstaller 6.20.0 on ubuntu-latest, windows-latest, macos-latest. Compatibility is pinned per release and verified by CI.

### Rollback

One-command rollback restores the retained previous immutable versioned assets (previous release is never overwritten):

```bash
python scripts/rollback.py --to previous
# Expected: previous immutable versioned assets restored; launch `python -m src.game.main` to confirm recovery
```

### Artefact Verification

Verify published artefacts with the sha256 checksum manifest and the .sig signature sidecars:

```bash
sha256sum -c SHA256SUMS.txt
# Expected: all files OK against the sha256 checksum manifest
```

```bash
python scripts/verify_sig.py --manifest SHA256SUMS.txt --sig-suffix .sig
# Expected: every distributable has a valid .sig signature sidecar
```

## Per-OS Setup

Windows (PowerShell):

```powershell
py -3.11 -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pytest -q --no-header -p no:cacheprovider
python spikes/spike_pygame_window.py
# Expected: window PASS lines exit 0 on display host; exit 2 SKIP on headless
```

macOS (zsh):

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest -q --no-header -p no:cacheprovider
python spikes/spike_pygame_window.py
# Expected: window PASS lines exit 0 on display host; exit 2 SKIP on headless
```

Linux (bash):

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest -q --no-header -p no:cacheprovider
python spikes/spike_pygame_window.py
# Expected: window PASS lines exit 0 on display host; exit 2 SKIP on headless
```

Prerequisites per OS: Python 3.11+, pip, a display server for the window spike (headless hosts take the documented SKIP exit 2 path).

## Instrumentation setup (dev-only, not shipped)

To run the game with its opt-in MCP or TTIC instrumentation adapters, create the gitignored game-side venv (`.venv-spike`) from `demos/2048game` and install **both** `requirements.txt` (which provides `pygame`) and `requirements-instrumentation.txt` (which provides only the instrumentation adapter dependencies: `mcp`, `uvicorn`, `starlette`, `sse-starlette`, `python-multipart`, and `websockets`).

Run from `demos/2048game` (Windows PowerShell):

```powershell
cd demos/2048game
py -3.13 -m venv .venv-spike
.venv-spike/Scripts/python -m pip install -r requirements.txt
.venv-spike/Scripts/python -m pip install -r requirements-instrumentation.txt
```

Run from `demos/2048game` (POSIX):

```bash
cd demos/2048game
python3 -m venv .venv-spike
.venv-spike/bin/python -m pip install -r requirements.txt
.venv-spike/bin/python -m pip install -r requirements-instrumentation.txt
```

## Visual-Proof Manifest

Launch the game from `demos/2048game` with `python -m src.game.main`. Visual-proof PNG captures are stored under `visual-proof/`.

| File | Status |
|---|---|
| visual-proof/trial_window.png | Current |
| visual-proof/first_light.png | Current |
| visual-proof/after_moves.png | Current |
| visual-proof/merge_feedback.png | Current |
| visual-proof/achievement_toast.png | Current |
| visual-proof/game_over.png | Current |

Five captures are current plus the trial capture is historical (under `visual-proof/`).

## Twist Commitment (Phase 1 Sprint 2 Task 3)

**Committed twist:** `spawn preview`

Phase 2 `twist.py` will implement the committed identity string `spawn preview` verbatim.

## Scoring table

Scale 1 (weak) to 5 (strong) per criterion; total is the sum of four scores.
Commit rule: highest total wins; ties broken by preserves-core first, then consistent-tension.
Invariant gate: any candidate violating one-merge-per-tile or the 4×4 shape is rejected regardless of score.

| candidate | preserves-core | consistent-tension | unconventional-mechanic | distinct-identity | total | verdict |
|---|---|---|---|---|---|---|
| gravity wells | 2 | 4 | 4 | 4 | 14 | rejected — alters slide direction semantics, risks one-merge-per-tile |
| decaying tiles | 3 | 4 | 4 | 3 | 14 | rejected — adds tile-expiry pressure outside proven merge semantics |
| wildcard tile | 3 | 3 | 5 | 4 | 15 | rejected — changes merge matching rules, risks one-merge-per-tile |
| rotation toll | 4 | 3 | 3 | 3 | 13 | rejected — lowest total; adds move cost without enough identity |
| spawn preview | 5 | 4 | 3 | 4 | 16 | committed — top scorer, preserves proven semantics |

## Rejected alternatives

- **gravity wells** — scores: preserves-core 2, consistent-tension 4, unconventional-mechanic 4, distinct-identity 4, total 14. Rejected: pull direction risks violating one-merge-per-tile and canonical row resolution.
- **decaying tiles** — scores: preserves-core 3, consistent-tension 4, unconventional-mechanic 4, distinct-identity 3, total 14. Rejected: expiry removes tiles outside proven slide/merge semantics, lower total than committed winner.
- **wildcard tile** — scores: preserves-core 3, consistent-tension 3, unconventional-mechanic 5, distinct-identity 4, total 15. Rejected: flexible matching risks double-merge violations despite high unconventional score.
- **rotation toll** — scores: preserves-core 4, consistent-tension 3, unconventional-mechanic 3, distinct-identity 3, total 13. Rejected: lowest total with weakest tension and identity.

## Invariant gate

All candidates were gated against proven slide/merge semantics: one-merge-per-tile (canonical row [4,4,8,8,0] resolves to [8,16,0,0,0], never a double-merge) and 4×4 shape preserved. The committed `spawn preview` only previews the next spawn and preserves both invariants.

## Provenance

Scoring constrained by Task 1 proven slide/merge semantics (commit 1475692, canonical rows [2,2,4,0,0] to [4,4,0,0,0] and [4,4,8,8,0] to [8,16,0,0,0]) per ADR-005 model-before-twist ordering.

## License

MIT License — free to use, modify, and distribute. See [LICENSE](LICENSE) for the full text.

## Scope Note

Shipped product: six game core modules under `src/game/` — board, rules, score, history, achievements, twist — plus the shipped shell: rendering, app wiring, main entry point, HUD band, and overlays (toast, game-over veil, ghost marker), plus the `tests/` pytest suite including boundary plus regression coverage and six visual-proof PNGs under `visual-proof/` (one historical trial capture plus five current captures).

Packaging plus CI ship in Phase 6: per-OS builds plus PyInstaller artifacts plus the CI workflow exist per CI and Packaging above.

## Twist Playable Rules

The committed twist identity is `spawn preview`: a single next-spawn value-plus-position preview advanced after every board-changing move. Viewing the preview via peek never mutates the queue; undo rewinds preview plus board one step in lockstep; a full board or a non-changing move generates no preview and changes nothing. The twist preserves the 4×4 shape and one-merge-per-tile invariant.

## High-Score Path and Corrupt-Save Recovery

The default high-score file is `~/.favur2048/highscore.txt`, overridable per call (tests use tmp_path). A missing, empty, corrupt, garbage-text, float-text, negative-text, or undecodable-bytes file degrades to 0 with a stderr warning and never raises; the next save overwrites corrupt content atomically via temp-file-plus-rename with parent directory creation (mkdir).
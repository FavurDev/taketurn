# the2048

## Overview

Favur 2048 is a 4×4 2048 game. Launch it from `demos/2048game` with `python -m src.game.main` to open the titled Favur 2048 window at 700x800. Slide tiles with the arrow keys, merge equal tiles, spawn a new tile after every board-changing move, build score with persistent high score, undo with U or Z, reach game over on a dead board, chase 10 achievements, and watch the spawn preview of the next tile.

The game ships with an opt-in instrumentation surface (an MCP server adapter and a TTIC bridge, both off by default) that exposes read and setup tools without moving tiles. See the [taketurn-demo README](taketurn-demo/README.md) for harness setup and clip scripts, the [instrumentation integration guide](taketurn-demo/docs/integration-guide.md) for enablement, the tool/resource catalog, frozen error codes, limits and timeouts, and Sub-suite commands.

## Where to find things

- **Integrate your own app over MCP or TTIC**: [Integrate your own app](taketurn-demo/docs/integration-guide.md#integrate-your-own-app)
- **Reproduce a showcase clip**: [Reproduce a clip](taketurn-demo/docs/integration-guide.md#reproduce-a-clip) — [01](taketurn-demo/docs/integration-guide.md#clip-01), [02](taketurn-demo/docs/integration-guide.md#clip-02), [03](taketurn-demo/docs/integration-guide.md#clip-03), [04](taketurn-demo/docs/integration-guide.md#clip-04), [05](taketurn-demo/docs/integration-guide.md#clip-05), [06](taketurn-demo/docs/integration-guide.md#clip-06), [07](taketurn-demo/docs/integration-guide.md#clip-07), [08](taketurn-demo/docs/integration-guide.md#clip-08), [09](taketurn-demo/docs/integration-guide.md#clip-09), [10](taketurn-demo/docs/integration-guide.md#clip-10), [11](taketurn-demo/docs/integration-guide.md#clip-11), [12](taketurn-demo/docs/integration-guide.md#clip-12)
- **Commands not executed live**: [Not-executed register](taketurn-demo/docs/integration-guide.md#commands-not-executed-live)
- **Harness README**: [taketurn-demo/README.md](taketurn-demo/README.md)

## Prerequisites

- Windows, macOS, or Linux with Python 3.13 and a display.
- pygame 2.6.1: `pip install -r requirements.txt`.

## How to Run the Game

Run from `demos/2048game`:

```bash
python -m src.game.main
# Expected: titled window Favur 2048 at 700x800
```

## How to Run the Tests

```bash
python -m pytest tests -q
```

## Troubleshooting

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

- Board is a 4×4 grid of integers (0 = empty).
- Tiles slide maximally; equal tiles merge into the next power of two with at most one merge per tile per move (e.g. `[4,4,8,8]` left resolves to `[8,16,0,0]`, never `[16,0,0,0]`).
- After each board-changing move exactly one tile spawns: 2 at 90%, 4 at 10%.
- Score increases by the value of each merged tile; high score persists in a single-integer text file (missing/empty/corrupt loads as 0, next save overwrites atomically).
- Undo restores the exact prior board and score; undo with no prior state is a silent no-op.
- Game over only when no empty cell exists and no mergeable adjacent pair remains; a no-op move spawns nothing and changes no score.

## Achievements

Checked after each move (via `evaluate(board, score, move_count)`; each unlocks once, never re-reported):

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

## License

MIT License — free to use, modify, and distribute. See [LICENSE](LICENSE) for the full text.

## The Twist

The game's twist is a spawn preview: a single next-spawn value-plus-position preview advanced after every board-changing move. Viewing the preview via peek never mutates the queue; undo rewinds preview plus board one step in lockstep; a full board or a non-changing move generates no preview and changes nothing. The twist preserves the 4×4 shape and one-merge-per-tile invariant.

## High-Score Path and Corrupt-Save Recovery

The default high-score file is `~/.favur2048/highscore.txt`, overridable per call (tests use tmp_path). A missing, empty, corrupt, garbage-text, float-text, negative-text, or undecodable-bytes file degrades to 0 with a stderr warning and never raises; the next save overwrites corrupt content atomically via temp-file-plus-rename with parent directory creation (mkdir).
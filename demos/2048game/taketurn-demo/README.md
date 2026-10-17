# taketurn-demo — Phase 1 spike harness (throwaway)

This is the Phase 1 harness for the 2048 integration track. It holds TakeTurn
and the harness-side spike drivers. The game-side spike venv is separate and
must not contain taketurn. Spike code is throwaway and is removed in the
Phase 9 cleanup.

## Harness setup

```text
cd demos/2048game/taketurn-demo
poetry install
```

Note: `poetry run python -c "import taketurn"` must succeed here.

## Game-side venv (throwaway, gitignored)

```text
py -3.13 -m venv demos/2048game/.venv-spike
demos/2048game/.venv-spike/Scripts/python -m pip install -r demos/2048game/taketurn-demo/spikes/game_side/requirements-spike.txt
```

POSIX equivalent: `demos/2048game/.venv-spike/bin/python`.

Sprint 2: the game-side spike venv installs from `spikes/game_side/requirements-spike.txt`,
which references the frozen `demos/2048game/requirements.txt` (never edited) plus
`mcp==2.2.0` and `websockets>=13,<14` for the M2 instrumentation spikes.
Rebuild after any pin change by re-running the pip install line above.
Note: `import taketurn` must FAIL from this interpreter.

## Spike run commands

The s2 `--platform` flag accepts only `windows` or `linux`
(the s2 parser declares `choices=("windows", "linux")`).
Container runs use `--platform linux`.

```text
Spike 2 (black-box attach):
  Windows: poetry run python spikes/s2_blackbox_attach.py --platform windows --assert
  Linux:   poetry run python spikes/s2_blackbox_attach.py --platform linux --assert
Spike 3 (MCP loopback probe):
  poetry run python spikes/s3_mcp_probe.py --assert
Spike 4 (TTIC bridge probe):
  poetry run python spikes/s4_ttic_probe.py --assert
Spike 5 (recording probe):
  Windows: poetry run python -m spikes.s5_recording_probe --platform windows --assert
  Linux:   poetry run python -m spikes.s5_recording_probe --platform linux --assert
Spike 6 (per-move capture):
  poetry run python spikes/s6_per_move_capture.py --moves 1000 --assert --webp
```

## Tests

```text
poetry run pytest tests/
```

## Dependency-range notes

No ranges were adjusted.

## .venv-spike gitignore note

The `.venv-spike/` pattern in this project's `.gitignore` targets
`demos/2048game/taketurn-demo/.venv-spike/` only; git applies a `.gitignore`
solely to paths below its own directory, so the real sibling
`demos/2048game/.venv-spike/` may NOT be ignored from here. Verified with
`git check-ignore -v` (see task report). If uncovered, the gap is recorded
here for Task 7 — do NOT edit game-level ignore files (SOW-REQ-015).

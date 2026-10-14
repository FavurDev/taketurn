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

## Spike 2 run commands

```text
Windows: poetry run python spikes/s2_blackbox_attach.py --platform windows --assert
X11:     poetry run python spikes/s2_blackbox_attach.py --platform x11 --assert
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

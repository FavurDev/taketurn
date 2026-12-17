# taketurn-demo — 2048 harness and clip scripts

This package holds the TakeTurn harness for the 2048 demo game: the `harness/`
package (game lifecycle, port-line parsing, attach, instrument binding, bounded
teardown, and the shared script scaffold), the Sub-suite 4 and Sub-suite 5
tests, and the clip scripts under `scripts/`. The game-side interpreter is
separate and must not contain `taketurn`.

The full reference — enablement env names, tool/resource catalog, frozen error
codes, limits and timeouts, Sub-suite commands, and the harness and clip-script
commands — is the [integration guide](docs/integration-guide.md).

The Phase 1 spike modules under `spikes/` are throwaway and are removed in the
Phase 9 cleanup; their historical evidence stays in
[docs/discovery.md](docs/discovery.md).

## Harness setup

```text
cd demos/2048game/taketurn-demo
poetry install
```

Note: `poetry run python -c "import taketurn"` must succeed here.

## Game-side venv (separate, gitignored)

```text
py -3.13 -m venv demos/2048game/.venv-spike
demos/2048game/.venv-spike/Scripts/python -m pip install -r demos/2048game/taketurn-demo/spikes/game_side/requirements-spike.txt
```

POSIX equivalent: `demos/2048game/.venv-spike/bin/python`.

The game-side venv installs from `spikes/game_side/requirements-spike.txt`,
which references the frozen `demos/2048game/requirements.txt` (never edited)
plus `mcp==2.2.0` and `websockets>=13,<14`. Rebuild after any pin change by
re-running the pip install line above. Note: `import taketurn` must FAIL from
this interpreter.

## Tests

```text
poetry run pytest tests/
```

Sub-suite 5 (harness tests, including the live `gui`-marked tests):

```text
poetry run pytest tests/harness
```

Sub-suite 4 (protocol conformance over the live adapters):

```text
poetry run pytest tests/conformance/test_subsuite4_mcp.py tests/conformance/test_subsuite4_ttic.py -m contract_live -v
```

## Clip scripts

```text
poetry run python -m scripts.clip_01_blackbox --platform windows
poetry run python -m scripts.clip_02_ttic_setup --platform windows
poetry run python -m scripts.clip_03_mcp_setup --platform windows
poetry run python -m scripts.clip_07_package_tour --platform windows
```

Clips 04, 05, 06 and 10 are planned for Sprint 3. See the
[integration guide](docs/integration-guide.md) for the POSIX and PowerShell
forms of every command, the script flags, and the harness idiom.

## Dependency-range notes

No ranges were adjusted.

## .venv-spike gitignore note

The `.venv-spike/` pattern in this project's `.gitignore` targets
`demos/2048game/taketurn-demo/.venv-spike/` only; git applies a `.gitignore`
solely to paths below its own directory, so the real sibling
`demos/2048game/.venv-spike/` may NOT be ignored from here. Verified with
`git check-ignore -v` (see task report). If uncovered, the gap is recorded
here for Task 7 — do NOT edit game-level ignore files (SOW-REQ-015).

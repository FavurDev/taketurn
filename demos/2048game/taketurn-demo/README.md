# taketurn-demo — 2048 harness and clip scripts

Status: Phase 6 in progress (Phases 1–4 complete; Phase 5 complete).

This package holds the TakeTurn harness for the 2048 demo game: the `harness/`
package (game lifecycle, port-line parsing, attach, instrument binding, bounded
teardown, process containment, secret scanner, throwaway builds, regression
re-pointing, payload comparison, and the shared script scaffold), the Sub-suite
4, Sub-suite 5, and Sub-suite 6 tests, and the 12 clip scripts under `scripts/`.
The game-side interpreter is separate and must not contain `taketurn`.

## Related documentation

- [Autoplayer replays](autoplayer/replays/README.md) — committed autoplayer replay artifacts and playback notes.
- [Integration guide](docs/integration-guide.md) — full reference for enablement
  env vars, MCP tool JSON schemas, frozen error codes, public harness API, and
  per-clip commands
- [Findings](docs/findings.md) — observed platform and instrumentation findings
- [Regression patches](regressions/README.md) — throwaway patches (`patch-1`,
  `patch-2`, `patch-3`) for Sub-suite 6 and clips 08–09
- [Generated regression edits log](tests/generated/EDITS.md) — re-pointing audit
  log and E1–E4 edit definitions
- [Linux X11 route probe record](docs/evidence/phase-5-linux/linux-route-record.md) —
  ordered Linux X11 route probe verdict
- [2048 game README](../README.md) — game rules, build, and runtime overview
- [TakeTurn repository README](../../../README.md) — top-level project overview
- [TakeTurn docs index](../../../docs/index.md) — library architecture and guides

## Harness setup

From the repository root, change into `demos/2048game/taketurn-demo` (where this
package's `pyproject.toml` lives) and install the harness dependencies:

```bash
cd demos/2048game/taketurn-demo
poetry install
poetry run python -c "import taketurn"
```

Run `poetry run python -c "import taketurn"` from `demos/2048game/taketurn-demo`
to confirm the harness environment imports `taketurn`.

## Game-side venv (separate, gitignored)

Create the game-side virtual environment from `demos/2048game` and install
**both** `requirements.txt` (which provides `pygame`) and
`requirements-instrumentation.txt` (which holds only the instrumentation adapter
dependencies: `mcp`, `uvicorn`, `starlette`, `sse-starlette`, `python-multipart`,
and `websockets`).

Windows (PowerShell), run from `demos/2048game`:

```powershell
cd demos/2048game
py -3.13 -m venv .venv-spike
.venv-spike/Scripts/python -m pip install -r requirements.txt
.venv-spike/Scripts/python -m pip install -r requirements-instrumentation.txt
```

POSIX (bash/zsh), run from `demos/2048game`:

```bash
cd demos/2048game
python3 -m venv .venv-spike
.venv-spike/bin/python -m pip install -r requirements.txt
.venv-spike/bin/python -m pip install -r requirements-instrumentation.txt
```

The harness (`harness/config.py`) resolves the game interpreter in order:
1. Explicit `FAVUR2048_GAME_PYTHON` environment variable.
2. `demos/2048game/.venv-spike/Scripts/python.exe` (Windows) or
   `demos/2048game/.venv-spike/bin/python` (POSIX).

No other fallback exists. Note: `import taketurn` must fail from the game-side
interpreter.

## Tests

Headless harness and doc-command tests:

```text
poetry run pytest tests/harness tests/docs
```

Sub-suite 5 (harness tests including live `gui`-marked tests):

```text
poetry run pytest tests/harness -o addopts="" -q
```

Sub-suite 4 (protocol conformance over the live adapters):

```text
poetry run pytest tests/conformance/test_subsuite4_mcp.py tests/conformance/test_subsuite4_ttic.py -m contract_live -v
```

Sub-suite 6 (shipped-vs-patch regression matrix):

```text
poetry run python -m scripts.subsuite6 --platform windows
```

## Clip scripts

All 12 shipped clip scripts (use `--platform linux` on Linux X11, or omit
`--platform` for host auto-detection):

```text
poetry run python -m scripts.clip_01_blackbox --platform windows
poetry run python -m scripts.clip_02_ttic_setup --platform windows
poetry run python -m scripts.clip_03_mcp_setup --platform windows
poetry run python -m scripts.clip_04_achievement --platform windows
poetry run python -m scripts.clip_05_twist --platform windows
poetry run python -m scripts.clip_06_undo_gameover --platform windows
poetry run python -m scripts.clip_07_package_tour --platform windows
poetry run python -m scripts.clip_08_regression --platform windows
poetry run python -m scripts.clip_09_replay_drift --platform windows
poetry run python -m scripts.clip_10_concurrency --platform windows
poetry run python -m scripts.clip_11_autoplayer --platform windows --seed 7
poetry run python -m scripts.clip_12_head_to_head --platform windows --seed 7
```

See the [integration guide](docs/integration-guide.md) for the POSIX and
PowerShell forms of every command, `--force-failure`, and the harness idiom.

## Secret scan

Run the Phase 4 secret scanner from `demos/2048game/taketurn-demo`:

```bash
poetry run python -m harness.secret_scan --phase4
```

`--phase4` scans the five `DEFAULT_ROOTS` defined in `harness/secret_scan.py`
(relative to `demos/2048game/taketurn-demo`), alongside any explicit `--root`
paths passed on the command line:

- `.taketurn/runs`
- `.taketurn/harness-records`
- `.taketurn/clip10-*`
- `docs/evidence/phase-4-*`
- `docs/img`

The scanner exits `0` only when its in-run positive control is detected
(`control_detected: true`) and zero real secret hits are found.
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

Windows (PowerShell):

```powershell
cd demos/2048game/taketurn-demo
poetry install
poetry run python -c "import taketurn"
# NOT_EXECUTED: one-time harness dependency install via poetry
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
# NOT_EXECUTED: one-time game-side venv creation and pip install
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

## Task-oriented entry points

- **Reproduce a showcase clip (01–12)**: jump to [Reproduce a clip](docs/integration-guide.md#reproduce-a-clip) or pick a clip from the table below.
- **Instrument your own application over MCP or TTIC**: follow [Integrate your own app](docs/integration-guide.md#integrate-your-own-app).
- **Check which doc commands are not executed live**: see [Commands not executed live](docs/integration-guide.md#commands-not-executed-live) (`# EXPECTED_EXIT:` and `# NOT_EXECUTED:` markers apply to PowerShell command blocks; executable clip blocks live in the integration guide).
- **Inspect committed clip cuts and run metadata**: see the [Clip manifest](clips/MANIFEST.md) and [Findings](docs/findings.md).

## Reproduce every clip

Each row links directly to the per-clip reproduction section in the
[integration guide](docs/integration-guide.md#reproduce-a-clip) (use `--platform linux`
on Linux X11, or omit `--platform` for host auto-detection):

| Clip | Title | Guide section | Script |
| --- | --- | --- | --- |
| 01 | Uninstrumented black-box play | [Clip 01](docs/integration-guide.md#clip-01) | `scripts.clip_01_blackbox` |
| 02 | TTIC seeded setup | [Clip 02](docs/integration-guide.md#clip-02) | `scripts.clip_02_ttic_setup` |
| 03 | MCP seeded setup | [Clip 03](docs/integration-guide.md#clip-03) | `scripts.clip_03_mcp_setup` |
| 04 | Achievement unlock | [Clip 04](docs/integration-guide.md#clip-04) | `scripts.clip_04_achievement` |
| 05 | Twist in action | [Clip 05](docs/integration-guide.md#clip-05) | `scripts.clip_05_twist` |
| 06 | Undo and game-over | [Clip 06](docs/integration-guide.md#clip-06) | `scripts.clip_06_undo_gameover` |
| 07 | Run-package tour | [Clip 07](docs/integration-guide.md#clip-07) | `scripts.clip_07_package_tour` |
| 08 | Green-then-red double-merge regression | [Clip 08](docs/integration-guide.md#clip-08) | `scripts.clip_08_regression` |
| 09 | Replay pass-then-drift | [Clip 09](docs/integration-guide.md#clip-09) | `scripts.clip_09_replay_drift` |
| 10 | Concurrency and safe cleanup | [Clip 10](docs/integration-guide.md#clip-10) | `scripts.clip_10_concurrency` |
| 11 | Seeded expectimax autoplayer game and replay | [Clip 11](docs/integration-guide.md#clip-11) | `scripts.clip_11_autoplayer --seed 7` |
| 12 | Expectimax vs baseline head-to-head | [Clip 12](docs/integration-guide.md#clip-12) | `scripts.clip_12_head_to_head --seed 7` |

See the [integration guide](docs/integration-guide.md) for the POSIX and
PowerShell forms of every command, `--force-failure`, and the harness idiom.

## Secret scan

Run the Phase 4 secret scanner from `demos/2048game/taketurn-demo`:

```bash
poetry run python -m harness.secret_scan --phase4
```

Windows (PowerShell):

```powershell
poetry run python -m harness.secret_scan --phase4
# EXPECTED_EXIT: 0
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
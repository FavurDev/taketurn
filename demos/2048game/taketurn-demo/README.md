# taketurn-demo — 2048 harness and clip scripts

This package holds the TakeTurn harness for the 2048 demo game: the `harness/`
package (game lifecycle, port-line parsing, attach, instrument binding, bounded
teardown, process containment, secret scanner, and the shared script scaffold),
the Sub-suite 4 and Sub-suite 5 tests, and the 8 clip scripts under `scripts/`.
The game-side interpreter is separate and must not contain `taketurn`.

## Related documentation

- [Integration guide](docs/integration-guide.md) — full reference for enablement
  env vars, MCP tool JSON schemas, frozen error codes, public harness API, and
  per-clip commands
- [Findings](docs/findings.md) — observed platform and instrumentation findings
- [2048 game README](../README.md) — game rules, build, and runtime overview
- [TakeTurn repository README](../../../README.md) — top-level project overview
- [TakeTurn docs index](../../../docs/index.md) — library architecture and guides

## Harness setup

```text
cd demos/2048game/taketurn-demo
poetry install
```

Verify that `poetry run python -c "import taketurn"` succeeds from this directory.

## Game-side venv (separate, gitignored)

```text
py -3.13 -m venv demos/2048game/.venv-spike
demos/2048game/.venv-spike/Scripts/python -m pip install -r demos/2048game/requirements-instrumentation.txt
```

POSIX equivalent: `demos/2048game/.venv-spike/bin/python`.

The game-side venv installs from `demos/2048game/requirements-instrumentation.txt`
(which references the base `demos/2048game/requirements.txt` plus the
instrumentation adapter dependencies). The harness resolves the game interpreter
in order: explicit `FAVUR2048_GAME_PYTHON` environment variable, then
`demos/2048game/.venv-spike/Scripts/python.exe` (Windows) or
`demos/2048game/.venv-spike/bin/python` (POSIX), then `demos/2048game/.venv`.
Note: `import taketurn` must fail from the game-side interpreter.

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

## Clip scripts

All 8 shipped clip scripts (use `--platform linux` on Linux X11, or omit
`--platform` for host auto-detection):

```text
poetry run python -m scripts.clip_01_blackbox --platform windows
poetry run python -m scripts.clip_02_ttic_setup --platform windows
poetry run python -m scripts.clip_03_mcp_setup --platform windows
poetry run python -m scripts.clip_04_achievement --platform windows
poetry run python -m scripts.clip_05_twist --platform windows
poetry run python -m scripts.clip_06_undo_gameover --platform windows
poetry run python -m scripts.clip_07_package_tour --platform windows
poetry run python -m scripts.clip_10_concurrency --platform windows
```

See the [integration guide](docs/integration-guide.md) for the POSIX and
PowerShell forms of every command, `--force-failure`, and the harness idiom.

## Secret scan

Run the Phase 4 secret scanner across the repository and evidence tree:

```text
poetry run python -m harness.secret_scan --phase4
```

The scanner exits `0` only when its in-run positive control is detected
(`control_detected: true`) and zero real secret hits are found.

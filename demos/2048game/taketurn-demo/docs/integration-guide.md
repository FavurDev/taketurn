# Integration Guide — 2048 instrumentation, harness and clip scripts

> **Scope.** This guide describes the shipped instrumentation of the 2048 demo
> game (`demos/2048game/`) and the `taketurn-demo` harness and clip scripts. It
> covers the MCP server adapter, the TTIC bridge, the frozen enablement
> configuration, the registered tools and resources, the frozen error codes, the
> size limits and timeouts, the Sub-suite 2–6 commands, and the harness/scripts
> idiom. The Phase 1 spike modules under `demos/2048game/taketurn-demo/spikes/`
> are throwaway and are removed in the Phase 9 cleanup; they are not documented
> here (historical spike evidence stays in `docs/discovery.md`).

## Table of contents

- [Prerequisites](#prerequisites)
- [Tool and resource catalog](#tool-and-resource-catalog)
- [Frozen error codes](#frozen-error-codes)
- [Limits, path, revision and timeouts](#limits-path-revision-and-timeouts)
- [Enablement configuration (frozen env names)](#enablement-configuration-frozen-env-names)
- [Adapter Enablement](#adapter-enablement)
  - [Installing adapter dependencies](#installing-adapter-dependencies)
  - [MCP Adapter](#mcp-adapter)
  - [TTIC Adapter](#ttic-adapter)
  - [Failure behaviour (class a)](#failure-behaviour-class-a)
  - [Main-thread execution](#main-thread-execution)
- [Main-Thread Model](#main-thread-model)
- [Sub-suite commands](#sub-suite-commands)
- [Harness API](#harness-api)
- [Clips](#clips)
  - [Clips 11 and 12](#clips-11-and-12)
- [Reproduce a clip](#reproduce-a-clip)
  - [Clip 01](#clip-01)
  - [Clip 02](#clip-02)
  - [Clip 03](#clip-03)
  - [Clip 04](#clip-04)
  - [Clip 05](#clip-05)
  - [Clip 06](#clip-06)
  - [Clip 07](#clip-07)
  - [Clip 08](#clip-08)
  - [Clip 09](#clip-09)
  - [Clip 10](#clip-10)
  - [Clip 11](#clip-11)
  - [Clip 12](#clip-12)
- [Integrate your own app](#integrate-your-own-app)
- [Commands not executed live](#commands-not-executed-live)
- [Simulation and rules tools](#simulation-and-rules-tools)
- [Autoplayer](#autoplayer)
  - [Animation export](#animation-export)
- [Regression generation and re-pointing](#regression-generation-and-re-pointing)
- [Regression patches](#regression-patches)
- [Sub-suite 6 — shipped-vs-patch regression matrix](#sub-suite-6--shipped-vs-patch-regression-matrix)
- [Linux route probe](#linux-route-probe)
- [Game interpreter discovery](#game-interpreter-discovery)
- [MCP tool JSON schemas](#mcp-tool-json-schemas)
- [Secret scanning](#secret-scanning)
- [TAKETURN_RUN_SEED](#taketurn_run_seed)
- [Troubleshooting](#troubleshooting)

## Prerequisites

- **Harness environment**: the `taketurn-demo` Poetry environment
  (`poetry install` from `demos/2048game/taketurn-demo`). Harness and clip
  commands run from `demos/2048game/taketurn-demo/`.
- **Game environment**: a separate CPython 3.13 interpreter with pygame
  installed. The game side never imports `taketurn`.
- **Adapter dependencies**: `requirements-instrumentation.txt` in
  `demos/2048game/` (see [Installing adapter dependencies](#installing-adapter-dependencies)).
- **Display**: live-window commands need an interactive desktop; headless hosts
  take the documented skip path.

## Tool and resource catalog

The registry is `demos/2048game/src/instrumentation/core/tools.py` (`TOOLS` and
`RESOURCES`). Ten tools are registered: the eight read and setup tools plus
`simulate_move` and `get_rules`. `get_capabilities` is registered per accepted
finding F-035.

### Tools

| Tool | Kind | Purpose |
| --- | --- | --- |
| `get_state` | read | Return the current board, score, move count and game-over flag. |
| `list_achievements` | read | Return the 10-entry achievement registry with unlock flags. |
| `get_ready` | read | Report readiness so callers can wait for the loop to settle. |
| `get_capabilities` | read | Return the registered tool and resource capability list (F-035). |
| `get_rules` | read | Return the static 2048 ruleset (`favur2048/rules/1`). |
| `simulate_move` | read | Run a pure copy-based move oracle (`favur2048/simulate-move/1`) without mutating live state. |
| `reset` | setup write | Start a fresh run; the recovery path while `game_over` is true. |
| `load_board` | setup write | Load a seeded board; returns `GAME_OVER` while `game_over` is true. |
| `set_seed` | setup write | Set the RNG seed for deterministic spawns. |
| `set_high_score_path` | setup write | Point the high-score file at a chosen path. |

No tool moves tiles, undoes a move, or quits the game.

### Resources

| Resource URI | Contents |
| --- | --- |
| `game://state` | Same payload as the `get_state` tool. |
| `game://achievements` | Same payload as the `list_achievements` tool. |

## Frozen error codes

The frozen table is `demos/2048game/src/instrumentation/core/errors.py`
(`ErrorCode`). Every error envelope carries the JSON-RPC code below.

| Name | JSON-RPC code | Game-side TT-131 mapping |
| --- | --- | --- |
| `INVALID_PARAMS` | `-32602` | — |
| `UNKNOWN_TOOL` | `-32601` | — |
| `UNKNOWN_RESOURCE` | `-32002` | — |
| `TIMEOUT` | `-32001` | `TT-131` |
| `RESULT_TOO_LARGE` | `-32003` | — |
| `GAME_OVER` | `-32004` | — |
| `SHUTTING_DOWN` | `-32005` | — |
| `INTERNAL` | `-32603` | — |

**TT-131 is disambiguated by namespace.** In the game-side frozen error table
only `TIMEOUT` maps to `TT-131` (the dispatcher wait expired). In the TakeTurn
facade taxonomy (`src/taketurn/errors.py`) `TT-131` is a different namespace
(non-loopback endpoint rejected by policy). The two namespaces are distinct;
the table above is the game-side JSON-RPC table.

## Limits, path, revision and timeouts

| Item | Value | Source |
| --- | --- | --- |
| Inbound JSON-RPC request bound | `65536` bytes (64 KiB) | `protocol/inbound.py` (`INBOUND_MAX_BYTES`) |
| Transport body bound | `1048576` bytes (1 MiB) | `adapters/mcp_server/limits.py` (`TRANSPORT_MAX_BYTES`) |
| Inbound read deadline | `1.0` s | `adapters/mcp_server/limits.py` (`INBOUND_READ_DEADLINE_S`) |
| MCP path | `/mcp` | `adapters/mcp_server/limits.py` (`MCP_PATH`) |
| MCP protocol revision | `2026-07-28` | `adapters/mcp_server/server.py` (`SUPPORTED_PROTOCOL_VERSION`) |
| TTIC register frame | method `taketurn/register`, `protocolVersion: 1` | `adapters/ttic_bridge/frames.py` |
| Dispatcher default timeout | `2.0` s | `dispatcher/constants.py` (`DEFAULT_TIMEOUT_S`) |
| TTIC open timeout | `5.0` s | `adapters/ttic_bridge/bridge.py` (`TTIC_OPEN_TIMEOUT_S`) |
| TTIC register timeout | `5.0` s | `adapters/ttic_bridge/bridge.py` (`TTIC_REGISTER_TIMEOUT_S`) |
| TTIC close timeout | `2.0` s | `adapters/ttic_bridge/bridge.py` (`TTIC_CLOSE_TIMEOUT_S`) |
| TTIC reconnect delay | `0.5` s | `adapters/ttic_bridge/bridge.py` (`TTIC_RECONNECT_DELAY_S`) |
| TTIC register poll | `0.1` s | `adapters/ttic_bridge/bridge.py` (`TTIC_REGISTER_POLL_S`) |
| Adapter join timeout | `3.0` s | `adapters/mcp_server/server.py` (`ADAPTER_JOIN_TIMEOUT_S`) |
| Graceful shutdown timeout | `1` s | `adapters/mcp_server/server.py` (`GRACEFUL_SHUTDOWN_TIMEOUT_S`) |

## Enablement configuration (frozen env names)

Enablement is read once from the environment by
`InstrumentationConfig.from_env`. The eight variable names are frozen
(`demos/2048game/src/instrumentation/config/settings.py`):

| Variable | Default | Meaning |
| --- | --- | --- |
| `TAKETURN_ENABLED` | off | `1` enables the TTIC endpoint |
| `TAKETURN_TTIC_URL` | unset | TTIC server URL, `ws://` or `wss://` with a host |
| `TAKETURN_TTIC_TOKEN` | unset | TTIC token, required non-empty when TTIC is enabled |
| `TAKETURN_TTIC_SESSION` | unset | TTIC session name, passed through untouched |
| `FAVUR2048_MCP` | off | `1` enables the MCP endpoint |
| `FAVUR2048_MCP_HOST` | `127.0.0.1` | MCP bind host, loopback only with no override |
| `FAVUR2048_MCP_PORT` | `0` | MCP bind port, an integer in 0..65535 (`0` is ephemeral) |
| `TAKETURN_ALLOW_NON_LOOPBACK` | off | `1` permits a non-loopback TTIC host; TTIC only |

Flag grammar: an absent flag means off, `"1"` means on, `"0"` means off, and any
other value raises `ConfigError`. A port must be a base-10 integer in 0..65535;
anything else raises `ConfigError`.

Loopback rules: a host is loopback when it is `localhost` (case-insensitive),
an `ipaddress` loopback address (for example `127.0.0.1`, `127.5.5.5` or `::1`,
with `[::1]` brackets stripped), and nothing else. No DNS lookup is performed,
so a plain hostname such as `example.com` is not loopback. `FAVUR2048_MCP_HOST`
must be loopback; the override never applies to MCP. The TTIC host (taken from
`TAKETURN_TTIC_URL`) must be loopback unless `TAKETURN_ALLOW_NON_LOOPBACK=1`.
When TTIC is enabled the URL and a non-empty token are both required.

The token is never logged: `repr` masks it as `***`, and no `ConfigError` reason,
stderr line or error envelope contains it.

A refused configuration writes exactly one stderr line and the game continues
uninstrumented:

```text
favur2048: instrumentation disabled: <reason>
```

where `<reason>` names the variable and the rule. Enablement binds loopback
only; remote attach is out of scope.

## Adapter Enablement

Adapters are off by default and start only through `activate()` when
`FAVUR2048_MCP=1` or `TAKETURN_ENABLED=1`. All commands below run from
`demos/2048game/` in the game environment. Every command is shown in POSIX
(bash) and PowerShell form; only the eight frozen env names are used.

### Installing adapter dependencies

Adapter dependencies live in `requirements-instrumentation.txt` and are not
part of the shipped game. Install them into the game environment before
enabling an adapter.

POSIX:

```bash
cd demos/2048game
pip install -r requirements-instrumentation.txt
```

PowerShell:

```powershell
cd demos/2048game
pip install -r requirements-instrumentation.txt
```

The file specifies `mcp>=2.2.0,<3.0`, `uvicorn>=0.31.1,<1.0`, `starlette>=0.27`
(Python < 3.14) / `starlette>=0.48.0` (Python >= 3.14), `sse-starlette>=3.0.0`,
`python-multipart>=0.0.9`, and `websockets>=13.0,<14.0`, and names no `taketurn`
package; the game interpreter still cannot import `taketurn`.

### MCP Adapter

Set `FAVUR2048_MCP=1` (optionally `FAVUR2048_MCP_PORT=<n>`, default `0` is
ephemeral, and `FAVUR2048_MCP_HOST` which is loopback only).

POSIX:

```bash
cd demos/2048game
FAVUR2048_MCP=1 python -m src.game.main
```

PowerShell:

```powershell
cd demos/2048game
$env:FAVUR2048_MCP = '1'
python -m src.game.main
```

To disable, unset the flag and launch again.

POSIX:

```bash
cd demos/2048game
unset FAVUR2048_MCP
python -m src.game.main
```

PowerShell:

```powershell
cd demos/2048game
Remove-Item Env:FAVUR2048_MCP -ErrorAction SilentlyContinue
python -m src.game.main
```

On success the game writes one line to stdout and keeps running:

```text
MCP_PORT=<n>
```

where `<n>` is the bound loopback port; the server binds `127.0.0.1` only and
opens no outbound connection. If the port is already taken the game writes
exactly one stderr line and keeps running:

```text
favur2048: instrumentation mcp unavailable: port <n> unavailable
```

### TTIC Adapter

Set `TAKETURN_ENABLED=1` and the frozen names `TAKETURN_TTIC_URL`,
`TAKETURN_TTIC_TOKEN` and `TAKETURN_TTIC_SESSION`.

POSIX:

```bash
cd demos/2048game
TAKETURN_ENABLED=1 TAKETURN_TTIC_URL='ws://127.0.0.1:8765/ttic' TAKETURN_TTIC_TOKEN='dev-token' TAKETURN_TTIC_SESSION='sess-guide' python -m src.game.main
```

PowerShell:

```powershell
cd demos/2048game
$env:TAKETURN_ENABLED = '1'
$env:TAKETURN_TTIC_URL = 'ws://127.0.0.1:8765/ttic'
$env:TAKETURN_TTIC_TOKEN = 'dev-token'
$env:TAKETURN_TTIC_SESSION = 'sess-guide'
python -m src.game.main
```

To disable, unset the flag and launch again.

POSIX:

```bash
cd demos/2048game
unset TAKETURN_ENABLED
python -m src.game.main
```

PowerShell:

```powershell
cd demos/2048game
Remove-Item Env:TAKETURN_ENABLED -ErrorAction SilentlyContinue
python -m src.game.main
```

The bridge registers with `taketurn/register`; the token is never logged.
After a transient disconnect the bridge reconnects once; if that also fails it
writes exactly one stderr line and stops trying without stopping the game:

```text
favur2048: instrumentation ttic disconnected; giving up
```

Clean detach: when the server closes the connection with close code 1000 the
bridge detaches quietly (no give-up line) and the game keeps running. Start
failures write exactly one stderr line and the game keeps running:

```text
favur2048: instrumentation ttic unavailable: connect failed (<ExcClass>)
favur2048: instrumentation ttic unavailable: registration rejected (<jsonrpc code>)
```

### Failure behaviour (class a)

A failed adapter start never stops the game or the other adapter: exactly one
token-free stderr line prefixed `favur2048: instrumentation ` is written, the
game loop keeps rendering frames, and the remaining adapter still starts. No
token, URL credential or traceback appears in the line.

### Main-thread execution

Adapter threads (`favur2048-mcp`, `favur2048-ttic`) never touch game state;
every tool and resource call crosses the `MainThreadDispatcher` described under
"Main-Thread Model" and runs on the main thread once per frame. Adapters stop
in reverse start order when the game exits (request_exit chain, with an `atexit`
fallback).

## Main-Thread Model

No thread other than the pygame main thread ever touches game state. Every
instrumentation call crosses the `MainThreadDispatcher`: any thread submits, and
only the owner (main) thread executes.

The loop hook wraps the `App` instance's `render_frame`, so the game loop
services the queue once per frame between event polling and drawing, then
renders. It wraps `request_exit` so that shutdown runs before exit. Servicing
uses `get_nowait` only and handles at most 32 items per frame; excess items wait
for the next frame. Calling `service_frame` from any thread other than the owner
raises `RuntimeError`. `submit` never raises: failures arrive as structured error
outcomes.

A queued call waits at most 2.0 s (the `DEFAULT_TIMEOUT_S` default, overridable
per call). When the wait expires the item is marked abandoned, the caller
receives the TIMEOUT outcome (`TT-131`), and the abandoned item is skipped when
the drain reaches it. The game loop never waits on a caller.

Game-over and shutdown policy: while `game_over` is true, `get_state`,
`list_achievements`, `get_ready`, `get_capabilities`, both resources and `reset`
succeed (`reset` is the recovery path), while `load_board`, `set_seed` and
`set_high_score_path` return GAME_OVER. After `shutdown`, or once the app is no
longer running, every call returns SHUTTING_DOWN. `shutdown` is idempotent and
releases every waiter immediately.

Callers must not: block the main thread waiting on an instrumentation result;
assume a submitted call executes immediately (it runs on the next serviced
frame, or inline only when submitted from the owner thread itself); call
`service_frame` from a background thread; retry a TIMEOUT synchronously on the
main thread; or expect `move`, `undo` or `quit` tools, which never exist.

## Sub-suite commands

Each Sub-suite command is shown in POSIX and PowerShell form. No environment
variable is required by these commands beyond the frozen names documented above.

### Sub-suite 2 — adapter parity

Headless byte-parity between the live MCP adapter and the live TTIC bridge.
Runs from `demos/2048game/` in the game environment.

POSIX:

```bash
cd demos/2048game
python -m pytest tests/instrumentation/test_adapter_parity.py -q
```

PowerShell:

```powershell
cd demos/2048game
python -m pytest tests/instrumentation/test_adapter_parity.py -q
```

### Sub-suite 3 — dev-only enablement

Default launch opens no listener and makes no outbound connection; MCP binds
loopback only; TTIC refuses non-loopback URLs unless explicitly configured.
Runs from `demos/2048game/` in the game environment.

POSIX:

```bash
cd demos/2048game
python -m pytest tests/instrumentation/test_enablement_config.py tests/instrumentation/test_enablement_default.py -q
```

PowerShell:

```powershell
cd demos/2048game
python -m pytest tests/instrumentation/test_enablement_config.py tests/instrumentation/test_enablement_default.py -q
```

### Sub-suite 4 — protocol conformance via TakeTurn

Contract suite over the live MCP adapter and the live TTIC bridge with
negotiated revision `2026-07-28` and no fallback. Runs from
`demos/2048game/taketurn-demo/` in the harness environment.

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run pytest tests/conformance/test_subsuite4_mcp.py tests/conformance/test_subsuite4_ttic.py -m contract_live -v
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run pytest tests/conformance/test_subsuite4_mcp.py tests/conformance/test_subsuite4_ttic.py -m contract_live -v
```

### Sub-suite 5 — harness tests

Headless harness tests plus the live `gui`-marked launch/attach/bind/teardown
tests. Runs from `demos/2048game/taketurn-demo/` in the harness environment.

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run pytest tests/harness
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run pytest tests/harness
```

Live tests only (marked `gui`):

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run pytest tests/harness -m gui
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run pytest tests/harness -m gui
```

**Default marker deselection (`pyproject.toml`).** `demos/2048game/taketurn-demo/pyproject.toml`
sets `addopts = "--strict-markers -m \"not linux and not gui and not contract_live\""`, so
`gui`, `contract_live`, and `linux` tests are deselected by default. Pass `-o addopts=""` or
an explicit marker selector (`-m gui`, `-m contract_live`) to include them.

**Platform scope (Linux X11 UNVERIFIED).** All `--platform linux` clip invocations and POSIX
guide commands remain **UNVERIFIED** on Linux X11: per
`docs/evidence/phase-4-sprint-3/linux-x11-runs.md`, the `tt-x11` container was unavailable on
the verification host, so no Linux X11 run was executed.

## Harness API

The harness package (`demos/2048game/taketurn-demo/harness/`) owns the game
lifecycle: build-once, launch in plain/MCP/TTIC mode, port-line parsing, attach
by window title `Favur 2048`, explicit-ID instrument binding, and bounded
teardown. It imports only the Python standard library and the public `taketurn`
facade — never a private `taketurn` module.

### Harness idiom

The SOW names `turn.mcp.connect` and `turn.sessions.bind_instrument` are
realised as `mcp_connect` and `bind_instrument` over the public facade
(ADR-407): `mcp_connect` wraps `turn.instrument.*` and `bind_instrument` binds
an instrument with an explicit `session_id` and instrument id. Any difference in
the installed public API becomes a class (f) finding in `docs/findings.md`; the
nearest public alternative is used and no private import is introduced.

### Script scaffold

Clip scripts are thin over `harness.script.run_script`, which provides the
shared argument parser and the failure-class (e) behaviour. Flags:

| Flag | Meaning |
| --- | --- |
| `--platform` | Target platform (`windows` or `linux`). |
| `--seed` | Deterministic seed for the run. |
| `--force-failure` | Inject a failing assertion after the interaction; exits 1 with a retained failed package. |
| `--debug` | Print the full traceback instead of the single redacted stderr line. |

Every script prints the three run lines `RUN_ID`, `RUN_PACKAGE` and
`RUN_STATUS` and exits 0 (passed), 1 (failed) or 2 (setup failure before any run
id, printing `RUN_ID=none`).

### Public harness API and pytest fixtures

Key public symbols exported by `harness` (with lazy PEP 562 access for
`secret_scan` symbols):

- `load_config(*, platform=None, storage_root=None)` — keyword-only; resolves
  host platform, game interpreter, and storage root.
- `launch_game(config, mode, ...)` — context manager spawning the 2048 game
  under OS-enforced containment (Win32 Job Object on Windows; new session and
  process-group termination on POSIX).
- `attach_game(turn, game, ...)` — discovers and attaches to the game window,
  returning the `str` window/session id.
- `ttic_prepare(turn, *, session_id: str)` / `bind_instrument(turn, session_id, ...)` —
  prepares TTIC listener tokens or binds MCP/TTIC instrumentation.
- `bounded_teardown(turn=..., sessions=..., games=...)` — bounded, never-raising
  cleanup invoked on normal exit and on `SIGTERM`/`SIGINT`.
- `run_script(name, clip, config, ...)` — shared clip-script scaffold with
  `--force-failure`, signal trapping, and atomic `RunRecord` persistence.
- `require_interactive_desktop()` — skips live GUI tests cleanly when no
  interactive desktop (Windows `user32.GetDesktopWindow()` or Linux
  `DISPLAY`/`WAYLAND_DISPLAY`) is available.

Shared pytest fixtures in `tests/harness/conftest.py` (re-exported from
`tests/conftest.py`) expose seven fixtures for Sub-suite 5 tests:
`harness_config`, `game_env`, `turn`, `game`, `attached`, `instrumented`, and
`launch_game_fixture`.

### Regression and throwaway-build APIs, fixtures and CLI flags

Harness functions exported from `harness/__init__.py`:

| Function | Signature / behaviour |
| --- | --- |
| `prepare_build` | `prepare_build(config, build_id, *, keep=False, regressions_dir=None)` — context manager yielding `BuildContext`; `shipped` yields unchanged config; patched builds copy, LF-normalise, run `git apply --check`, then `git apply`. |
| `repoint` | `repoint(raw_source, scenario) -> str` — pure, idempotent transform applying edits E1–E4. |
| `compare_payloads` | `compare_payloads(original, replay, *, pointers) -> PayloadComparison` — pure semantic comparison over already-loaded packages. |
| `run_git` | `run_git(argv, *, cwd, timeout_s, ...)` in `harness/gitcmd.py` — bounded git subprocess runner. |

Generated-suite fixtures and options (`tests/generated/conftest.py`):

| Name | Scope / values | Behaviour |
| --- | --- | --- |
| `--build` | `{shipped,patch-1,patch-2,patch-3}` (default `shipped`) | Selects the game build under test. |
| `regression_build` | session | Yields `BuildContext` over `prepare_build`. |
| `regression_target` | function | Yields `RegressionTarget(turn, session_id, build_id, pid)`; teardown via `bounded_teardown`. |

Phase 5 script CLI flags:

| Script | Flags |
| --- | --- |
| `scripts.record_regression_sources` | `--platform`, `--scenario`, `--seed` |
| `scripts.generate_regressions` | `--scenario` |
| `scripts.subsuite6` | `--platform`, `--builds` |
| `scripts.clip_08_regression` | `--platform`, `--seed`, `--force-failure`, `--debug` |
| `scripts.clip_09_replay_drift` | `--platform`, `--source-run`, `--force-failure`, `--debug` |
| `scripts.linux_route_probe` | `--route`, `--dry-run` |

### Worked Python example

```python
from harness import LaunchMode, attach_game, launch_game, load_config, run_script

config = load_config()
with run_script("custom_demo", "01", config) as ctx:
    turn = ctx.turn
    with launch_game(config, LaunchMode.PLAIN) as proc:
        window_sid = attach_game(turn, proc)
        builder = turn.interact(
            window_sid,
            recording=ctx.recording_policy,
            evidence=ctx.evidence_policy,
        )
        builder.window.key("right", after_ms=100, label="move_01")
        interaction = builder.run()
        result = turn.execute(interaction)
        ctx.set_run(result)
```

## Clips

### Clip scripts

Each command is run from the repository root and begins with
`cd demos/2048game/taketurn-demo`, so the `poetry run` invocation resolves
the demo project. Each clip is shown in POSIX and PowerShell form.

Clip 01 — black-box play (`clip_01_blackbox`):

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_01_blackbox --platform linux
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_01_blackbox --platform windows
```

Clip 02 — semantic setup over TTIC (`clip_02_ttic_setup`):

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_02_ttic_setup --platform linux
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_02_ttic_setup --platform windows
```

Clip 03 — the same over MCP (`clip_03_mcp_setup`):

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_03_mcp_setup --platform linux
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_03_mcp_setup --platform windows
```

Clip 04 — achievement unlock (`clip_04_achievement`):

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_04_achievement --platform linux
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_04_achievement --platform windows
```

Clip 05 — twist in action (`clip_05_twist`):

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_05_twist --platform linux
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_05_twist --platform windows
```

Clip 06 — undo and game-over (`clip_06_undo_gameover`):

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_06_undo_gameover --platform linux
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_06_undo_gameover --platform windows
```

Clip 07 — run-package tour (`clip_07_package_tour`):

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_07_package_tour --platform linux
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_07_package_tour --platform windows
```

Clip 08 — green-then-red double-merge regression (`clip_08_regression`):

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_08_regression --platform linux
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_08_regression --platform windows
```

Clip 09 — replay pass-then-drift (`clip_09_replay_drift`):

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_09_replay_drift --platform linux
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_09_replay_drift --platform windows
```

Clip 08 runs the double-merge generated regression on the shipped build (stage
`shipped`, verdict `green`) and on the patch-1 throwaway build (stage `patch-1`,
verdict `red`); it exits 0 only for green-then-red and prints one `STAGE=` line
per stage plus the three `RUN_*` lines. Clip 09 replays the recorded
double-merge source run on the shipped build (stage `shipped`, verdict `pass`)
and on the patch-1 throwaway build (stage `patch-1`, verdict `drift`); it exits
0 only for pass-then-drift. Both POSIX blocks are UNVERIFIED on this host: the
Linux route verdict is (b) in
`docs/evidence/phase-5-linux/linux-route-record.json`, so no Linux X11 run was
executed and no Windows result is presented as Linux.

Clip 10 — concurrency and safe cleanup (`clip_10_concurrency`):

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_10_concurrency --platform linux
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_10_concurrency --platform windows
```

### Per-clip behaviour

- **Clip 01 (`clip_01_blackbox`)**: Launches an uninstrumented game, sends
  physical arrow keys, and asserts a pixel-diff board change.
- **Clip 02 (`clip_02_ttic_setup`)**: Seeds a deterministic board over TTIC,
  sends physical arrow moves, and verifies the resulting state.
- **Clip 03 (`clip_03_mcp_setup`)**: Performs the same seeded setup and
  physical-move verification over the MCP Streamable HTTP adapter.
- **Clip 04 (`clip_04_achievement`)**: Seeds a near-unlock board over TTIC and
  triggers an achievement unlock with one physical move.
- **Clip 05 (`clip_05_twist`)**: Seeds a board and next-spawn preview over TTIC
  and verifies deterministic spawn placement after one physical move.
- **Clip 06 (`clip_06_undo_gameover`)**: Exercises seeded undo restoration and
  seeded game-over detection over TTIC.
- **Clip 07 (`clip_07_package_tour`)**: Inspects persisted run-package artifacts
  with TT-144 frames-only fallback when video encoding is unavailable.
- **Clip 10 (`clip_10_concurrency`)**: Runs two concurrent plain game instances
  and verifies bounded, leak-free teardown.

### Clip 08 and clip 09 behaviour

- **Clip 08 (`scripts.clip_08_regression`)**: Runs two stages, `shipped` then
  `patch-1`, printing `STAGE=<build> RUN_ID=<id> RUN_PACKAGE=<path> VERDICT=<green|red>`
  per stage. Each stage writes a child `RunRecord`; the parent `RunRecord`
  carries `stages` and `verdict`. Exits `0` only for green-then-red, `1`
  otherwise, `2` on setup error.
- **Clip 09 (`scripts.clip_09_replay_drift`)**: Runs two stages, `shipped` then
  `patch-1`, printing `STAGE=<build> RUN_ID=<id> RUN_PACKAGE=<path> VERDICT=<pass|drift|refused>`,
  a TakeTurn comparison line (`TAKETURN_COMPARE ...`), and a harness payload
  comparison line (`PAYLOAD_COMPARE ...`). Exits `0` only for pass-then-drift
  (`shipped` pass, `patch-1` drift), `1` otherwise, `2` on setup error. On stage
  2 the TakeTurn structural compare may report equivalent while the harness
  payload compare reports a divergence; both lines are printed and recorded.
- **`--force-failure`** (both clips): Forces stage 1 to fail its verdict,
  proving the failure-class (e) path (exit `1`, run retained as failed, run
  lines printed).
- **`--source-run`** (clip 09): Overrides the source run ID read from
  `docs/evidence/phase-5-sprint-2/regression-sources.json`.
- **`--seed`** (clip 08): Integer RNG seed for deterministic board setup.
  **`--platform`**: Target host platform (`windows` or `linux`; omit to
  auto-detect). **`--debug`**: Print full tracebacks on error (default off).
  See also [Autoplayer CLI](#autoplayer-cli) for autoplayer-specific flags.

### Clips 11 and 12

Clip 11 (`clip_11_autoplayer.py`) runs one seeded expectimax autoplayer game and
assembles its WebP replay; Clip 12 (`clip_12_head_to_head.py`) compares expectimax
against the random-legal baseline on the same seed. Both accept `--platform`,
`--seed`, `--max-moves`, `--settle-ms`, and `--debug`, exit `0` on success, `1`
on halt/error, or `2` on setup/usage error, and emit machine-readable stdout
tokens (`GAME=`, `EXPORT=`, `STAGE=`, `VERDICT=`, `RUN_ID=`, `RUN_PACKAGE=`,
`RUN_STATUS=`). Both are uncapped live games and are marked `[not executed]`
under the 120 s live cap.

Clip 11 — seeded expectimax autoplayer game and replay (`clip_11_autoplayer`):

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_11_autoplayer --platform linux
# NOT_EXECUTED: uncapped live autoplayer game exceeds the 120 s live cap
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_11_autoplayer --platform windows
# NOT_EXECUTED: uncapped live autoplayer game exceeds the 120 s live cap
```

Clip 12 — expectimax vs baseline head-to-head (`clip_12_head_to_head`):

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_12_head_to_head --platform linux
# NOT_EXECUTED: uncapped live head-to-head comparison exceeds the 120 s live cap
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_12_head_to_head --platform windows
# NOT_EXECUTED: uncapped live head-to-head comparison exceeds the 120 s live cap
```

## Reproduce a clip

Each subsection below gives the verbatim PowerShell command to reproduce one showcase
clip from `demos/2048game/taketurn-demo`, its expected exit code, where the run
package and cut land, and the matching `clips/MANIFEST.md` entry (or current sourcing
status for Clips 10–12).

### Clip 01

Uninstrumented black-box play (`scripts.clip_01_blackbox`).

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_01_blackbox --platform windows
# EXPECTED_EXIT: 0
```

- **Expected exit**: `0`
- **Run package**: `.taketurn/runs/<run_id>/` (raw export: `clips/raw/clip-01`)
- **Cut**: `clips/cuts/clip-01.webp` (`social` preset, 60.0 s, 12510 bytes)
- **Manifest entry**: `clips/MANIFEST.md` — `run_0e3485d33fa5fdf3` (`passed`)

### Clip 02

TTIC seeded setup (`scripts.clip_02_ttic_setup`). Known limitation: `F-P6-01`.

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_02_ttic_setup --platform windows
# EXPECTED_EXIT: 0
```

- **Expected exit**: `0`
- **Run package**: `.taketurn/runs/<run_id>/` (raw export: `clips/raw/clip-02`)
- **Cut**: `clips/cuts/clip-02.webp` (`social` preset, 60.0 s, 15420 bytes)
- **Manifest entry**: `clips/MANIFEST.md` — `run_d021cefac90d5157` (`passed`)

### Clip 03

MCP seeded setup (`scripts.clip_03_mcp_setup`).

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_03_mcp_setup --platform windows
# EXPECTED_EXIT: 0
```

- **Expected exit**: `0`
- **Run package**: `.taketurn/runs/<run_id>/` (raw export: `clips/raw/clip-03`)
- **Cut**: `clips/cuts/clip-03.webp` (`social` preset, 60.0 s, 12794 bytes)
- **Manifest entry**: `clips/MANIFEST.md` — `run_2b1fc2532d95841e` (`passed`)

### Clip 04

Achievement unlock (`scripts.clip_04_achievement`).

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_04_achievement --platform windows
# EXPECTED_EXIT: 0
```

- **Expected exit**: `0`
- **Run package**: `.taketurn/runs/<run_id>/` (raw export: `clips/raw/clip-04`)
- **Cut**: `clips/cuts/clip-04.webp` (`social` preset, 60.0 s, 16952 bytes)
- **Manifest entry**: `clips/MANIFEST.md` — `run_e5379a862ee4f1f4` (`passed`)

### Clip 05

Twist in action (`scripts.clip_05_twist`). Known limitation: `F-P6-01`.

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_05_twist --platform windows
# EXPECTED_EXIT: 0
```

- **Expected exit**: `0`
- **Run package**: `.taketurn/runs/<run_id>/` (raw export: `clips/raw/clip-05`)
- **Cut**: `clips/cuts/clip-05.webp` (`social` preset, 60.0 s, 11964 bytes)
- **Manifest entry**: `clips/MANIFEST.md` — `run_1fc48652d9642641` (`passed`)

### Clip 06

Undo and game-over (`scripts.clip_06_undo_gameover`).

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_06_undo_gameover --platform windows
# EXPECTED_EXIT: 0
```

- **Expected exit**: `0`
- **Run package**: `.taketurn/runs/<run_id>/` (raw export: `clips/raw/clip-06`)
- **Cut**: `clips/cuts/clip-06.webp` (`social` preset, 60.0 s, 17850 bytes)
- **Manifest entry**: `clips/MANIFEST.md` — `run_78e47cf68ad6da46` (`passed`)

### Clip 07

Run-package tour (`scripts.clip_07_package_tour`).

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_07_package_tour --platform windows
# EXPECTED_EXIT: 0
```

- **Expected exit**: `0`
- **Run package**: `.taketurn/runs/<run_id>/` (raw export: `clips/raw/clip-07`)
- **Cut**: `clips/cuts/clip-07.webp` (`social` preset, 60.0 s, 13622 bytes)
- **Manifest entry**: `clips/MANIFEST.md` — `run_d9a534650e3f3dd7` (`passed`)

### Clip 08

Green-then-red double-merge regression (`scripts.clip_08_regression`). Hand edits:
`E1, E2, E3, E4 (tests/generated/EDITS.md)`.

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_08_regression --platform windows
# EXPECTED_EXIT: 0
```

- **Expected exit**: `0`
- **Run package**: `.taketurn/runs/<run_id>/` (2 runs; raw export: `clips/raw/clip-08`)
- **Cut**: `clips/cuts/clip-08.webp` (`social` preset, 60.0 s, 12216 bytes)
- **Manifest entry**: `clips/MANIFEST.md` — `run_fc1f834ccfae19df`, `run_4bb836c29498af62` (`passed`)

### Clip 09

Replay pass-then-drift (`scripts.clip_09_replay_drift`).

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_09_replay_drift --platform windows
# EXPECTED_EXIT: 0
```

- **Expected exit**: `0`
- **Run package**: `.taketurn/runs/<run_id>/` (2 runs; raw export: `clips/raw/clip-09`)
- **Cut**: `clips/cuts/clip-09.webp` (`social` preset, 60.0 s, 12212 bytes)
- **Manifest entry**: `clips/MANIFEST.md` — `run_1cc1cb014f0a4a71`, `run_050beeb8efab71d4` (`passed`)

### Clip 10

Concurrency and safe cleanup (`scripts.clip_10_concurrency`).

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_10_concurrency --platform windows
# EXPECTED_EXIT: 0
```

- **Expected exit**: `0`
- **Run package**: `.taketurn/clip10-a/runs/run_e2704524efe4ee55` and `.taketurn/clip10-b/runs/run_8289f2a5860720f4` (2 concurrent plain game instances; raw export: `clips/raw/clip-10` via `build_clip_catalogue raw --clip 10 --run-id run_e2704524efe4ee55 --storage-root .taketurn/clip10-a --run-id run_8289f2a5860720f4 --storage-root .taketurn/clip10-b`; inventory: `build_clip_catalogue inventory --all --storage-root .taketurn --storage-root .taketurn/clip10-a --storage-root .taketurn/clip10-b`)
- **Sourcing status**: Raw exported to `clips/raw/clip-10` (`run_e2704524efe4ee55`, `run_8289f2a5860720f4`, 6 frames). Finding `F-P7-01` — no committed cut or `clips/MANIFEST.md` row exists yet for Clip 10; `build_clip_catalogue verify --all --storage-root .taketurn --storage-root .taketurn/clip10-a --storage-root .taketurn/clip10-b` exited `0` with all 12 clips (`01`–`12`) `ok`.

### Clip 11

Seeded expectimax autoplayer game and replay (`scripts.clip_11_autoplayer`). Known
limitations: `F-P6-02`.

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_11_autoplayer --platform windows
# EXPECTED_EXIT: 0
```

- **Expected exit**: `0`
- **Run package**: `.taketurn/runs/<run_id>/` (2743 per-move run IDs listed in `docs/evidence/phase-8-sprint-1/run-ids-clip-11.txt`, one complete uncapped game; raw export: `clips/raw/clip-11` via `build_clip_catalogue raw --clip 11 --run-ids-file docs/evidence/phase-8-sprint-1/run-ids-clip-11.txt --storage-root .taketurn`)
- **Sourcing status**: Raw exported to `clips/raw/clip-11` from retained uncapped complete-game run packages (2743 runs, 1372 frames, 17831 files, 55611393 bytes). No committed cut or `clips/MANIFEST.md` row exists yet; known limitation `F-P6-02`.

### Clip 12

Expectimax vs baseline head-to-head (`scripts.clip_12_head_to_head`). Known
limitations: `F-P6-02`.

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.clip_12_head_to_head --platform windows
# EXPECTED_EXIT: 0
```

- **Expected exit**: `0`
- **Run package**: `.taketurn/runs/run_a5316e10dc25fa58` and `.taketurn/runs/run_8ae353fda33fe581` (2 runs listed in `docs/evidence/phase-8-sprint-1/run-ids-clip-12.txt`; raw export: `clips/raw/clip-12` via `build_clip_catalogue raw --clip 12 --run-ids-file docs/evidence/phase-8-sprint-1/run-ids-clip-12.txt --storage-root .taketurn`)
- **Sourcing status**: Raw exported to `clips/raw/clip-12` from retained run packages (`run_a5316e10dc25fa58`, `run_8ae353fda33fe581`, 2 frames, 15 files, 77346 bytes). No committed cut or `clips/MANIFEST.md` row exists yet; known limitation `F-P6-02`.

## Integrate your own app

This walkthrough shows how to instrument any desktop application so TakeTurn can
drive its window, query internal state, and record reproducible runs over either
**MCP** (Model Context Protocol, Streamable HTTP on loopback) or **TTIC**
(TakeTurn Instrumentation Contract, outbound WebSocket on loopback). Every step
uses only the public `taketurn` API and committed repository examples.

### 1. Install TakeTurn and adapter dependencies

Install TakeTurn in your test/harness environment (keep the target application's
own runtime separate so the app never imports `taketurn`):

- **Harness environment**: `pip install taketurn` (or `poetry add taketurn`). Add
  the `mcp` extra if you use the MCP provider.
- **Target application environment**:
  - For **MCP**: install an MCP Streamable HTTP server stack (`mcp`, `uvicorn`,
    `starlette`, `sse-starlette`, `python-multipart`).
  - For **TTIC**: install a WebSocket client library (`websockets` in Python, or
    any standard WebSocket client in C#, C++, Go, Java, or Rust — see
    `docs/ttic/authoring-guide.md` and `protocol/ttic-v1.md`).

### 2. Wire opt-in enablement environment variables

Keep instrumentation **off by default** so normal launches open zero listening
sockets and zero outbound connections. Gate activation behind explicit loopback
environment variables:

- **MCP enablement**:
  - `FAVUR2048_MCP=1` — enables the in-process MCP server.
  - `FAVUR2048_MCP_HOST=127.0.0.1` — loopback bind address (reject non-loopback).
  - `FAVUR2048_MCP_PORT=0` — ephemeral port (`0` lets the OS pick a free port;
    emit `MCP_PORT=<port>` on stdout once bound).
- **TTIC enablement**:
  - `TAKETURN_ENABLED=1` — enables the outbound TTIC client.
  - `TAKETURN_TTIC_URL=ws://127.0.0.1:<port>/ttic` — loopback listener URL.
  - `TAKETURN_TTIC_TOKEN=<secret>` — per-run bearer token validated on registration.
  - `TAKETURN_TTIC_SESSION=<session_id>` — session identifier echoed in the
    registration frame.
- **Optional determinism**: `TAKETURN_RUN_SEED=<int>` seeds your application's
  RNG for reproducible runs.

Expose read-only inspection tools (for example, `get_state`) and setup-only tools
on your application's main thread. Keep gameplay or UI actions driven through real
window input rather than hidden shortcuts.

### 3. Launch the target application

Start the application as a child process with only the chosen enablement
variables set:

- **MCP path**: set `FAVUR2048_MCP=1`, `FAVUR2048_MCP_HOST=127.0.0.1`,
  `FAVUR2048_MCP_PORT=0`, and read the `MCP_PORT=<port>` readiness line from
  stdout.
- **TTIC path**: start TakeTurn's loopback TTIC listener first to obtain its
  `url`, `token`, and `session_id`, then launch the application with
  `TAKETURN_ENABLED=1`, `TAKETURN_TTIC_URL`, `TAKETURN_TTIC_TOKEN`, and
  `TAKETURN_TTIC_SESSION`.

### 4. Bind through the public `TakeTurn` facade

Use only names exported from the `taketurn` package root (see
`examples/workflow_2_mcp.py`, `examples/workflow_3_ttic.py`, and
`examples/workflow_9_ttic_reference.py` for complete runnable scripts):

1. Construct `tt = TakeTurn(storage_root=Path(".taketurn"))`.
2. Discover and attach to the application window with `tt.window.find_windows(...)` and
   `tt.window.attach_window(title_contains=..., assume_ownership=True)` to obtain a session.
3. Bind instrumentation to that session:
   - **MCP**: `tt.instrument.attach_mcp(session_id, endpoint=f"http://127.0.0.1:{port}/mcp")`.
   - **TTIC**: start the listener before launch (`tt.instrument.start_ttic_listener(...)`),
     issue `tt.instrument.ttic_endpoint(session_id)`, and call `tt.instrument.await_ttic(session_id, timeout_ms=...)`.

### 5. Observe, interact, and assert

Drive the application through the public facade and verify both visual and
instrumented state:

- Send physical input via `tt.window.key(session_id, key, action="press")` or record ordered steps
  with `tt.interact(session_id)` and run them with `tt.execute(interaction)`.
- Capture visual observations with `tt.observe.capture(session_id, label=...)`.
- Query or seed application state with `tt.instrument.call(session_id, name, arguments=...)`.
- Inspect persisted run packages with `tt.runs.list()`, replay them with
  `tt.runs.replay(...)`, or export animated WebP clips with
  `tt.runs.export_animation(...)`.

### 6. Teardown

Always wrap the session in `try / finally` so held keys, listeners, and child
processes are released on both success and failure:

1. Close the TakeTurn session (`tt.sessions.close(session_id)`).
2. Shut down the facade runtime (`tt.shutdown()`).
3. Terminate and reap the target application process.

## Commands not executed live

Every PowerShell command block marked `# NOT_EXECUTED:` across
`demos/2048game/taketurn-demo/docs/integration-guide.md` and
`demos/2048game/taketurn-demo/README.md` is registered below. Allowed categories:
`over-cap`, `linux-unavailable`, `install`, `expected-red-patch`,
`expected-nonzero-teaching`.

| Block | Section | Reason | Category |
| --- | --- | --- | --- |
| clips-11-and-12-L838 | demos/2048game/taketurn-demo/docs/integration-guide.md — Clips 11 and 12 | Uncapped live autoplayer game exceeds the 120 s live cap | over-cap |
| clips-11-and-12-L856 | demos/2048game/taketurn-demo/docs/integration-guide.md — Clips 11 and 12 | Uncapped live head-to-head comparison exceeds the 120 s live cap | over-cap |
| clip-11-L1024 | demos/2048game/taketurn-demo/docs/integration-guide.md — Clip 11 | Uncapped live autoplayer game exceeds the 120 s live cap | over-cap |
| clip-12-L1039 | demos/2048game/taketurn-demo/docs/integration-guide.md — Clip 12 | Uncapped live head-to-head comparison exceeds the 120 s live cap | over-cap |
| autoplayer-cli-L1279 | demos/2048game/taketurn-demo/docs/integration-guide.md — Autoplayer CLI | Full 40-game benchmark exceeds the 120 s live cap | over-cap |
| autoplayer-cli-L1298 | demos/2048game/taketurn-demo/docs/integration-guide.md — Autoplayer CLI | Requires a pre-recorded game.json path from a prior play or bench run | expected-nonzero-teaching |
| animation-export-L1357 | demos/2048game/taketurn-demo/docs/integration-guide.md — Animation export | Requires a recorded run_id in the local TakeTurn storage root | expected-nonzero-teaching |
| release-wide-sharded-scan-release-L1687 | demos/2048game/taketurn-demo/docs/integration-guide.md — Release-wide sharded scan (`--release`) | Full 16-shard release scan plus merge exceeds the 120 s live cap | over-cap |
| harness-setup-L42 | demos/2048game/taketurn-demo/README.md — Harness setup | One-time harness dependency install via poetry | install |
| game-side-venv-separate-gitignored-L62 | demos/2048game/taketurn-demo/README.md — Game-side venv (separate, gitignored) | One-time game-side venv creation and pip install | install |

## Simulation and rules tools

Phase 6 adds two read-only tools to `core/tools.py`: `get_rules` and
`simulate_move`. Neither mutates live game state.

### `get_rules` (`favur2048/rules/1`)

- **Input**: empty object `{}` (unknown keys are rejected with `INVALID_PARAMS`, `-32602`).
- **Output**: `{ "schema": "favur2048/rules/1", "size": 4, "directions": ["up", "down", "left", "right"], "start_tiles": 2, "spawn": { "cell": "uniform_empty", "values": [{ "value": 2, "weight": 0.9 }, { "value": 4, "weight": 0.1 }], "source": "twist" }, "twist": { "name": "spawn preview", "kind": "spawn_preview", "preview_depth": 1, "undo_rewinds_preview": true }, "win_tile": 2048 }`.

### `simulate_move` (`favur2048/simulate-move/1`)

- **Input**: `{ "direction": "up" | "down" | "left" | "right" }` (`additionalProperties: false`; simulates against a copy of the live board).
- **Output**: `{ "schema": "favur2048/simulate-move/1", "direction": str, "legal": bool, "board_after_slide": [[int, ...], ...], "board": [[int, ...], ...], "score_delta": int, "score": int, "spawn": {"value": int, "row": int, "col": int} | null, "game_over": bool, "move_count": int }`.
- **Invalid params**: missing `direction`, unknown keys (including passing a `board` key), non-string values, or directions outside `["up", "down", "left", "right"]` return `INVALID_PARAMS` (`-32602`) without mutating live state.

Verify both tools headlessly with the demo carrier:

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python demos/simulate_tools_demo.py
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python demos/simulate_tools_demo.py
```

Expected stdout includes `TOOLS_MCP=`, `TOOLS_TTIC=`, `PARITY=identical`, and
`SIMULATE_MOVE` verification lines confirming identical tool schemas and
read-only `simulate_move` parity across MCP and TTIC.

## Autoplayer

### Autoplayer CLI

The `autoplayer` package (`python -m autoplayer`) drives the 2048 game through
the public TakeTurn facade using only physical arrow keys for moves and
read-only instrumentation for state observation.

| Subcommand | Purpose | Key flags | Stdout summary | Exit codes |
| --- | --- | --- | --- | --- |
| `play` | Play one seeded game live (`--policy` default `expectimax`, choices `expectimax`/`random`) | `--seed`, `--policy`, `--max-moves`, `--settle-ms` (default `60`), `--force-failure` (`key-drop`, `rules-mismatch`), `--platform`, `--debug` (default off) | `GAME=<path> STATUS=... SCORE=... MAX_TILE=... MOVES=...` | `0` ok, `1` halt/error, `2` `rules_spec_changed` or setup/usage |
| `bench` | Run a resumable multi-seed benchmark (expectimax vs random) | `--seeds`, `--resume`, `--out`, `--platform`, `--settle-ms`, `--max-moves`, `--unattended`, `--debug` | Per-game `GAME=...` lines plus `RESULTS=<path>` | `0` ok, `2` setup/usage, `130` interrupted |
| `replay` | Assemble a WebP replay and poster from a recorded game | `--game`, `--preset` (`social` or `github`), `--debug` | `EXPORT=<webp>` | `0` ok, `1` export error, `2` setup/usage |
| `audit` | Run packages-only fair-play and replay audit | `--results`, `--out`, `--debug` | `AUDIT=<path> VIOLATIONS=<n>` | `0` clean, `1` violations, `2` setup/usage |
| `corpus` | Record the deterministic `simulate_move` corpus from the live game | `--boards`, `--seed`, `--out`, `--platform`, `--debug` | `CORPUS=<path> BOARDS=<n>` | `0` ok, `2` setup/usage |

Each subcommand prints machine-readable summary line(s) to stdout as listed
above (`bench` prints one `GAME=...` line per completed game followed by
`RESULTS=<path>`, or `INTERRUPTED=1` with exit code `130` on interrupt).
Defaults: `--policy` defaults to `expectimax`, `--max-moves` is uncapped unless
set (use `--max-moves` to enforce a live-run cap), `--settle-ms` defaults to
`60`, `--force-failure` accepts `key-drop` or `rules-mismatch` for fault
injection, and `--debug` (default off) prints full tracebacks on error. A
`rules_spec_changed` halt exits with code `2`. Trailing `# LIVE_CAP:`,
`# NOT_EXECUTED:` (also noted as `[not executed]`), and `# EXPECTED_NONZERO`
comment lines in code blocks are doc-test harness annotations that users may
omit when copying commands: `# LIVE_CAP:` caps automated doc-command runs at
120 s, and `# NOT_EXECUTED:` marks examples excluded from automated execution
because they exceed the live cap or require a prior run artifact.

Inspect the `corpus` and `audit` CLI help headlessly:

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m autoplayer corpus --help
poetry run python -m autoplayer audit --help
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m autoplayer corpus --help
poetry run python -m autoplayer audit --help
```

Run a bounded live game (20 moves, seed 7) within the 120 s live cap:

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m autoplayer play --platform linux --seed 7 --max-moves 20
# LIVE_CAP: 120
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m autoplayer play --platform windows --seed 7 --max-moves 20
# LIVE_CAP: 120
```

Run the full multi-seed benchmark (not executed in the doc-command suite):

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m autoplayer bench --platform linux --seeds 1-20
# NOT_EXECUTED: full 40-game benchmark exceeds the 120 s live cap
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m autoplayer bench --platform windows --seeds 1-20
# NOT_EXECUTED: full 40-game benchmark exceeds the 120 s live cap
```

Assemble a replay from a recorded game package (canonical directory layout
`seed-<seed>-<policy>-<UTC stamp>`):

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m autoplayer replay --game autoplayer/games/seed-<seed>-<policy>-<UTC stamp>/game.json --preset social
# NOT_EXECUTED: requires a pre-recorded game.json path from a prior play or bench run
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m autoplayer replay --game autoplayer/games/seed-<seed>-<policy>-<UTC stamp>/game.json --preset social
# NOT_EXECUTED: requires a pre-recorded game.json path from a prior play or bench run
```

### Animation export

Recorded runs can be exported to animated WebP via
`turn.runs.export_animation(run_ids, *, preset="social", labels=None, pacing=None, captions=None, stop_reason=None, output_dir=None)`
or the `taketurn runs export` CLI. See [Media export](../../../../docs/media.md)
for the full API reference.

- **Optional extra**: `pip install "taketurn[media]"` installs Pillow for WebP encoding.
- **Presets**: `github` (5 MiB at 700x800) and `social` (15 MiB at 700x800), both with quality ladder `90/85/80/75` and decimation `2/3/4`.
- **Errors**: `TT-160` (`AnimationExportError`), `TT-161` (`MediaDependencyMissingError`), `TT-162` (`AnimationInputError`), `TT-163` (`AnimationSizeBudgetError`), `TT-164` (`AnimationOutputError`).

Install the optional media extra:

POSIX:

```bash
pip install "taketurn[media]"
```

PowerShell:

```powershell
pip install "taketurn[media]"
```

Inspect the `taketurn runs export` CLI help headlessly:

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m taketurn runs export --help
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m taketurn runs export --help
```

Export a recorded run with the `github` preset:

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m taketurn runs export <run_id> --preset github
# NOT_EXECUTED: requires a recorded run_id in the local TakeTurn storage root
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m taketurn runs export <run_id> --preset github
# NOT_EXECUTED: requires a recorded run_id in the local TakeTurn storage root
```

## Regression generation and re-pointing

The Phase 5 regression pipeline has four steps: record the frame-free source
runs, generate the regression modules, re-point them, and run them against the
shipped build. `scripts.record_regression_sources` records one frame-free run
per scenario and writes `docs/evidence/phase-5-sprint-2/regression-sources.json`.
`scripts.generate_regressions` loads each source run through the public facade,
calls `turn.regression.generate(...)`, applies `harness.regen.repoint`, and
writes `tests/generated/<module>.py` together with `tests/generated/raw/` and
`tests/generated/EDITS.md`. The generated modules are then run with pytest
against the shipped build.

The harness command runner used by the doc tests rejects `--platform` on `python -m`, so direct
CLI invocations use the host-default form (omit `--platform`). The command blocks
below keep the explicit `--platform` token so the doc-command tests can pin the
platform. The POSIX blocks are UNVERIFIED on this host (Linux route verdict (b),
see the [Linux route probe](#linux-route-probe) section).

Record the source runs:

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m scripts.record_regression_sources --platform linux
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.record_regression_sources --platform windows
```

Generate and re-point the regression modules:

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m scripts.generate_regressions
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.generate_regressions
```

Run the generated modules against the shipped build:

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run pytest tests/generated --build shipped -m gui
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run pytest tests/generated --build shipped -m gui
```

## Regression patches

The injected regression patches live in `harness/throwaway.py` (`PATCH_FILES`)
and are applied only by `harness.prepare_build`, which copies the shipped game
into a throwaway build directory and applies the patch there. No command in this
guide patches the tracked tree: `demos/2048game/src/game` is never modified. The
generated-suite option `--build` selects the build (`shipped`, `patch-1`,
`patch-2` or `patch-3`); clips 08 and 09 and `scripts.subsuite6` check
`git status --porcelain -- demos/2048game/src/game` before and after the patched
stage and exit 2 if it is non-empty. The patch-1 block below is documented but
not executed by the doc-command tests: the injected unconsumed-merge bug makes
the generated expectation fail by design, so exit 1 is the expected outcome.

Run the generated modules against the patch-1 throwaway build (expected red):

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run pytest tests/generated --build patch-1 -m gui
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run pytest tests/generated --build patch-1 -m gui
```

## Sub-suite 6 — shipped-vs-patch regression matrix

`scripts.subsuite6` runs the generated regression modules against the shipped
build and the three throwaway patch builds (`shipped`, `patch-1`, `patch-2`,
`patch-3`) through `harness.prepare_build`, parses each build's JUnit XML, and
writes a JSON and Markdown report. It exits 0 when the matrix verdict is pass,
1 when it is fail, 2 on a setup error and 3 when the shipped tree changed.
`--platform` is required. The POSIX block is UNVERIFIED on this host (Linux
route verdict (b), see the [Linux route probe](#linux-route-probe) section).

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m scripts.subsuite6 --platform linux
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.subsuite6 --platform windows
```

## Linux route probe

`scripts.linux_route_probe` probes the ordered Linux X11 routes `docker`
(`tt-x11`) then `wsl2` (`Xvfb`) and writes `linux-route-record.json` and
`linux-route-record.md`. The recorded verdict for AC-7 is (b): both routes are
closed (`docker` closed at step D2, `wsl2` closed at step W4), as recorded in
`docs/evidence/phase-5-linux/linux-route-record.json` (`ac7_verdict` `"b"`).
Because the verdict is (b), no Linux X11 run was executed for Phase 5.

Consequently every POSIX (`bash`) block in this guide is UNVERIFIED on this
host: it is kept structurally paired with its PowerShell counterpart and is not
executed by the doc-command tests. No Windows result is presented as a Linux
result. The `--dry-run` form prints the ordered step plan
(`ROUTE=<route> STEP=<id> COMMAND=<cmd>` lines followed by `DRY_RUN=1`) and
exits 0 without executing any command; it is the only form executed by the
doc-command tests.

Print the ordered route step plan:

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m scripts.linux_route_probe --route all --dry-run
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m scripts.linux_route_probe --route all --dry-run
```

## Game interpreter discovery

`harness.config.load_config` resolves the separate game-side Python interpreter
in the following precedence order:

1. Explicit `FAVUR2048_GAME_PYTHON` environment variable (must point to an
   existing file).
2. `demos/2048game/.venv-spike/Scripts/python.exe` (Windows) or
   `demos/2048game/.venv-spike/bin/python` (POSIX).

If `FAVUR2048_GAME_PYTHON` is set to a path that does not exist,
`load_config` raises `HarnessConfigError(reason="missing_interpreter")`.
If neither `FAVUR2048_GAME_PYTHON` nor `demos/2048game/.venv-spike` exists,
`load_config` still returns a `HarnessConfig` pointing at the `.venv-spike`
path, and `ensure_game_env` (`harness/build.py`) raises
`HarnessBuildError(reason="missing_interpreter")` at launch time.
The game interpreter must never have `taketurn` installed.

## MCP tool JSON schemas

The 10 tools registered in `demos/2048game/src/instrumentation/core/tools.py`
accept the following JSON input schemas:

```json
{
  "get_state": {"type": "object", "properties": {}, "additionalProperties": false},
  "list_achievements": {"type": "object", "properties": {}, "additionalProperties": false},
  "get_ready": {"type": "object", "properties": {}, "additionalProperties": false},
  "reset": {
    "type": "object",
    "properties": {"seed": {"type": "integer"}},
    "additionalProperties": false
  },
  "load_board": {
    "type": "object",
    "properties": {
      "board": {
        "type": "array",
        "items": {"type": "array", "items": {"type": "integer"}}
      },
      "score": {"type": "integer"}
    },
    "required": ["board", "score"],
    "additionalProperties": false
  },
  "set_seed": {
    "type": "object",
    "properties": {"seed": {"type": "integer"}},
    "required": ["seed"],
    "additionalProperties": false
  },
  "set_high_score_path": {
    "type": "object",
    "properties": {"path": {"type": "string"}},
    "required": ["path"],
    "additionalProperties": false
  },
  "get_rules": {"type": "object", "properties": {}, "additionalProperties": false},
  "simulate_move": {
    "type": "object",
    "properties": {"direction": {"type": "string", "enum": ["up", "down", "left", "right"]}},
    "required": ["direction"],
    "additionalProperties": false
  },
  "get_capabilities": {"type": "object", "properties": {}, "additionalProperties": false}
}
```

## Secret scanning

### Default-roots scan (`--phase4`)

Run the Phase 4 secret scanner to verify that no leaked tokens or credentials
appear in the Phase 4 output and evidence roots (`DEFAULT_ROOTS`):

POSIX:

```bash
cd demos/2048game/taketurn-demo
poetry run python -m harness.secret_scan --phase4
```

PowerShell:

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m harness.secret_scan --phase4
```

`--phase4` scans only the five `DEFAULT_ROOTS` under `demos/2048game/taketurn-demo`
(`.taketurn/runs`, `.taketurn/harness-records`, `.taketurn/clip10-*`,
`docs/evidence/phase-4-*`, and `docs/img`), not the entire repository.

CLI flags (`harness/secret_scan.py`):

- `--phase4` — scan `DEFAULT_ROOTS`.
- `--root <path|glob>` — repeatable path, directory, or glob to scan.
- `--known-secret-env <NAME>` — environment variable holding a known secret to
  match (defaults to `TAKETURN_SCAN_SECRET`).
- `--out <path>` — path to write the JSON `ScanReport` (defaults to
  `DEFAULT_REPORT_PATH`: `docs/evidence/phase-4-sprint-3/secret-scan-report.json`).

Output and exit codes: the scanner injects an in-run positive control
(`control_detected: true`), writes the JSON `ScanReport` to the `--out` report
file, and prints a one-line `SECRET_SCAN ...` summary to stdout (not JSON to
stdout). Exit codes are `0` (`EXIT_CLEAN`, clean with positive control
detected), `1` (`EXIT_HIT`, one or more secret hits found), and `3`
(`EXIT_CONTROL_MISSED`, positive control missed).

### Full-repository and evidence scan (`--phase5`)

Run `poetry run python -m harness.secret_scan --phase5 [--root <path>...] [--known-secret-env <NAME>]`
to scan the Phase 5 target set: every tracked file (`git ls-files`, excluding
`.git`), the run roots under `.taketurn*`, and the evidence roots
`docs/evidence/phase-4-*`, `docs/evidence/phase-5-*`, `docs/img`, and
Sub-suite 6 basetemp roots.

The Phase 5 scan injects two mandatory in-run positive controls — the TTIC token
control and the MCP bearer control — reported as `controls_ttic_token` and
`controls_mcp_bearer` on the `SECRET_SCAN` summary line. A 43-character
lowercase `[a-z0-9_]` string containing at least one `_` is excluded as
identifier-shaped and counted in `excluded_identifier_shaped` (count only, never
the strings).
Exit codes: `0` (clean, both controls detected), `1` (any hit, masked), `3` (positive control missed).
Reports are written to
`docs/evidence/phase-5-sprint-<n>/secret-scan-report.json` (default
`docs/evidence/phase-5-sprint-1/secret-scan-report.json`).

POSIX block UNVERIFIED — see `docs/evidence/phase-5-linux/linux-route-record.json` (`ac7_verdict` (b)).

```bash
cd demos/2048game/taketurn-demo
poetry run python -m harness.secret_scan --phase5
```

```powershell
cd demos/2048game/taketurn-demo
poetry run python -m harness.secret_scan --phase5
```

### Release-wide sharded scan (`--release`)

Run the Phase 7 release-wide secret scan in deterministic shards (`sha256(path) % N`)
so every shard stays within the 120 s command cap, then merge the shard reports
into a single release report:

- `--release --shard K/N` — scan shard `K` of `N` (1-based) over the release target
  set (`tracked`, `run_packages`, `clips`, `logs`, `evidence`) with precision rules
  (`PR-1..PR-6`) and three mandatory in-run positive controls (`ttic_token`,
  `mcp_bearer`, `png_text_chunk`). Prints `SCAN_SHARD=K/N ...` to stdout. Exit
  codes: `0` (clean, 3/3 controls detected), `1` (unsuppressed secret hit), `3`
  (control missed).
- `--release --release-merge DIR` — validate that all `N` shards are present with
  matching `target_digest` and merge them into a single release report. Prints
  `SCAN_MERGE SHARDS_COMPLETE=... HITS=... CONTROLS=... EXIT_CODE=...` to stdout.
  Exit code precedence: `3 > 4 > 1 > 0` (`3` control missed, `4` incomplete or
  digest mismatch, `1` unsuppressed hit, `0` clean).
- `--out <path>` — output JSON report path. Write shard JSONs outside
  `docs/evidence/` (for example `tmp/scan-shards/`) while scanning so the scanned
  `evidence` target set does not change mid-run.
- Calibrated shard count: `N=16` (`docs/evidence/phase-7-sprint-3/scan-calibration.json`,
  projected worst shard ~21 s against the 120 s cap).

POSIX block UNVERIFIED — see `docs/evidence/phase-5-linux/linux-route-record.json` (`ac7_verdict` (b)).

```bash
# NOT_EXECUTED: Full 16-shard release scan plus merge exceeds the 120 s live cap
cd demos/2048game/taketurn-demo
poetry run python -m harness.secret_scan --release --shard 1/16 --out tmp/scan-shards/shard-1-of-16.json
poetry run python -m harness.secret_scan --release --release-merge tmp/scan-shards --out tmp/secret-scan-release-check.json
```

```powershell
# NOT_EXECUTED: Full 16-shard release scan plus merge exceeds the 120 s live cap
cd demos/2048game/taketurn-demo
poetry run python -m harness.secret_scan --release --shard 1/16 --out tmp/scan-shards/shard-1-of-16.json
poetry run python -m harness.secret_scan --release --release-merge tmp/scan-shards --out tmp/secret-scan-release-check.json
```

## TAKETURN_RUN_SEED

`TAKETURN_RUN_SEED` configures a deterministic run seed for the 2048 game as a
decimal integer in `0..4294967295` (`MAX_RUN_SEED`). Leaving the variable unset
or empty runs the game unseeded (normal random seeding). The harness passes the
variable through to the game process unchanged.

A non-empty malformed or out-of-range value is refused game-side by
`src/instrumentation/config/settings.py` (`parse_run_seed`), which raises
`RunSeedError` with the message
`TAKETURN_RUN_SEED must be a decimal integer in 0..4294967295 ...`. On refusal
the game exits non-zero, and the harness surfaces this as `LaunchError` with
reason `early_exit` quoting the game's stderr line.

Valid seed (runs headless and exits 0):

POSIX block UNVERIFIED — see `docs/evidence/phase-5-linux/linux-route-record.json` (`ac7_verdict` (b)).

```bash
cd demos/2048game
TAKETURN_RUN_SEED=12345 poetry run python -m pytest tests/instrumentation/test_run_seed.py -q
unset TAKETURN_RUN_SEED
```

```powershell
cd demos/2048game
$env:TAKETURN_RUN_SEED = '12345'
poetry run python -m pytest tests/instrumentation/test_run_seed.py -q
Remove-Item Env:TAKETURN_RUN_SEED
```

Malformed seed refusal (expected to exit non-zero because the game refuses the
malformed value; marked `EXPECTED_NONZERO` and not executed by the doc-command
tests):

POSIX block UNVERIFIED — see `docs/evidence/phase-5-linux/linux-route-record.json` (`ac7_verdict` (b)).

```bash
cd demos/2048game
TAKETURN_RUN_SEED=not-a-number poetry run python -m pytest tests/instrumentation/test_run_seed.py -q
unset TAKETURN_RUN_SEED
# EXPECTED_NONZERO
```

```powershell
cd demos/2048game
$env:TAKETURN_RUN_SEED = 'not-a-number'
poetry run python -m pytest tests/instrumentation/test_run_seed.py -q
Remove-Item Env:TAKETURN_RUN_SEED
# EXPECTED_NONZERO
```

## Troubleshooting

- **`HarnessConfigError(reason="platform_mismatch")`**: Passed `--platform linux`
  on Windows or `--platform windows` on Linux. Use the host's platform flag or
  omit `--platform` for auto-detection.
- **`HarnessConfigError(reason="missing_interpreter")`** (from `load_config`
  when `FAVUR2048_GAME_PYTHON` is set to a non-existent path) or
  **`HarnessBuildError(reason="missing_interpreter")`** (from `ensure_game_env`
  at launch time when neither `FAVUR2048_GAME_PYTHON` nor
  `demos/2048game/.venv-spike` exists): Set `FAVUR2048_GAME_PYTHON` to an
  existing game venv Python or create `demos/2048game/.venv-spike`.
- **Skipped GUI tests (`no_interactive_desktop`)**: Live GUI tests require an
  unlocked Windows interactive desktop or a Linux X11/Wayland session with
  `DISPLAY` or `WAYLAND_DISPLAY` set.
- **Secret scanner non-zero exit**: Inspect the JSON report file written to
  `docs/evidence/phase-4-sprint-3/secret-scan-report.json` (or the `--out` path
  named in the one-line `SECRET_SCAN ...` summary) for the offending file path
  and line number, redact or remove the token, and re-run. Exit code `3`
  (`EXIT_CONTROL_MISSED`) means the in-run positive control failed to trigger.
- **Dirty-tree exits (`tree_guard`)**: Clip 08 and clip 09 exit `2` when the
  shipped game tree is dirty; the parent `RunRecord` has `status=failed` and the
  failing step is `tree_guard`. Recovery: clean `demos/2048game/src/game`
  (`git status --porcelain -- demos/2048game/src/game`) and re-run.
- **`GitTimeoutError` (`reason="git_timeout"`) and `GitMissingError` (`reason="git_missing"`)**
  from `harness/gitcmd.py`: `git` exceeded its timeout or the `git` executable
  was not found; the message quotes the redacted argv. Recovery: ensure `git` is
  on `PATH` and re-run.
- **`ThrowawayBuildError`**: Reasons `unknown_build`, `patch_missing`,
  `inside_repo`, `git_missing`, `apply_check_failed`, and `apply_failed`. The
  message quotes `git` stderr and the throwaway copy is removed.
- **`RegenTransformError`**: Reasons `unexpected_shape`,
  `binding_lines_unrecognised`, and `test_function_missing`. The raw generator
  output is retained for diagnosis; regenerate after review.
- **Replay refusals (`TT-140`, `TT-142`, `TT-143`) and `compare_payloads` divergences**:
  Pre-flight refusal, schema drift, or missing binding raises `TT-140`,
  `TT-142`, or `TT-143`. `compare_payloads` reports `step_count_mismatch` and
  `no_comparable_steps`, and raises `ValueError("invalid pointer: ...")` for a
  malformed RFC 6901 pointer.
- **Scan structural hits**: Exit `1` with benign structural false positives in
  tracked source; inspect the JSON report
  (`docs/evidence/phase-5-sprint-<n>/secret-scan-report.json`) and never
  allowlist a positive control.
- **TTIC bind timeout (`TT-137` / `InstrumentError(reason="ttic_bind_failed")`)**:
  The child process did not complete the TTIC WebSocket registration handshake
  within the 10,000 ms bound. Inspect the redacted `game stderr tail` included
  in the error message, confirm `TTIC_BRIDGE=started` was emitted before
  connect, and verify the loopback listener and game process are healthy rather
  than widening the 10,000 ms timeout.
- **Autoplayer halts (exit `1` or `2`)**: A closed-loop `autoplayer play` run
  exits `1` on runtime halt (e.g. `key_drop`, `rules_mismatch`, or unexpected
  board state) and `2` on `rules_spec_changed` or setup/usage errors. Re-run
  with `--debug` (`poetry run python -m autoplayer play --seed <n> --debug`) to
  print the full traceback and inspect the recorded `game.json` stop reason.
- **Fair-play audit violations (`AUDIT=<path> VIOLATIONS=<n>`, exit `1`)**:
  `autoplayer audit` exits `1` when one or more recorded games violate the
  fair-play or replay invariants. Open the JSON report at `<path>` to inspect
  each violation entry, fix the offending run or capture, and re-run
  `poetry run python -m autoplayer audit --results <results.json>`.
- **Benchmark resume mismatch (exit `2`)**: `autoplayer bench --resume` exits
  `2` when the existing results file was produced with different seeds,
  policies, or configuration than the current invocation. Regenerate from
  scratch by omitting `--resume` or passing a fresh `--out <path>` directory.
- **Media export error codes (`TT-160`..`TT-164`)**: Animation export failures
  raise `TT-160`..`TT-164` (`TT-161` missing Pillow — install
  `taketurn[media]`; `TT-162` invalid/unreadable input frames; `TT-163` size
  budget exceeded after quality ladder and decimation; `TT-164` output
  containment, decode check, or write failure). See
  [Animation export](#animation-export) for the full code table and preset
  budgets.
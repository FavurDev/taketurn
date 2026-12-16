# Integration Guide — 2048 spike harness (Phase 2 Sprint 1)

> Scope: this guide covers the Phase 1 spike harness under
> `demos/2048game/taketurn-demo/` only. Spike code is throwaway and is removed
> in the Phase 9 cleanup. The Phase 7 product integration guide is a separate
> deliverable (tracked by TD-004).

All commands run from `demos/2048game/taketurn-demo/` using the
`python -m spikes.<module>` form. The s2/s5 `--platform` flag accepts only
`windows` or `linux` (parser choices); X11/container runs use
`--platform linux`. Never pass `--platform x11`.

## Prerequisites

- Harness environment: the taketurn-demo Poetry env (`poetry install` from
  `demos/2048game/taketurn-demo`). All commands below run from
  `demos/2048game/taketurn-demo/`.
- Game environment: separate CPython 3.13 interpreter with pygame installed,
  under `demos/2048game/.venv-spike`. The game side never imports taketurn.
- Python versions: harness Python 3.11 or newer; game interpreter CPython 3.13.
- Display: Windows host needs an interactive desktop; Linux runs target X11
  (use `--platform linux`, with Xvfb or a real X server when headless).

## s2 — black-box attach (`spikes.s2_blackbox_attach`)

```console
python -m spikes.s2_blackbox_attach --platform windows --assert
```

Evidence: `spikes/out/s2_windows.json` (`s2_linux.json` with
`--platform linux`). Phase 1 reference: `s2_windows.json` / `s2_linux.json`
retained under `spikes/out/`.

Failure guidance: SP-E01 launch timeout is the most likely failure — remedy:
confirm the game starts via `python -m src.game.main` from `demos/2048game/`
and raise `--launch-timeout`. SP-E04 focus refused — remedy: verify the window
title matches `Favur 2048` and the desktop is unlocked.

## s3 — MCP loopback probe (`spikes.s3_mcp_probe`)

```console
python -m spikes.s3_mcp_probe --assert
```

Evidence: `spikes/out/s3_transcript.json`. Phase 1 reference fields:
`negotiated_revision`, `tool_names`, `detach_outcome`.

Failure guidance: SP-E07 revision mismatch is the most likely failure —
remedy: confirm `mcp==2.2.0` in the game-side spike venv. SP-E08 detach
failure — remedy: re-run without `--assert` and inspect `detach_outcome` in
`s3_transcript.json`.

## s4 — TTIC bridge probe (`spikes.s4_ttic_probe`)

```console
python -m spikes.s4_ttic_probe --assert
```

Evidence: `spikes/out/s4_transcript.json`. Phase 1 reference field: `stall`
checked against the 2 s window.

Failure guidance: SP-E11 bridge registration timeout is the most likely
failure — remedy: verify `TAKETURN_TTIC_URL` / `TAKETURN_TTIC_SESSION` /
`TAKETURN_TTIC_TOKEN` reach the child via `GameProcess` `extra_env`. SP-E04
focus refused — remedy: same desktop/title check as s2.

## s5 — recording probe (`spikes.s5_recording_probe`)

```console
python -m spikes.s5_recording_probe --platform windows --assert
```

Evidence: `spikes/out/s5_windows.json` (`s5_linux.json` with
`--platform linux`). `policy_used: off` with `fallback_frames: true` is the
accepted SP-E12 fallback, not a failure.

Failure guidance: SP-E12 video-unavailable fallback is the most likely outcome
— remedy: accept the frames fallback and check `fallback_frames` in the
evidence. On launch failure apply the s2 SP-E01 steps first.

## s6 — per-move capture (`spikes.s6_per_move_capture`)

```console
python -m spikes.s6_per_move_capture --moves 100 --assert --webp
```

Evidence: `spikes/out/s6_windows.json` plus `spikes/out/frames.jsonl` and
`s6_metrics.csv`.

Failure guidance: missing frames (`frames.jsonl` shortfall) is the most likely
failure — remedy: lower `--moves` or re-run without `--webp` and assemble
later; the RSS verdict in `s6_windows.json` reads `bounded`.

## Instrumentation Enablement

Phase 2 validates configuration only: no MCP server binds, no TTIC
connection opens, and no adapter thread starts. Everything is off by
default; a default launch behaves exactly as the uninstrumented game.
All commands below run from `demos/2048game/` in the game environment.

```console
python -m src.game.main
```

Enablement is read once from the environment by
`InstrumentationConfig.from_env`. The variable names are frozen:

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

Flag grammar: an absent flag means off, `"1"` means on, `"0"` means
off, and any other value raises `ConfigError`. A port must be a
base-10 integer in 0..65535; anything else raises `ConfigError`.

Loopback rules: a host is loopback when it is `localhost`
(case-insensitive), an `ipaddress` loopback address (for example
`127.0.0.1`, `127.5.5.5` or `::1`, with `[::1]` brackets stripped),
and nothing else. No DNS lookup is performed, so a plain hostname
such as `example.com` is not loopback. `FAVUR2048_MCP_HOST` must be
loopback; the override never applies to MCP. The TTIC host (taken
from `TAKETURN_TTIC_URL`) must be loopback unless
`TAKETURN_ALLOW_NON_LOOPBACK=1`. When TTIC is enabled the URL and a
non-empty token are both required.

The token is never logged: `repr` masks it as `***`, and no
`ConfigError` reason, stderr line or error envelope contains it.

A refused configuration writes exactly one stderr line and the game
continues uninstrumented:

```text
favur2048: instrumentation disabled: <reason>
```

where `<reason>` names the variable and the rule. Phase 2 binds
loopback only; remote attach is out of scope.

MCP loopback launch (PowerShell shown; `export FAVUR2048_MCP=1` on
POSIX shells):

```powershell
$env:FAVUR2048_MCP = '1'
```

```console
python -m src.game.main
```

TTIC loopback launch:

```powershell
$env:TAKETURN_ENABLED = '1'
$env:TAKETURN_TTIC_URL = 'ws://127.0.0.1:8765'
$env:TAKETURN_TTIC_TOKEN = 'dev-token'
```

```console
python -m src.game.main
```

## Adapter Enablement

Adapters are off by default and start only through `activate()` when
`FAVUR2048_MCP=1` or `TAKETURN_ENABLED=1`. All commands below run from
`demos/2048game/` in the game environment.

### Installing adapter dependencies

Adapter dependencies live in `requirements-instrumentation.txt` and are not
part of the shipped game. Install them into the game environment before
enabling an adapter:

```text
pip install -r requirements-instrumentation.txt
```

The file pins `mcp==2.2.0` and `websockets>=13.0,<14.0` and names no
`taketurn` package; the game interpreter still cannot import `taketurn`.

### MCP Adapter

Set `FAVUR2048_MCP=1` (optionally `FAVUR2048_MCP_PORT=<n>`, default `0` is
ephemeral, and `FAVUR2048_MCP_HOST` which is loopback only):

```powershell
$env:FAVUR2048_MCP = '1'
```

```console
python -m src.game.main
```

On success the game writes one line to stdout and keeps running:

```text
MCP_PORT=<n>
```

where `<n>` is the bound loopback port; the server binds `127.0.0.1` only
and opens no outbound connection. If the port is already taken the game
writes exactly one stderr line and keeps running:

```text
favur2048: instrumentation mcp unavailable: port <n> unavailable
```

### TTIC Adapter

Set `TAKETURN_ENABLED=1` and the frozen I-6 names `TAKETURN_TTIC_URL`,
`TAKETURN_TTIC_TOKEN` and `TAKETURN_TTIC_SESSION`:

```powershell
$env:TAKETURN_ENABLED = '1'
$env:TAKETURN_TTIC_URL = 'ws://127.0.0.1:<port>/ttic'
$env:TAKETURN_TTIC_TOKEN = 'dev-token'
```

```console
python -m src.game.main
```

The bridge registers with `taketurn/register`; the token is never logged.
After a transient disconnect the bridge reconnects once; if that also fails
it writes exactly one stderr line and stops trying without stopping the game:

```text
favur2048: instrumentation ttic disconnected; giving up
```

Clean detach: when the server closes the connection with close code 1000 the
bridge detaches quietly (no give-up line) and the game keeps running.
Start failures write exactly one stderr line and the game keeps running:

```text
favur2048: instrumentation ttic unavailable: connect failed (<ExcClass>)
favur2048: instrumentation ttic unavailable: registration rejected (<jsonrpc code>)
```

### Failure behaviour (class a)

A failed adapter start never stops the game or the other adapter: exactly
one token-free stderr line prefixed `favur2048: instrumentation ` is
written, the game loop keeps rendering frames, and the remaining adapter
still starts. No token, URL credential or traceback appears in the line.

### Main-thread execution

Adapter threads (`favur2048-mcp`, `favur2048-ttic`) never touch game state;
every tool and resource call crosses the `MainThreadDispatcher` described
under "Main-Thread Model" and runs on the main thread once per frame.
Adapters stop in reverse start order when the game exits (request_exit
chain, with an `atexit` fallback).

## Main-Thread Model

No thread other than the pygame main thread ever touches game state.
Every instrumentation call crosses the `MainThreadDispatcher`: any
thread submits, and only the owner (main) thread executes.

The loop hook wraps the `App` instance's `render_frame`, so the game
loop services the queue once per frame between event polling and
drawing, then renders. It wraps `request_exit` so that shutdown runs
before exit. Servicing uses `get_nowait` only and handles at most 32
items per frame; excess items wait for the next frame. Calling
`service_frame` from any thread other than the owner raises
`RuntimeError`. `submit` never raises: failures arrive as structured
error outcomes.

A queued call waits at most 2.0 s (the `DEFAULT_TIMEOUT_S` default,
overridable per call). When the wait expires the item is marked
abandoned, the caller receives the TIMEOUT outcome (`TT-131`), and
the abandoned item is skipped when the drain reaches it. The game
loop never waits on a caller.

Game-over and shutdown policy: while `game_over` is true,
`get_state`, `list_achievements`, `get_ready`, both resources and
`reset` succeed (`reset` is the recovery path), while `load_board`,
`set_seed` and `set_high_score_path` return GAME_OVER. After
`shutdown`, or once the app is no longer running, every call returns
SHUTTING_DOWN. `shutdown` is idempotent and releases every waiter
immediately.

Callers must not: block the main thread waiting on an instrumentation
result; assume a submitted call executes immediately (it runs on the
next serviced frame, or inline only when submitted from the owner
thread itself); call `service_frame` from a background thread; retry
a TIMEOUT synchronously on the main thread; or expect `move`, `undo`
or `quit` tools, which never exist.
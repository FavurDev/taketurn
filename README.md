# TakeTurn

**Version:** `1.0.0` — see [CHANGELOG.md](https://github.com/FavurDev/taketurn/blob/main/CHANGELOG.md) (follows [Semantic Versioning](https://semver.org/)).

## What is TakeTurn

TakeTurn is a Python library for programmatic interaction, observation, and instrumentation of running desktop applications. It exposes a single synchronous public facade (`TakeTurn`) backed by a dedicated background asyncio runtime, typed error codes (`TT-001` through `TT-164`), per-target FIFO serialization, and deterministic run-package persistence.

## Key Capabilities

- **Window control (`tt.window`)** — enumerate windows, attach with explicit ownership, focus, send keyboard/mouse input (`key`, `type`, `hotkey`, `click`, `drag`, `scroll`), and release held inputs automatically on error or close.
- **Visual observation (`tt.observe`)** — capture client-area PNG screenshots with bounds, DPI scale, and renderability metadata.
- **Instrumentation (`tt.instrument`)** — connect to Model Context Protocol (MCP) servers (`taketurn[mcp]`) or accept outbound TakeTurn Instrumentation Contract (TTIC v1) WebSocket connections (`taketurn[ttic]`) through a single provider-neutral surface.
- **Ordered sequences (`tt.interact` / `tt.execute`)** — record mixed window and instrumentation steps, execute them deterministically with per-target locking, and persist RunPackage v1 bundles.
- **Run catalog, replay & media export (`tt.runs`)** — list, load, replay, and compare persisted runs with pre-flight schema-drift refusal, and export animated WebP (`taketurn[media]`) or MP4 (`ffmpeg`) animations via `tt.runs.export_animation` (WebP), `tt.runs.export_mp4` (MP4), or the `taketurn runs export` CLI.
- **Regression generation (`tt.regression`)** — emit deterministic pytest regression modules from recorded runs with failure evidence capture.
- **Session management (`tt.sessions`)** — create, inspect, dispatch to, and cleanly tear down active sessions.

## Installation

TakeTurn requires **Python >=3.13** and depends on `loguru` for structured logging.

```bash
pip install taketurn
```

### Optional Extras

| Extra | Install command | Dependencies | Purpose |
|---|---|---|---|
| Base | `pip install taketurn` | `loguru` | Core facade, window control, observation, sequences, runs, regression generation |
| `mcp` | `pip install "taketurn[mcp]"` | `mcp==2.2.0` | Model Context Protocol (MCP) instrumentation client |
| `ttic` | `pip install "taketurn[ttic]"` | `websockets`, `jsonschema` | TTIC v1 loopback WebSocket listener and schema validation |
| `media` | `pip install "taketurn[media]"` | `pillow` | Animated WebP export (`tt.runs.export_animation`, `taketurn runs export`) |
| `all` | `pip install "taketurn[all]"` | `mcp`, `websockets`, `jsonschema`, `pillow` | All optional Python extras |

For local development from a source checkout:

```bash
poetry install
poetry install --extras ttic
```

Optional system dependencies (not installed by pip): `ffmpeg` and `ffprobe` on `PATH` for MP4 export, and X11 client libraries (`libX11`, `libXtst`, `libXext`) on Linux X11. See [docs/platform.md](https://github.com/FavurDev/taketurn/blob/main/docs/platform.md).

### Rollout, Rollback & Yank Recovery

Publishing TakeTurn `1.0.0` is owner-triggered through the release workflow, which currently targets TestPyPI; `pip install taketurn` resolves from PyPI only once the owner has published the release. If a published release is yanked under PEP 592, pin the previous known-good version directly:

```bash
pip install taketurn==<prior_version>
```

## Quickstart

```python
# taketurn quick-start
from pathlib import Path
from taketurn import TakeTurn

tt = TakeTurn(storage_root=Path(".taketurn-quickstart"))
try:
    windows = tt.window.find_windows(title_contains="TestApp")
    session_id = tt.window.attach_window(title_contains=windows[0].title, assume_ownership=True)
    tt.window.focus(session_id)
    seq = tt.interact(session_id)
    seq.window.type_text("hello")
    seq.window.click({"x": 10, "y": 10})
    interaction = seq.run()
    result = tt.execute(interaction)
    observation = tt.observe.capture(session_id)
    print(observation.observation_id, observation.client_bounds)
    report = tt.window.close(session_id)
    print(report.session_id, report.already_closed)
finally:
    tt.shutdown()
```

Verify your local backend environment with the CLI:

```bash
taketurn --version
taketurn doctor --json
```

## Platform Support

| Platform | Backend | Status |
|---|---|---|
| Windows 10/11 | Win32 / GDI client-area capture | Verified |
| Linux X11 | X11 adapter (`libX11`, `libXtst`, `libXext`) | Verified on Xvfb only |
| Linux Wayland | `selkies-wayland` adapter | Experimental |
| macOS | None | Non-goal |

See [docs/platform.md](https://github.com/FavurDev/taketurn/blob/main/docs/platform.md) and [docs/known-limitations.md](https://github.com/FavurDev/taketurn/blob/main/docs/known-limitations.md) for full details and optional system dependencies.

## Running Examples

Runnable workflow examples live under [examples/](https://github.com/FavurDev/taketurn/blob/main/examples/):

- [examples/workflow_1_uninstrumented.py](https://github.com/FavurDev/taketurn/blob/main/examples/workflow_1_uninstrumented.py) — uninstrumented GUI session lifecycle
- [examples/workflow_2_mcp.py](https://github.com/FavurDev/taketurn/blob/main/examples/workflow_2_mcp.py) — MCP loopback instrumentation
- [examples/workflow_3_ttic.py](https://github.com/FavurDev/taketurn/blob/main/examples/workflow_3_ttic.py) — TTIC loopback instrumentation
- [examples/workflow_4_regression.py](https://github.com/FavurDev/taketurn/blob/main/examples/workflow_4_regression.py) — regression replay session lifecycle
- [examples/workflow_5_window.py](https://github.com/FavurDev/taketurn/blob/main/examples/workflow_5_window.py) — facade-only window input and observation
- [examples/workflow_6_sequence.py](https://github.com/FavurDev/taketurn/blob/main/examples/workflow_6_sequence.py) — facade-only ordered sequence workflow
- [examples/workflow_7_replay.py](https://github.com/FavurDev/taketurn/blob/main/examples/workflow_7_replay.py) — facade-only replay workflow
- [examples/workflow_9_ttic_reference.py](https://github.com/FavurDev/taketurn/blob/main/examples/workflow_9_ttic_reference.py) — TTIC loopback reference integration

## Running Tests

```bash
poetry run pytest
```

The default pytest configuration runs the headless suite (`not gui and not linux and not interactive and not contract_live and not selkies`). See [CONTRIBUTING.md](https://github.com/FavurDev/taketurn/blob/main/CONTRIBUTING.md) for lint, type-check, and platform-specific test commands.

## Architecture and Documentation Map

- [docs/index.md](https://github.com/FavurDev/taketurn/blob/main/docs/index.md) — User guide and API documentation index
- [docs/api.md](https://github.com/FavurDev/taketurn/blob/main/docs/api.md) — Public API reference
- [docs/platform.md](https://github.com/FavurDev/taketurn/blob/main/docs/platform.md) — Platform support matrix and system dependencies
- [docs/known-limitations.md](https://github.com/FavurDev/taketurn/blob/main/docs/known-limitations.md) — Known limitations and post-release deferrals
- [docs/development-history.md](https://github.com/FavurDev/taketurn/blob/main/docs/development-history.md) — Pre-1.0.0 development sprint history
- [docs/troubleshooting.md](https://github.com/FavurDev/taketurn/blob/main/docs/troubleshooting.md) — Troubleshooting and error recovery
- [docs/scope.md](https://github.com/FavurDev/taketurn/blob/main/docs/scope.md) and [docs/non-goals.md](https://github.com/FavurDev/taketurn/blob/main/docs/non-goals.md) — Product scope and non-goals
- [CONTRIBUTING.md](https://github.com/FavurDev/taketurn/blob/main/CONTRIBUTING.md), [CODE_OF_CONDUCT.md](https://github.com/FavurDev/taketurn/blob/main/CODE_OF_CONDUCT.md), and [SECURITY.md](https://github.com/FavurDev/taketurn/blob/main/SECURITY.md) — Community and security policies

## Error Taxonomy

All TakeTurn exceptions subclass `TakeTurnError` (`TT-001`) in [src/taketurn/errors.py](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/errors.py) and carry a stable `TT-nnn` code:

- `TT-001` — Base `TakeTurnError`
- `TT-010`–`TT-014` — Window discovery, focus, input, and capture errors
- `TT-070`–`TT-073` — Session lifecycle errors
- `TT-080`–`TT-083` — Storage and configuration errors
- `TT-090` — Capability unavailable on the current platform or backend
- `TT-100`–`TT-101` — Concurrency and cancellation errors
- `TT-110`–`TT-111` — Runtime bridge errors
- `TT-120`–`TT-127` — Sequence recording and execution errors
- `TT-130`–`TT-139` — Instrumentation (MCP / TTIC) errors
- `TT-140`–`TT-146` — Run package and replay errors
- `TT-150`–`TT-154` — Regression generation errors
- `TT-160`–`TT-164` — Media animation export errors

## See Also

- [User Guide Index](https://github.com/FavurDev/taketurn/blob/main/docs/index.md)
- [Window Control API](https://github.com/FavurDev/taketurn/blob/main/docs/window.md)
- [Changelog](https://github.com/FavurDev/taketurn/blob/main/CHANGELOG.md)

## License

MIT License — see [LICENSE](https://github.com/FavurDev/taketurn/blob/main/LICENSE).

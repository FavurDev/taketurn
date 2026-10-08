# TakeTurn

Programmatic interaction, observation, instrumentation, and regression testing for running GUI applications.

Python 3.13 | Poetry | MIT License | Windows & Linux

## What is TakeTurn?

TakeTurn is a standalone Python 3.13 library that interacts with, observes, instruments, records, and regression-tests running desktop applications.

- Operates as a reliable external controller without requiring modification or instrumentation of black-box target applications.
- Uses OS-native window discovery, targeted keyboard and mouse input injection, and client-area visual capture.
- Bridges physical GUI automation with semantic inspection: supports real Model Context Protocol (MCP) clients and lightweight WebSocket-based TakeTurn Instrumentation Contract (TTIC) endpoints.
- Solves core testing challenges: deterministic timing independent of caller latency, multi-session concurrency, Playwright-inspired execution evidence (screenshots, frame sequences, timeline manifests), and promotion of live sessions into pytest regression suites.

## Key Capabilities

- Safe Window Discovery & Ownership: locate windows by title substring, process name, or PID; enforce explicit window ownership before dispatching input.
- Physical Input Injection: key press/down/up, typed text, hotkey chords, click, drag, scroll, and held-input tracking with automatic cleanup on session close.
- Client-Area Observation: capture window-focused PNG screenshots, cropped observation regions, and grid-cell coordinate mapping without capturing background clutter.
- Dual Instrumentation:
  - Real MCP client supporting official Model Context Protocol 2026-07-28 transports (stdio, Streamable HTTP).
  - TTIC: lightweight JSON-RPC 2.0 WebSocket protocol with multi-language targets (C#, C++, Python, TS/JS, Java, Go, Rust).
- Deterministic Interaction Sequences: record ordered physical inputs, observations, and semantic calls with explicit `before_ms`/`after_ms` timing, executed locally under lock.
- Rich Execution Evidence: produces structured run directories containing manifest.json, timeline.json, step outcomes, diagnostics, and timestamped PNG frames.
- Concurrency & Session Isolation: multi-session registry managing independent session lifecycles, target locks, and cancellation scopes without global mutable state.

## Installation

Requires Python >= 3.13 (see `pyproject.toml`). Use Poetry (or standard pip in a venv).

Current version: 0.0.1. See [CHANGELOG.md](CHANGELOG.md) for release notes.

TakeTurn is currently in pre-release development and is not yet published to the public PyPI
registry. Install from local source or from locally built wheel artifacts.

TakeTurn adheres to Semantic Versioning 2.0.0 (SemVer). Breaking changes before
1.0.0 increment the MINOR version; patch releases increment PATCH with zero
breaking changes.

Base library (core window control, observation, sequences, MCP client):

```bash
git clone https://github.com/FavurDev/taketurn.git
cd taketurn
poetry install
```

Editable pip install inside a virtual environment:

```bash
pip install -e .
```

With optional TTIC WebSocket and schema validation dependencies:

```bash
poetry install --extras ttic
```

### Rollout, Rollback & Yank Recovery

Pre-release distributions are published to TestPyPI before any general release.
If a published release has critical flaws, maintainers yank the release on the
package index per PEP 592. Package managers (pip, Poetry) will not select yanked
versions unless specifically pinned.

Rollback runbook: if an installed version is yanked or defective, pin to the
previous known-good release:

```bash
pip install taketurn==<prior_version>
```

Or revert the version constraint in `pyproject.toml` and re-lock dependencies
(`poetry lock` followed by `poetry install`).

Declared dependencies (from `pyproject.toml`):

- `loguru`: project logging seam.
- `mcp == 2.2.0`: official Model Context Protocol SDK.
- `websockets >= 13.0, < 14.0` (optional extra `ttic`): TTIC loopback listener and client transport.
- `jsonschema >= 4.23, < 5.0` (optional extra `ttic`): protocol v1 schema conformance.

## Quickstart

Self-contained, copy-pasteable example using only public facade APIs from `src/taketurn/__init__.py`:

```python
from taketurn import TakeTurn

# 1. Initialize TakeTurn composition root with isolated storage directory
tt = TakeTurn(storage_root="./storage")

try:
    # 2. Discover visible application windows by title substring
    windows = tt.window.find_windows(title_contains="Calculator")
    if not windows:
        print("No matching window found; please open a target application.")
    else:
        # 3. Attach a safe session to the discovered window (short path also works)
        session_id = tt.window.attach(title_contains="Calculator")
        print(f"Attached session: {session_id}")

        # 4. Bring window to foreground and dispatch physical inputs
        tt.window.focus(session_id)
        tt.window.type(session_id, "42")
        tt.window.click(session_id, at={"x": 50, "y": 50})

        # 5. Capture a window-focused visual observation
        observation = tt.observe.capture(session_id, label="post_input")
        print(f"Captured observation {observation.observation_id}: "
              f"{observation.client_bounds.width}x{observation.client_bounds.height}")

        # 6. Close the session cleanly, releasing any held keys/buttons
        report = tt.sessions.close(session_id)
        print(f"Session closed: {report.session_id} (already_closed={report.already_closed})")
finally:
    # 7. Stop background runtime loop thread
    tt.shutdown()
```

Key idioms:

- Always shut down the runtime loop (wrap in try/finally with `tt.shutdown()`).
- `storage_root` owns session records, connection definitions, and run evidence.

## Running Examples

Runnable workflow scripts in `examples/`:

| Script | Description | Focus / Subsystem | Command |
|---|---|---|---|
| `examples/workflow_1_uninstrumented.py` | Uninstrumented GUI lifecycle | Window input, focus, capture, teardown | `poetry run python examples/workflow_1_uninstrumented.py` |
| `examples/workflow_2_mcp.py` | MCP loopback instrumentation | MCP client tools/resources against loopback fixture | `poetry run python examples/workflow_2_mcp.py` |
| `examples/workflow_3_ttic.py` | TTIC loopback instrumentation | In-process TTIC listener and client tool call | `poetry run python examples/workflow_3_ttic.py` |
| `examples/workflow_4_regression.py` | Regression replay session | Sequence replay and outcome comparison | `poetry run python examples/workflow_4_regression.py` |
| `examples/workflow_5_window.py` | Facade-only window control | Window observation, clicks, and coordinate service | `poetry run python examples/workflow_5_window.py` |
| `examples/workflow_6_sequence.py` | Interaction sequence & evidence | Sequence builder, execution, frame capture, evidence | `poetry run python examples/workflow_6_sequence.py` |
| `examples/workflow_7_replay.py` | Replay recorded runs | Replay recorded runs and compare outcomes | `poetry run python examples/workflow_7_replay.py` |
| `examples/workflow_9_ttic_reference.py` | TTIC loopback reference (see also TakeTurn arena demo `demos/taketurn_arena.py`) | Start listener, issue endpoint, await handshake, call tools, record run | `poetry run python examples/workflow_9_ttic_reference.py` |

By intent: record and capture new runs (workflows 1, 5, 6, 9/arena), instrument live targets (workflows 2, 3), replay and compare runs (workflows 4, 7).

Environment notes:

- Workflows 1 and 5 open an interactive window when a desktop is available.
- Workflows 2, 3, 4, and 6 can run headlessly with loopback or fake adapters.

## Running Tests

Run the test suite via pytest:

```bash
poetry run pytest tests/unit/
```

```bash
poetry run pytest tests/integration/
```

```bash
poetry run pytest tests/
```

Pytest marker discipline (matching `pyproject.toml` markers):

- `-m "not gui and not linux and not interactive and not contract_live"`: exclude interactive gui windows, linux/X11 deferred tests, interactive workflows, and live contract matrix tests.
- `gui`: interactive GUI tests requiring a visible desktop display session.
- `linux`: tests targeting Linux/X11 platform adapter (deferred to Phase 10).
- `windows`: tests targeting Windows Win32 / GDI adapter.
- `d3d`: Direct3D hardware-accelerated surface capture tests.
- `contract`: TTIC multi-language contract matrix tests (C#, C++, Java, Go, Rust, Python).
- `interactive`: interactive example workflows and desktop sessions.
- `contract_live`: live multi-language TTIC contract matrix tests requiring external toolchains.

## Architecture and Documentation Map

- [User guide index](docs/index.md): task-oriented walkthroughs for every facade namespace.
- [Window control](docs/window.md): discover, attach, focus, and send input.
- [Observation](docs/observe.md): screenshots, crops, and grid-cell mapping.
- [Instrumentation usage](docs/instrument.md): attach providers and call tools.
- [Sequences](docs/sequence.md): record ordered interactions and run them.
- [Sessions](docs/sessions.md): create, inspect, dispatch, and close sessions.
- [Instrumentation guide](docs/instrumentation.md): guide to MCP and TTIC instrumentation architecture.
- [TTIC v1 contract overview](docs/ttic-v1-contract.md): specification overview for the TakeTurn Instrumentation Contract.
- [Windows platform report](docs/discovery/windows-platform.md): platform investigation and capabilities on Windows.
- [Linux platform report](docs/discovery/linux-platform.md): platform investigation and capabilities on Linux/X11.
- [TTIC wire protocol](protocol/ttic-v1.md): full TTIC JSON-RPC 2.0 wire protocol specification.
- [TTIC JSON schema](protocol/ttic-v1.schema.json): formal JSON Schema for TTIC v1 frames.
- [TTIC worked examples](protocol/ttic-v1.examples.json): worked examples of registration, tool calls, and events.

## Error Taxonomy & Diagnostics

TakeTurn's typed exception taxonomy is defined in `src/taketurn/errors.py`:

- Base exception: `TakeTurnError` (code `TT-001`).
- Error code bands:
  - `TT-010..TT-014`: window discovery, ownership, focus, input, and observation errors.
  - `TT-070..TT-073`: storage root, containment, and schema errors.
  - `TT-080..TT-083`: session registry, lifecycle, and target errors.
  - `TT-090`: host capability unavailable / platform refusal.
  - `TT-100..TT-101`: MCP connection registry errors.
  - `TT-110..TT-111`: async runtime concurrency and shutdown errors.
  - `TT-120..TT-127`: interaction sequence errors (queue timeout, step limits, nested capture refusal, execution failure, stale frame refusal).
  - `TT-130..TT-139`: instrumentation errors (protocol unsupported, auth rejected, timeout, tool call failed).

## License

MIT License (see `pyproject.toml`).

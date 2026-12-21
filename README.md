# TakeTurn

Programmatic interaction, observation, instrumentation, and regression testing for running GUI applications.

Python 3.13 | Poetry | MIT License | Windows 10/11 verified; Linux X11 ENVIRONMENT_LIMITED (see Platform Support)

Status: Phase 6 in progress (Phase 4 complete; Phase 5 complete).

## What is TakeTurn?

TakeTurn is a standalone Python 3.13 library that interacts with, observes, instruments, records, and regression-tests running desktop applications through one synchronous facade (`TakeTurn` in `src/taketurn/__init__.py`).

- Operates as an external controller without requiring modification or instrumentation of black-box target applications.
- Uses OS-native window discovery, targeted keyboard and mouse input injection, and client-area visual capture.
- Bridges physical GUI automation with semantic inspection: supports real Model Context Protocol (MCP) clients and lightweight WebSocket-based TakeTurn Instrumentation Contract (TTIC) endpoints.
- Records deterministic interaction sequences with explicit timing, executes them under lock, persists run evidence, and promotes live sessions into pytest regression suites.

See [Scope](docs/scope.md) for what TakeTurn does and [Non-goals](docs/non-goals.md) for what it explicitly does not do.

## Key Capabilities

The six facade namespaces on `TakeTurn`:

- `tt.sessions`: create, inspect, dispatch, and close sessions (`docs/sessions.md`). Closing a session never terminates the target process.
- `tt.window`: discover, attach, focus, and send input — key press/down/up, typed text, hotkey chords, click, drag, scroll (`docs/window.md`).
- `tt.observe`: window-focused PNG screenshots, cropped observation regions, and grid-cell coordinate mapping (`docs/observe.md`).
- `tt.runs`: list, load, replay, and compare persisted run packages (`docs/runs.md`).
- `tt.instrument`: bind MCP and TTIC providers and call tools through a normalized surface (`docs/instrument.md`).
- `tt.regression`: generate pytest regression modules from recorded runs.

Sequences (`docs/sequence.md`) record ordered physical inputs, observations, and semantic calls with explicit `before_ms`/`after_ms` timing, executed locally under lock with structured run evidence (manifest.json, timeline.json, step outcomes, diagnostics, timestamped PNG frames).

## Installation

Requires Python >= 3.13 (see `pyproject.toml`). Use Poetry (or standard pip in a venv).

Current version: 0.0.1 (following [Semantic Versioning](https://semver.org/spec/v2.0.0.html); see [CHANGELOG.md](CHANGELOG.md)).

TakeTurn is currently in pre-release development and is not yet published to the public PyPI
registry. Install from local source or from locally built wheel artifacts.

Base library (core window control, observation, sequences; MCP instrumentation via optional extra taketurn[mcp]):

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

Once published, the install commands for the base package and optional extras are:

```bash
pip install taketurn
pip install "taketurn[mcp]"
pip install "taketurn[ttic]"
pip install "taketurn[all]"
```

Declared dependencies (from `pyproject.toml`):

- `loguru`: project logging seam.
- `mcp == 2.2.0` (optional extra `mcp`): official Model Context Protocol SDK.
- `websockets >= 13.0, < 14.0` (optional extra `ttic`): TTIC loopback listener and client transport.
- `jsonschema >= 4.23, < 5.0` (optional extra `ttic`): protocol v1 schema conformance.

### Rollout, Rollback & Yank Recovery

TakeTurn follows Semantic Versioning. In the event of a critical packaging or runtime defect in a published release, the affected version will be yanked from PyPI in accordance with PEP 592. Yanked versions remain downloadable for pinned dependencies but are excluded from installer resolution.

To roll back or pin to a known-working prior version:

```bash
pip install taketurn==<prior_version>
```

## Quickstart

Self-contained, copy-pasteable example using only public facade APIs from `src/taketurn/__init__.py`.
It attaches by explicit coordinates, sends input, captures an observation, records and runs a
sequence, then closes the session. Against a scripted adapter it runs with no desktop.

```python
from taketurn import TakeTurn

# taketurn quick-start: discover, attach, send input, capture an
# observation, run a recorded sequence, then close.
tt = TakeTurn(storage_root="./storage")

try:
    windows = tt.window.find_windows(title_contains="TestApp")
    print(f"Discovered {len(windows)} window(s)")
    session_id = tt.window.attach_window(title_contains="TestApp")

    tt.window.focus(session_id)
    tt.window.type(session_id, "42")
    tt.window.click(session_id, at={"x": 50, "y": 50})

    observation = tt.observe.capture(session_id, label="post_input")
    print(f"Captured observation {observation.observation_id}: "
          f"{observation.client_bounds.width}x{observation.client_bounds.height}")

    builder = tt.interact(session_id)
    builder.window.type_text("42")
    builder.window.click(at={"x": 50, "y": 50})
    builder.observe.screenshot(label="post_input")
    builder.wait(10)
    interaction = builder.run()
    result = tt.execute(interaction)
    print(f"Sequence status={result.status} failing_operation_id={result.failing_operation_id}")

    report = tt.sessions.close(session_id)
    print(f"Session closed: {report.session_id} (already_closed={report.already_closed})")
finally:
    tt.shutdown()
```

Key idioms:

- Always shut down the runtime loop (wrap in try/finally with `tt.shutdown()`).
- `storage_root` owns session records, connection definitions, and run evidence; an invalid root raises `TT-070`.
- A selector that matches nothing raises `TT-010`; input outside the safe client bounds raises `TT-013`.

## Platform Support

| Platform | Backend | Verdict |
|---|---|---|
| Windows 10/11 | Win32 / GDI client-area capture | Verified on this host |
| Linux X11 | X11 adapter | ENVIRONMENT_LIMITED — pending remote CI evidence; no PASS verdict claimed without a remote CI run URL |
| Linux Wayland | Wayland | Limited — compositor restrictions apply; see `docs/platform.md` |
| macOS | None | Non-goal — no adapter and none planned; see `docs/non-goals.md` |

Full matrix with honest verdicts: [Platform support](docs/platform.md).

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
- [Scope](docs/scope.md): what TakeTurn does.
- [Non-goals](docs/non-goals.md): what TakeTurn explicitly does not do.
- [Platform support](docs/platform.md): support matrix with honest verdicts.
- [Troubleshooting](docs/troubleshooting.md): common failures and recovery hints.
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

## Error Taxonomy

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

Common codes you will meet first: `TT-010` (no window matches the selector), `TT-011`
(operation targets a window the session does not own), `TT-013` (input rejected),
`TT-014` (observation failed), `TT-070` (invalid storage root), `TT-090` (capability
unavailable on this host), `TT-130` (instrument unavailable, e.g. missing `mcp` extra),
`TT-131` (non-loopback endpoint rejected by policy), `TT-134` (TTIC authentication
rejected). See [Troubleshooting](docs/troubleshooting.md) for recovery hints.

## Where to find things

- **Integrate your own app over MCP or TTIC**: [Integrate your own app](demos/2048game/taketurn-demo/docs/integration-guide.md#integrate-your-own-app)
- **Reproduce a showcase clip**: [Reproduce a clip](demos/2048game/taketurn-demo/docs/integration-guide.md#reproduce-a-clip) — [01](demos/2048game/taketurn-demo/docs/integration-guide.md#clip-01), [02](demos/2048game/taketurn-demo/docs/integration-guide.md#clip-02), [03](demos/2048game/taketurn-demo/docs/integration-guide.md#clip-03), [04](demos/2048game/taketurn-demo/docs/integration-guide.md#clip-04), [05](demos/2048game/taketurn-demo/docs/integration-guide.md#clip-05), [06](demos/2048game/taketurn-demo/docs/integration-guide.md#clip-06), [07](demos/2048game/taketurn-demo/docs/integration-guide.md#clip-07), [08](demos/2048game/taketurn-demo/docs/integration-guide.md#clip-08), [09](demos/2048game/taketurn-demo/docs/integration-guide.md#clip-09), [10](demos/2048game/taketurn-demo/docs/integration-guide.md#clip-10), [11](demos/2048game/taketurn-demo/docs/integration-guide.md#clip-11), [12](demos/2048game/taketurn-demo/docs/integration-guide.md#clip-12)
- **Commands not executed live**: [Not-executed register](demos/2048game/taketurn-demo/docs/integration-guide.md#commands-not-executed-live)
- **Clip manifest**: [Clip manifest](demos/2048game/taketurn-demo/clips/MANIFEST.md)
- **User guide index**: [docs/index.md](docs/index.md)
- **2048 game README**: [demos/2048game/README.md](demos/2048game/README.md)

## 2048 demo integration guide

- [2048 demo harness README](demos/2048game/taketurn-demo/README.md) — `taketurn-demo` package overview, setup, test suites (Sub-suites 4–6), 12 clip scripts, and secret scan.
- [2048 instrumentation integration guide](demos/2048game/taketurn-demo/docs/integration-guide.md) — shipped MCP adapter and TTIC bridge enablement, tool/resource catalog, frozen error codes, limits and timeouts, Sub-suite 2–6 commands, and all 12 clip-script commands (POSIX and PowerShell).
- [2048 demo findings](demos/2048game/taketurn-demo/docs/findings.md) — observed platform and instrumentation findings.
- [2048 regression patches](demos/2048game/taketurn-demo/regressions/README.md) — throwaway regression patches (`patch-1`, `patch-2`, `patch-3`) used by Sub-suite 6 and clips 08–09.
- [Generated regression edits log](demos/2048game/taketurn-demo/tests/generated/EDITS.md) — re-pointing audit log and E1–E4 edit definitions.
- [Linux X11 route probe record](demos/2048game/taketurn-demo/docs/evidence/phase-5-linux/linux-route-record.md) — ordered Linux X11 route probe verdict.
- [2048 autoplayer replays](demos/2048game/taketurn-demo/autoplayer/replays/README.md) — committed autoplayer replay artifacts and playback notes.
- [2048 demo harness docs](demos/2048game/taketurn-demo/docs/) — the integration guide plus the historical Phase 1 spike discovery notes: [Discovery](demos/2048game/taketurn-demo/docs/discovery.md).

## See Also

- [User guide index](docs/index.md): task-oriented walkthroughs for every facade namespace.
- [Window control](docs/window.md): discover, attach, focus, and send input.
- [Observation](docs/observe.md): screenshots, crops, and grid-cell mapping.
- [Instrumentation usage](docs/instrument.md): attach providers and call tools.
- [Sequences](docs/sequence.md): record ordered interactions and run them.
- [Sessions](docs/sessions.md): create, inspect, dispatch, and close sessions.
- [Runs and Replay](docs/runs.md): inspect run packages, replay interactions, and compare executions.
- [Regression](docs/regression.md): generate pytest regression modules from recorded runs.

## License

MIT License (see `pyproject.toml`).
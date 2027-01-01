<h1 align="center"><img src="https://raw.githubusercontent.com/FavurDev/taketurn/main/docs/img/taketurn.svg" width="38" height="38" align="absmiddle" alt=""> TakeTurn</h1>

<p align="center">
  <strong>Your coding agent plays and tests your game</strong><br>
  Game playtesting, desktop automation and regression testing in Python.<br>
  Send native input, query app state and capture screenshots in one replayable Python test.
</p>

<p align="center">
  <a href="https://github.com/FavurDev/taketurn/blob/main/pyproject.toml"><img src="https://raw.githubusercontent.com/FavurDev/taketurn/main/docs/img/python.svg" alt="Python 3.13+"></a>
  <a href="https://github.com/FavurDev/taketurn/blob/main/protocol/ttic-v1.md"><img src="https://raw.githubusercontent.com/FavurDev/taketurn/main/docs/img/ttic.svg" alt="TTIC v1"></a>
  <a href="https://github.com/FavurDev/taketurn/blob/main/LICENSE"><img src="https://raw.githubusercontent.com/FavurDev/taketurn/main/docs/img/license.svg" alt="License MIT"></a>
</p>

<p align="center">
  <a href="#quickstart"><strong>Quickstart</strong></a> ·
  <a href="https://favurdev.github.io/taketurn/">Docs</a> ·
  <a href="https://github.com/FavurDev/taketurn/blob/main/docs/api.md">API</a> ·
  <a href="https://github.com/FavurDev/taketurn/tree/main/src/taketurn">Source</a> ·
  <a href="#platform-support">Platforms</a> ·
  <a href="#running-tests">Tests</a>
</p>

## Integrate TakeTurn

**For a new project**, [get a full game kickoff prompt](<https://taketurn.favur.dev/make>).

**For an existing project**, open your coding agent in the project folder and paste this prompt.

```text
setup and integrate taketurn https://taketurn.favur.dev/llms.txt
```

Your agent installs [`taketurn-host`](https://github.com/FavurDev/taketurn/tree/main/packages/host), adds one small file to your game, and starts to play. There are ready-made files for the browser, Godot 4, Rust, Python, C#, C++, Java and Go. [Every engine](https://github.com/FavurDev/taketurn/blob/main/packages/endpoint/ENGINES.md)

![A boss fight. The hero's health drops to 60, the rule "When I am hurt, get the health pack" lights up, the keys light, and the hero runs for a health pack.](https://github.com/FavurDev/taketurn/raw/main/docs/assets/readme/read-rule-press.webp)

**In a game that never stops, it plays by rules.** Your agent writes a short script once. The host reads your game's live values, takes the first rule that applies and presses the keys, with no agent running.

```python
from taketurn_host import rule, do, nearest, toward

@rule("When health is low, get a health pack", first=True)
def heal(s):
    if s.player.health < 40 and s.packs:
        return do.move(toward(s.player, nearest(s.player, s.packs)))
```

**In a game with turns, it can play live.** Your agent stays in the match and decides each move itself.

Every attempt is saved with its values, its keys and how it ended, so your agent can read why it lost, change one rule and try again.

[Guides](https://taketurn.favur.dev/docs/) · [Write a script](https://taketurn.favur.dev/docs/scripts) · [Play live](https://taketurn.favur.dev/docs/live) · [Host commands](https://github.com/FavurDev/taketurn/tree/main/packages/host#commands)

## What is TakeTurn?

Under the host is a Python library, and you can use it by itself to test a desktop game or app. TakeTurn exposes native input, application tools and screenshots through a [typed Python API](https://github.com/FavurDev/taketurn/blob/main/docs/api.md). This [2048 example](https://github.com/FavurDev/taketurn/blob/main/demos/2048game/taketurn-demo/tests/generated/test_regress_double_merge.py) starts with an attached game window, a row of `[2, 2, 4, 0]` and a `get_state` tool.

```python
from taketurn import TakeTurn, resolve_pointer

def check_left_move(tt: TakeTurn, session_id: str) -> str:
    seq = tt.interact(session_id, max_steps=3, max_runtime_ms=5000)
    seq.window.key("left", after_ms=200)
    seq.instrument.call("get_state", {}, timeout_ms=2000)
    seq.observe.screenshot(label="after-left")

    result = tt.execute(seq.run())
    state = result.steps[1].value
    tile = resolve_pointer(state, "/structured/board/0/0")
    assert tile == 4, f"expected 4, got {tile} in run {result.run_id}"
    return result.run_id
```

`seq.run()` freezes the steps. `tt.execute()` runs them. The assertion reads the game's response from step 2. Step 3 saves a PNG for debugging.

**All three steps can succeed and the test can still fail.** Pressing Left should merge the first pair of tiles once. This [deliberate regression](https://github.com/FavurDev/taketurn/blob/main/demos/2048game/taketurn-demo/regressions/01-double-merge.diff) merges the resulting 4 again.

```diff
- [8, 0, 0, 0]   double merge
+ [4, 4, 0, 0]   expected slide
```

In our Windows test run, all three tests passed on the original build. Only the [double-merge test](https://github.com/FavurDev/taketurn/blob/main/demos/2048game/taketurn-demo/tests/generated/test_regress_double_merge.py) failed on the patched build. The full test loads and reads the board before moving, so the report places the failed check at step 4.

<details>
<summary>How to adapt this test to another app</summary>

Use a [window session](https://github.com/FavurDev/taketurn/blob/main/docs/window.md) for native input and screenshots. To assert on live values, attach an [MCP or TTIC provider](https://github.com/FavurDev/taketurn/blob/main/docs/instrumentation.md) and use the tool name and response fields your app exposes. The 200 ms delay belongs to this demo. Prefer an explicit readiness signal when the app provides one.

</details>

## Key Capabilities

Calls are synchronous. A background asyncio loop runs each sequence. The [result types](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/sequence/results.py) distinguish run status from step status. Inspect `result.steps` for `ok`, `failed` or `not_executed`, the returned value, timestamps, an optional artifact reference and the error code.

| API | What the code implements |
|---|---|
| [`tt.window`](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/facades/window_facade.py) | Find and attach by title, process name or PID. Send keys, holds, hotkeys, text, clicks, drags and scrolls. |
| [`tt.observe`](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/facades/observe_facade.py) | Capture client-area PNGs with bounds and DPI metadata. Pixel comparison belongs in your test. |
| [`tt.instrument`](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/facades/instrument_facade.py) | List tools and resources, call a tool or read a resource through MCP or TTIC. |
| [`tt.interact` and `tt.execute`](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/sequence/executor.py) | Order operations, apply timing and enforce a step limit and runtime budget. The defaults are 256 steps and 60 seconds including queue time. |
| [`tt.runs`](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/facades/runs_facade.py) | List, load and replay stored interactions. Compare a run with its own replay or export captured frames. |
| [`tt.regression`](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/regression/generator.py) | Generate pytest modules from eligible runs, explicit expectations and target bindings. [How the demo binds a live target](https://github.com/FavurDev/taketurn/blob/main/demos/2048game/taketurn-demo/tests/generated/EDITS.md). |
| [`tt.sessions`](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/facades/sessions_facade.py) | Track session state and release owned input on close. The application remains running. |

## Installation

**To let an agent play your game**, install the host with [uv](https://docs.astral.sh/uv/). It runs on Python 3.13 to 3.15 and brings the library with it.

```sh
uv tool install --python 3.13 taketurn-host
```

**To write tests in Python**, install the library in a virtual environment with **Python 3.13+**. The base package requires only `loguru`.

```sh
python -m pip install taketurn
taketurn --version
```

From a checkout, use `.` in place of `taketurn`, here and in the commands below, as in `python -m pip install ".[ttic]"`.

| PyPI extra | When to add it |
|---|---|
| `python -m pip install "taketurn[mcp]"` | TakeTurn acts as a Model Context Protocol client for an existing server. |
| `python -m pip install "taketurn[ttic]"` | Your app connects to a local TakeTurn Instrumentation Contract v1 WebSocket listener. |
| `python -m pip install "taketurn[media]"` | Export WebP with Pillow. MP4 also requires `ffmpeg` and `ffprobe`. |
| `python -m pip install "taketurn[all]"` | Install all Python extras. |

## Quickstart

**Try replay without a display.** Run the [replay example](https://github.com/FavurDev/taketurn/blob/main/examples/workflow_7_replay.py) from a checkout with Poetry. It records three operations against a simulated target, then replays them in a fresh session.

```sh
poetry install
poetry run python examples/workflow_7_replay.py
```

Look for these two lines in the comparison output.

```text
[WORKFLOW 7] Comparison verdict: equivalent=True
[WORKFLOW 7] Comparison differences count=0
```

The final `TT-081` is intentional. The script tries to replay into a session it already closed.

### Platform support

| System | `taketurn-host` | The library by itself |
|---|---|---|
| Windows 10/11 | Web and desktop games | Win32 input and GDI capture |
| Linux | Web and desktop games, on x64 with X11, or Wayland with XWayland | X11, verified on Xvfb only. Selkies Wayland is experimental |
| macOS 13 or later | Web games, in TakeTurn's own window, on Apple silicon and Intel | Live values over MCP or TTIC. No adapter for keys and pictures of desktop windows |

Before each release, both packages are installed on Windows, Linux, an Apple silicon Mac and an Intel Mac, and a web game is played there with real keys. Linux runs on a screen in memory.

[What the host needs](https://github.com/FavurDev/taketurn/tree/main/packages/host#what-it-needs) · [Library support in full](https://github.com/FavurDev/taketurn/blob/main/docs/platform.md) · [Backend limitations](https://github.com/FavurDev/taketurn/blob/main/docs/known-limitations.md)

<details>
<summary>Capture a live test window by title and process ID</summary>

On a supported desktop, run `taketurn doctor --json` first. Use an app you control and test data. Open one window titled exactly `TestApp`, or change `title`. The example opts into ownership, captures the client area and writes under `.taketurn-quickstart`. It sends no keyboard or pointer input.

```python
# taketurn quick-start
from pathlib import Path
from taketurn import TakeTurn

title = "TestApp"
tt = TakeTurn(storage_root=Path(".taketurn-quickstart"))
try:
    matches = tt.window.find_windows(title_contains=title)
    if len(matches) != 1 or matches[0].title != title:
        raise SystemExit("Open exactly one test window with the chosen title.")
    session_id = tt.window.attach_window(
        title_contains=title,
        process_id=matches[0].process_id,
        assume_ownership=True,
    )
    try:
        steps = tt.interact(session_id)
        steps.observe.screenshot(label="start")
        result = tt.execute(steps.run())
        if result.status != "completed":
            raise RuntimeError(f"Capture failed at {result.failing_operation_id}")
        print("Run", result.status, result.run_id, result.evidence_dir)
        observation = tt.observe.capture(session_id)
        print("Capture", observation.observation_id, observation.client_bounds)
    finally:
        report = tt.window.close(session_id)
        print("Session", report.session_id, "already closed?", report.already_closed)
finally:
    tt.shutdown()
```

Closing the session leaves the target process running. Inspect saved images and typed text before sharing a run.

</details>

## Running Examples

Run these from the checkout root in the environment with the indicated dependencies.

| Example | What to inspect |
|---|---|
| [Ordered inputs](https://github.com/FavurDev/taketurn/blob/main/examples/workflow_6_sequence.py) | Builder calls, step order and returned values |
| [Record and replay](https://github.com/FavurDev/taketurn/blob/main/examples/workflow_7_replay.py) | Catalog lookup, replay linkage and comparison |
| [TTIC reference](https://github.com/FavurDev/taketurn/blob/main/examples/workflow_9_ttic_reference.py) | Run `poetry install --extras ttic` then `poetry run python examples/workflow_9_ttic_reference.py`. The fixture reports `{'sum': 42}` and verifies a saved run. |
| [Live Tk window](https://github.com/FavurDev/taketurn/blob/main/examples/workflow_5_window.py) | Requires Tk and a supported display. Opens a window, takes focus, types, clicks and captures an image. Use a test desktop. |

[Simulated window](https://github.com/FavurDev/taketurn/blob/main/examples/workflow_1_uninstrumented.py) · [MCP loopback](https://github.com/FavurDev/taketurn/blob/main/examples/workflow_2_mcp.py) · [TTIC loopback](https://github.com/FavurDev/taketurn/blob/main/examples/workflow_3_ttic.py) · [Regression replay](https://github.com/FavurDev/taketurn/blob/main/examples/workflow_4_regression.py)

## Architecture and Documentation Map

Follow a call to `seq.window.key("left")` through the [Python package](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/__init__.py).

| Stage | Source | What to look for |
|---|---|---|
| Build | [Builder](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/sequence/builder.py) → [Interaction](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/sequence/model.py) | `run()` returns a snapshot. The target has received no input yet. |
| Execute | [Executor](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/sequence/executor.py) → [Dispatcher](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/sequence/dispatch.py) | Sequences for the same target queue in FIFO order within a shared coordinator. |
| Send input | [Window target](https://github.com/FavurDev/taketurn/tree/main/src/taketurn/window/target) → [Platform adapters](https://github.com/FavurDev/taketurn/tree/main/src/taketurn/window/adapters) | The adapter translates the requested key into native input. |
| Save and replay | [Evidence writer](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/sequence/evidence.py) → [Replay](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/sequence/replay.py) | Look up the recorded steps by run ID and compare a fresh execution with the original. |

[Guide index](https://github.com/FavurDev/taketurn/blob/main/docs/index.md) · [Window API](https://github.com/FavurDev/taketurn/blob/main/docs/window.md) · [Session protocol](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/session_target.py) · [TTIC implementation guide](https://github.com/FavurDev/taketurn/blob/main/docs/ttic/authoring-guide.md) · [Run format](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/sequence/package.py)

## Error Taxonomy

Catch `TakeTurnError` and branch on `code`.

| Code | What happened | What to inspect |
|---|---|---|
| `TT-010` | The window selector found zero or multiple matches. | Check the title and process ID with `tt.window.find_windows()`. |
| `TT-120` | The lock wait expired. | Check for another sequence using the same target. |
| `TT-125` | A step failed. | Read `cause_code` and the partial `result`. Check `cleanup_issues` separately. |

[Error definitions](https://github.com/FavurDev/taketurn/blob/main/src/taketurn/errors.py) · [Troubleshooting](https://github.com/FavurDev/taketurn/blob/main/docs/troubleshooting.md)

## Running Tests

```sh
poetry run pytest tests/unit/test_sequence_executor.py
poetry run pytest tests/integration/test_record_persist_replay_identity.py
poetry run pytest
```

The first two commands exercise failure cleanup and a record → reload → replay round trip. The default suite excludes tests marked `gui`, `linux`, `interactive`, `contract_live` or `selkies`.

### Rollout, Rollback & Yank Recovery

Version `1.0.1` follows [Semantic Versioning](https://github.com/FavurDev/taketurn/blob/main/docs/versioning.md). See the [CHANGELOG](https://github.com/FavurDev/taketurn/blob/main/CHANGELOG.md) and [release procedure](https://github.com/FavurDev/taketurn/blob/main/docs/releasing.md). After a [PEP 592](https://peps.python.org/pep-0592/) yank, replace the placeholder in `python -m pip install taketurn==<prior_version>` with a known working version if available.

## License

[MIT](https://github.com/FavurDev/taketurn/blob/main/LICENSE) · [Contributing](https://github.com/FavurDev/taketurn/blob/main/CONTRIBUTING.md) · [Code of conduct](https://github.com/FavurDev/taketurn/blob/main/CODE_OF_CONDUCT.md) · [Security policy](https://github.com/FavurDev/taketurn/blob/main/SECURITY.md)

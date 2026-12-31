# Troubleshooting

[Installation](#check-the-installation) · [Window control](#the-app-does-not-respond) · [MCP and TTIC](#the-agent-cannot-read-app-state) · [Sequences](#a-sequence-stops) · [Replay](#a-run-is-missing-or-replay-fails) · [Regression](#a-generated-test-will-not-run) · [Export](#export-fails)

## Check the installation

Run these commands with the Python interpreter that runs your tests. They do not send input to a window.

```sh
python --version
python -m taketurn --version
python -m taketurn doctor --json
```

- **Python cannot import TakeTurn.** Use Python 3.13 or later. In a checkout, run `python -m pip install .` from the repository root with your virtual environment active. If you installed with Poetry, use `poetry run python` for the checks above.
- **The shell cannot find `taketurn`.** If `python -m taketurn --version` prints the installed version, the package is available to that interpreter. Use `python -m taketurn` for CLI commands or activate the environment containing the console script.
- **Doctor reports `"ok": false`.** Look for a critical entry with `"ok": false` under `probes`. Check its `detail` and the detected `backend` against [platform support](platform.md). Exit code 2 with a usage message instead of JSON can mean a missing `--json` flag.
- **A Selkies desktop is reported as `unknown`.** Run the command as the desktop's own user (`abc`) inside the container. TakeTurn does not use its X11 backend there instead, because that one cannot tell who receives the input. From Selkies 2.3 on the desktop also needs [some settings](platform.md#selkies-wayland-experimental-boundary). The report names the one that is missing.
- **Desktop operations are unavailable (`TT-090`).** Check the required capability in the doctor report. For a display-free check, try the [headless quickstart](../README.md#quickstart). From a checkout, `python examples/workflow_7_replay.py` should print `equivalent=True` and `differences count=0`. The final `TT-081` is an intentional attempt to replay into a closed session.

## The app does not respond

A passing doctor check confirms backend detection. Window selection, focus and input can still fail. Use a test app and synthetic data. The [live window example](../examples/workflow_5_window.py) opens a Tk window, takes focus, types, clicks and captures the client area.

| Symptom | What to check |
|---|---|
| No match or too many matches (`TT-010`) | Inspect `tt.window.find_windows(title_contains=title)`. Check the returned titles and process IDs. Narrow the selector to one window before calling `attach_window`. |
| The session has no matching window (`TT-011`) | If the app recreated its window, close the old session and attach to the current window. |
| Focus or input fails (`TT-012`, `TT-013`) | Bring the test window to the active desktop. Check the input arguments. On Windows, run the test app and controller at the same normal privilege level. |
| Capture fails (`TT-014`) | Restore the window and check its client bounds. Try `tt.observe.capture(session_id)` before introducing a crop or grid. |
| Input was sent, but its arrival is not proven (`TT-017`) | Do not send it again yet. Observe the window, see what the action did and go on from there. `exc.status` says `uncertain`, `misdelivered` or `partial`, and `exc.confirmed_steps` how much arrived. |
| The shared keyboard and pointer are busy (`TT-018`) | On Selkies Wayland all sessions share them. Try again. If it stays busy, let the other session finish, or let go of a key that it holds down. |
| Session is unknown or closed (`TT-080`, `TT-081`) | Use the ID returned by the current client. Open a fresh session after leaving a `with tt.open(target)` block. |

[Window selection](window.md) · [Observation](observe.md) · [Session lifecycle](sessions.md)

## The agent cannot read app state

| Symptom | What to check |
|---|---|
| Unknown MCP connection (`TT-100`) | List the registered names using `[c.name for c in tt.connections.list_masked()]`. Register the connection in the same storage root before calling `attach_mcp`. |
| Duplicate MCP connection (`TT-101`) | Look up the existing definition with `tt.connections.get_by_name(name)` and reuse it if it matches. |
| Provider unavailable (`TT-130`) | Check the exception reason. For a missing dependency, run `python -m pip install ".[mcp]"` or `python -m pip install ".[ttic]"` from the checkout root. |
| Endpoint refused (`TT-131`) | For TTIC, start the listener on loopback with `tt.instrument.start_ttic_listener()`. Pass the URL from `tt.instrument.ttic_endpoint(session_id)` to the app. |
| TTIC authentication fails (`TT-134`) | Use the session ID, URL and token from the same endpoint. Pass the token privately to the test app and keep it out of logs. |
| Registration times out (`TT-137`) | Check that the app started and connected to the active listener before increasing `timeout_ms` on `await_ttic`. |
| A tool reports failure (`TT-138`) | Check the tool name and arguments against `tt.instrument.list_tools(session_id)`. Direct `call` returns a result with `is_error` by default. Passing `raise_on_error=True` turns a tool-reported failure into this exception. |

[Connect an app](instrumentation.md) · [Tool and resource calls](instrument.md) · [TTIC examples](ttic/authoring-guide.md)

## A sequence stops

For a failed step (`TT-125`), start with `exc.cause_code` and `exc.operation_id` on the `SequenceStepError`. If `exc.result` is present, inspect its `steps` and `cleanup_issues`. Earlier steps may have changed the app. Reset the fixture before replaying.

| Symptom | What to check |
|---|---|
| The sequence waited too long for a lock (`TT-120`) | Check `exc.target_key` and `exc.waited_ms`. Look for a competing interaction on the same target. Queue time counts toward the runtime budget. |
| Too many steps (`TT-121`) | Split the interaction or set `max_steps` when calling `tt.interact`. The default is 256. A hold includes separate press, wait and release operations. |
| Another builder is still open (`TT-122`) | Finish the first builder with `seq.run()` or release it with `seq.discard()`. |
| The runtime budget expired (`TT-123`) | Check explicit waits and tool timeouts before changing `max_runtime_ms`. The default is 60,000 ms. |
| Execution finished but evidence is missing (`TT-126`) | Inspect the evidence entry in `result.cleanup_issues`. Check free space and write access under the configured storage root. |

[Sequence guide](sequence.md) · [Executor](../src/taketurn/sequence/executor.py)

## A run is missing or replay fails

**Check the storage directory first.** The CLI uses `.taketurn` under the current directory by default. If the Python client used a different root, pass that directory to `taketurn runs export` with `--storage-root`.

To inspect a catalog, set `root` to the same directory your test used. This example checks that the directory exists before opening a client. It prints saved run IDs, statuses and step counts without replaying anything.

```python
from pathlib import Path
from taketurn import TakeTurn

root = Path(".taketurn").resolve()
if (root / "runs").is_dir():
    tt = TakeTurn(storage_root=root)
    try:
        runs = tt.runs.list()
        print("Saved runs", len(runs))
        for run in runs:
            print(run.run_id, run.status, run.step_count)
    finally:
        tt.shutdown()
else:
    print("No runs directory under", root)
```

| Symptom | What to check |
|---|---|
| Storage cannot open (`TT-070`) | Choose a writable directory. Check the resolved path if you used a relative name. |
| Unknown run (`TT-145`) | Use a real `run_id` from the catalog. A session ID or interaction ID identifies a different object. The headless quickstart deletes its temporary directory when it exits. |
| A run directory exists but will not load (`TT-144`) | The catalog skips incomplete or corrupt entries. Call `tt.runs.load(run_id)` directly and inspect the exception's `part` and `reason`. Restore the complete package or record a new run. |
| Replay refuses the provider (`TT-142`, `TT-143`) | Check the app version, provider schema and target bindings. Attach the required provider. Record again if the schema change was intentional. |
| Comparison raises `ValueError` | Pass the original run ID and its own replay result to `tt.runs.compare`. Verify that `replay.source_run_id` matches the original. |

[Record and replay](runs.md) · [Run catalog](../src/taketurn/sequence/catalog.py)

## A generated test will not run

- **Unexpected keyword `run_id`.** Pass the run ID or package as the first argument to `tt.regression.generate`. Supply `expectations`, `targets` and `output_path`. Run the generated file with `tt.regression.run_regression(generated.output_path)`.
- **Ineligible run or invalid expectation (`TT-151`, `TT-152`).** Use a completed run with at least one step and at least one expectation. Match each target binding and count expectation steps from 1.
- **Output refused (`TT-154`).** Create the parent directory first and choose a `.py` path outside the storage root's `runs` directory.
- **The runner reports a failure.** Inspect `passed`, `tests_run` and `failures`. Run tests requiring pytest fixtures through pytest.

[Regression guide](regression.md) · [Generator checks](../src/taketurn/regression/generator.py)

## Export fails

- **Encoder missing (`TT-161`).** In a checkout, install Pillow with `python -m pip install ".[media]"`. For MP4, run `ffmpeg -version` in the same shell. Check `ffprobe -version` if the MP4 integration tests skip output verification.
- **No frames or invalid input (`TT-162`).** Confirm the run ID and check for saved `seq.observe.screenshot(...)` steps. Remove label filters and try the `github` preset for WebP or `x` for MP4.
- **File exceeds the budget (`TT-163`).** Select fewer frames or record a shorter sequence.
- **Output failed verification (`TT-164`).** Check the error reason and output directory. If the WebP duration check failed, retry with several distinct frames.

[Media export](media.md) · [CLI and API reference](api.md)

## Reporting a problem

Include the TakeTurn and Python versions, operating system, backend, exact error code, minimal reproduction and expected and observed results. Review diagnostics for local paths and private data. Leave tokens, typed text and unredacted screenshots out of public reports. Follow the [security policy](../SECURITY.md) for a suspected vulnerability.

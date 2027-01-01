# TakeTurn user guide

**Python 3.13+** · [API reference](api.md) · [Platform support](platform.md) · [Troubleshooting](troubleshooting.md) · [1.0.1 release notes](release-notes/v1.0.1.md)

**For a new project**, [get a full game kickoff prompt](<https://taketurn.favur.dev/make>).

**For an existing project**, [copy the setup prompt](../README.md#integrate-taketurn) or read the [agent instructions](<https://taketurn.favur.dev/llms.txt>).

## Try replay without a display

From the root of a TakeTurn checkout, run these commands in a virtual environment. The [example](../examples/workflow_7_replay.py) uses a simulated target and temporary storage. It sends no input to your desktop.

```sh
python -m pip install .
python examples/workflow_7_replay.py
```

The script records three operations, replays them in a new session and compares the two runs. Look for these lines.

```text
[WORKFLOW 7] Comparison verdict: equivalent=True
[WORKFLOW 7] Comparison differences count=0
```

The final `TT-081` is intentional. The example tries to replay into a closed session. If you already installed TakeTurn and have no checkout, the [runs guide](runs.md) includes a self-contained example.

## Choose a task

| Task | What you need | What to check |
|---|---|---|
| [Open and close a session](sessions.md) | Base package | The session count rises to one, then falls to zero. |
| [Build an interaction](sequence.md) | Base package | Three ordered steps finish with status `ok`. |
| [Record and replay](runs.md) | Base package | The original and replay both complete and the comparison reports zero differences. |
| [Turn a run into a test](regression.md) | Base package | One expectation passes. Changing the expected value makes the second test fail. |
| [Call an MCP tool](instrument.md) | `taketurn[mcp]` | A local server echoes `hi`. |
| [Read live state over TTIC](../examples/workflow_9_ttic_reference.py) | Checkout with `taketurn[ttic]` | The Python fixture reports `{'sum': 42}` and the example reloads a saved run. |
| [Export a recording](media.md) | `taketurn[media]` | Open the WebP, poster PNG and JSON metadata for the same run. |

For example, install TTIC from a checkout with `python -m pip install ".[ttic]"` and run `python examples/workflow_9_ttic_reference.py`. See [installation](../README.md#installation) for the other extras.

## Drive a real window

Run `taketurn doctor --json` and check [desktop support](platform.md) first. On a test desktop with Tk installed, `python examples/workflow_5_window.py` opens a [demo window](../examples/workflow_5_window.py), takes focus, types, clicks and captures a screenshot.

- [Window control](window.md) covers discovery, attachment and input. Use `assume_ownership=True` only for a test window you control.
- [Observation](observe.md) explains how to capture the client area, crop a region and inspect bounds and DPI.
- [Sessions](sessions.md) explains how to release input and close the session. The application stays open.

## Check application state

Use the [instrumentation walkthrough](instrumentation.md) to connect to an existing MCP server or let an app connect to TakeTurn's local TTIC listener. For a new adapter, start with the [seven language examples](ttic/authoring-guide.md) and the [optional readiness, state and reset tools](ttic/baseline-profile.md).

The [2048 regression test](../demos/2048game/taketurn-demo/tests/generated/test_regress_double_merge.py) shows why a state check matters. Pressing Left succeeds even when a [deliberate change](../demos/2048game/taketurn-demo/regressions/01-double-merge.diff) merges a tile twice. The test reads the board and checks the first tile.

- [Connect your own app](../demos/2048game/taketurn-demo/docs/integration-guide.md#integrate-your-own-app) or [run the 2048 demo](../demos/2048game/taketurn-demo/README.md).
- [Inspect the fixture changes](../demos/2048game/taketurn-demo/tests/generated/EDITS.md) and [compare the three regression patches](../demos/2048game/taketurn-demo/regressions/README.md).
- [Reproduce a clip](../demos/2048game/taketurn-demo/docs/integration-guide.md#reproduce-a-clip), [inspect the replay files](../demos/2048game/taketurn-demo/autoplayer/replays/README.md) or [check which commands still need live verification](../demos/2048game/taketurn-demo/docs/integration-guide.md#commands-not-executed-live).

## Reference and help

[API reference](api.md) · [Troubleshooting](troubleshooting.md) · [Known limitations](known-limitations.md) · [Scope](scope.md) · [Non-goals](non-goals.md)

[Contributing](../CONTRIBUTING.md) · [Report a vulnerability](../SECURITY.md) · [Versioning](versioning.md) · [Release conventions](release-conventions.md) · [Changelog](../CHANGELOG.md)

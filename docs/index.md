# TakeTurn User Guide

Status: `1.0.0` release preparation (not yet published).

Start here. Each page covers one public namespace on the `TakeTurn` facade:

## API pages

- [Public API Reference](api.md) — complete public surface exported from `taketurn`.
- [Window control](window.md) — discover, attach, focus, and send input.
- [Observation](observe.md) — capture screenshots, crops, and grid cells.
- [Instrumentation](instrument.md) — attach MCP/TTIC providers, call tools.
- [Sequences](sequence.md) — record ordered interactions and run them.
- [Sessions](sessions.md) — create, inspect, dispatch, and close sessions.
- [Runs and Replay](runs.md) — inspect run packages, replay interactions, and compare executions.
- [Regression](regression.md) — generate pytest regression modules from recorded runs.
- [Media export](media.md) — export recorded runs to animated WebP with the github and social presets.

## Where to find things

- **Integrate your own app over MCP or TTIC**: [Integrate your own app](../demos/2048game/taketurn-demo/docs/integration-guide.md#integrate-your-own-app)
- **Reproduce a showcase clip**: [Reproduce a clip](../demos/2048game/taketurn-demo/docs/integration-guide.md#reproduce-a-clip) — [01](../demos/2048game/taketurn-demo/docs/integration-guide.md#clip-01), [02](../demos/2048game/taketurn-demo/docs/integration-guide.md#clip-02), [03](../demos/2048game/taketurn-demo/docs/integration-guide.md#clip-03), [04](../demos/2048game/taketurn-demo/docs/integration-guide.md#clip-04), [05](../demos/2048game/taketurn-demo/docs/integration-guide.md#clip-05), [06](../demos/2048game/taketurn-demo/docs/integration-guide.md#clip-06), [07](../demos/2048game/taketurn-demo/docs/integration-guide.md#clip-07), [08](../demos/2048game/taketurn-demo/docs/integration-guide.md#clip-08), [09](../demos/2048game/taketurn-demo/docs/integration-guide.md#clip-09), [10](../demos/2048game/taketurn-demo/docs/integration-guide.md#clip-10), [11](../demos/2048game/taketurn-demo/docs/integration-guide.md#clip-11), [12](../demos/2048game/taketurn-demo/docs/integration-guide.md#clip-12)
- **Commands not executed live**: [Not-executed register](../demos/2048game/taketurn-demo/docs/integration-guide.md#commands-not-executed-live)
- **Clip manifest**: [Clip manifest](../demos/2048game/taketurn-demo/clips/MANIFEST.md)

## Demo integration docs

- [2048 demo harness README](../demos/2048game/taketurn-demo/README.md) — `taketurn-demo` package overview, setup, test suites (Sub-suites 4–6), 12 clip scripts, and secret scan.
- [2048 instrumentation integration guide](../demos/2048game/taketurn-demo/docs/integration-guide.md) — shipped MCP adapter and TTIC bridge enablement, tool/resource catalog, frozen error codes, limits and timeouts, Sub-suite 2–6 commands, and all 12 clip-script commands.
- [2048 demo findings](../demos/2048game/taketurn-demo/docs/findings.md) — observed platform and instrumentation findings.
- [2048 regression patches](../demos/2048game/taketurn-demo/regressions/README.md) — throwaway regression patches (`patch-1`, `patch-2`, `patch-3`) used by Sub-suite 6 and clips 08–09.
- [Generated regression edits log](../demos/2048game/taketurn-demo/tests/generated/EDITS.md) — re-pointing audit log and E1–E4 edit definitions.
- [Linux X11 route probe record](../demos/2048game/taketurn-demo/docs/evidence/phase-5-linux/linux-route-record.md) — ordered Linux X11 route probe verdict.
- [2048 demo harness docs](../demos/2048game/taketurn-demo/docs/) — the integration guide plus the historical Phase 1 spike discovery notes: [Discovery](../demos/2048game/taketurn-demo/docs/discovery.md).
- [Autoplayer replays](../demos/2048game/taketurn-demo/autoplayer/replays/README.md) — replay naming, export path, size budget and stop-reason card.

## Guide and platform pages

- [Platform support](platform.md) — Windows/Linux support matrix and optional system dependencies.
- [Known limitations](known-limitations.md) — known limitations, CI environment skips, and post-release deferrals.
- [Development history](development-history.md) — pre-1.0.0 development sprint log.
- [Troubleshooting](troubleshooting.md) — common failures and recovery hints.
- [Scope](scope.md) — what TakeTurn does.
- [Non-goals](non-goals.md) — what TakeTurn explicitly does not do.
- [Release conventions](release-conventions.md) — tag policy, reproducible builds, yank dry-run.
- [TTIC authoring guide](ttic/authoring-guide.md) — author TTIC-compatible targets.
- [Baseline profile](baseline-profile.md) — baseline capability profile reference.

All snippets use only names exported from the `taketurn` package root.
Every facade owns a bounded background runtime: wrap usage in
`try/finally` with `tt.shutdown()`.

## Targets and sessions

Session targets implement the `SessionTarget` protocol (`target_key`,
`required_capabilities`, `execute`, `release`). `tt.open(target)` returns a
`SessionHandle` for the fluent interact/execute/close lifecycle. Window
attachment accepts `assume_ownership=True` to treat an external window as
process-owned; see [Window control](window.md).

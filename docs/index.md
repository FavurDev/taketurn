# TakeTurn User Guide

Start here. Each page covers one public namespace on the `TakeTurn` facade:

## API pages

- [Window control](window.md) — discover, attach, focus, and send input.
- [Observation](observe.md) — capture screenshots, crops, and grid cells.
- [Instrumentation](instrument.md) — attach MCP/TTIC providers, call tools.
- [Sequences](sequence.md) — record ordered interactions and run them.
- [Sessions](sessions.md) — create, inspect, dispatch, and close sessions.
- [Runs and Replay](runs.md) — inspect run packages, replay interactions, and compare executions.
- [Regression](regression.md) — generate pytest regression modules from recorded runs.

## Harness docs

- [2048 spike harness docs](../demos/2048game/taketurn-demo/docs/) — Phase 1 throwaway spike run commands, discovery, and integration guide: [Discovery](../demos/2048game/taketurn-demo/docs/discovery.md) | [Integration guide](../demos/2048game/taketurn-demo/docs/integration-guide.md).

## Guide and platform pages

- [Platform support](platform.md) — Windows/Linux support matrix with honest verdicts.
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

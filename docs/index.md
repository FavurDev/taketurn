# TakeTurn User Guide

Status: Phase 6 in progress (Phase 4 complete; Phase 5 complete).

Start here. Each page covers one public namespace on the `TakeTurn` facade:

## API pages

- [Window control](window.md) — discover, attach, focus, and send input.
- [Observation](observe.md) — capture screenshots, crops, and grid cells.
- [Instrumentation](instrument.md) — attach MCP/TTIC providers, call tools.
- [Sequences](sequence.md) — record ordered interactions and run them.
- [Sessions](sessions.md) — create, inspect, dispatch, and close sessions.
- [Runs and Replay](runs.md) — inspect run packages, replay interactions, and compare executions.
- [Regression](regression.md) — generate pytest regression modules from recorded runs.
- [Media export](media.md) — export recorded runs to animated WebP with the github and social presets.

## Demo integration docs

- [2048 demo harness README](../demos/2048game/taketurn-demo/README.md) — `taketurn-demo` package overview, setup, test suites (Sub-suites 4–6), 10 clip scripts, and secret scan.
- [2048 instrumentation integration guide](../demos/2048game/taketurn-demo/docs/integration-guide.md) — shipped MCP adapter and TTIC bridge enablement, tool/resource catalog, frozen error codes, limits and timeouts, Sub-suite 2–6 commands, and all 10 clip-script commands.
- [2048 demo findings](../demos/2048game/taketurn-demo/docs/findings.md) — observed platform and instrumentation findings.
- [2048 regression patches](../demos/2048game/taketurn-demo/regressions/README.md) — throwaway regression patches (`patch-1`, `patch-2`, `patch-3`) used by Sub-suite 6 and clips 08–09.
- [Generated regression edits log](../demos/2048game/taketurn-demo/tests/generated/EDITS.md) — re-pointing audit log and E1–E4 edit definitions.
- [Linux X11 route probe record](../demos/2048game/taketurn-demo/docs/evidence/phase-5-linux/linux-route-record.md) — ordered Linux X11 route probe verdict.
- [2048 demo harness docs](../demos/2048game/taketurn-demo/docs/) — the integration guide plus the historical Phase 1 spike discovery notes: [Discovery](../demos/2048game/taketurn-demo/docs/discovery.md).
- [Autoplayer replays](../demos/2048game/taketurn-demo/autoplayer/replays/README.md) — replay naming, export path, size budget and stop-reason card.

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

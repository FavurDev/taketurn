# TakeTurn User Guide

Start here. Each page covers one public namespace on the `TakeTurn` facade:

- [Window control](window.md) — discover, attach, focus, and send input.
- [Observation](observe.md) — capture screenshots, crops, and grid cells.
- [Instrumentation](instrument.md) — attach MCP/TTIC providers, call tools.
- [Sequences](sequence.md) — record ordered interactions and run them.
- [Sessions](sessions.md) — create, inspect, dispatch, and close sessions.

All snippets use only names exported from the `taketurn` package root.
Every facade owns a bounded background runtime: wrap usage in
`try/finally` with `tt.shutdown()`.

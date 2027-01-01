# Non-goals

What TakeTurn explicitly does not do. These boundaries are frozen for v1;
requests outside them are rejected rather than partially implemented.

- No macOS adapter for desktop windows, and none is planned. On a host
  without a native adapter, session attach refuses loudly with `TT-090`.
  Web games do work on a Mac: `taketurn-host` plays them in a window of its
  own, which needs no adapter, and every release is tested there.
- No scripting DSL. Interactions are recorded with the typed
  `InteractionBuilder` (`wait`, `run`, recorder namespaces) and executed with
  `tt.execute()`; there is no text or YAML scenario language.
- No pixel assertions. Observations capture window-focused images
  (`TT-014` on failure); TakeTurn does not compare pixels or assert on image
  content.
- No SUT termination. `tt.sessions.close()` releases TakeTurn-owned input
  state and detaches the session; it never terminates the target process. Only
  a program that `tt.window.launch()` started itself is ended, by its own
  `close()` or by `tt.shutdown()`.
- No new runtime dependencies. The base package requires only `loguru`;
  `mcp` and TTIC transports (`websockets`, `jsonschema`) stay behind the
  `mcp` and `ttic` extras. A missing instrument backend fails with `TT-130`,
  not with an implicit install.
- Frozen public surface. Only names exported from the `taketurn` package root
  are public; anything `_`-prefixed is internal and may change without notice.

Error codes referenced here are defined in `src/taketurn/errors.py`: `TT-001`
(base `TakeTurnError`), `TT-090` (capability unavailable), `TT-014`
(observation failed), `TT-130` (instrument unavailable).

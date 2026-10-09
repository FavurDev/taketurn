# Scope

What TakeTurn does: turn-taking GUI automation through one synchronous facade.

TakeTurn (`TakeTurn` in `src/taketurn/__init__.py`) drives a running desktop
application as an external controller: it discovers a window, attaches a
session, sends keyboard and mouse input, captures window-focused observations,
records the ordered interaction as a sequence, executes it under lock, persists
run evidence, and can promote the run into a pytest regression module.

The six facade namespaces are `sessions`, `window`, `observe`, `runs`,
`instrument`, and `regression`. All calls are synchronous; a dedicated
background runtime thread is owned by the facade and stopped with
`tt.shutdown()`.

Out-of-scope items are listed in [Non-goals](non-goals.md). Platform verdicts
are listed in [Platform support](platform.md). Failure recovery is listed in
[Troubleshooting](troubleshooting.md).

Error codes referenced here are defined in `src/taketurn/errors.py`: `TT-001`
(base `TakeTurnError`), `TT-010` (no window matches the selector), `TT-011`
(operation targets an unowned window), `TT-013` (input rejected), `TT-014`
(observation failed), `TT-070` (invalid storage root).

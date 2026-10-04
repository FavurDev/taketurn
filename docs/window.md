# Window control (`tt.window`)

Discover a window, attach a session, focus it, and dispatch physical input —
all through `tt.window` routing into the session registry.

```python
from taketurn import TakeTurn

tt = TakeTurn(storage_root="./storage")
try:
    windows = tt.window.find_windows(title_contains="Calculator")
    session_id = tt.window.attach_window(title_contains="Calculator")
    tt.window.focus(session_id)
    tt.window.type(session_id, "42")
    tt.window.click(session_id, at={"x": 50, "y": 50})
    tt.window.hotkey(session_id, ["ctrl", "s"])
    bounds = tt.window.bounds(session_id)
    print(bounds.width, bounds.height)
finally:
    tt.shutdown()
```

Ownership is explicit: `bind` pins the session to one window handle, and
`close` releases held keys and buttons without touching the process.
See `examples/workflow_5_window.py` for the full runnable flow.

## `assume_ownership`

`tt.window.attach_window` accepts an `assume_ownership` keyword:

```python
session_id = tt.window.attach_window(title_contains="Calculator", assume_ownership=True)
```

When `assume_ownership` is `True`, the target window is treated as
process-owned even if its `process_id` differs from the current process
PID. This allows automated interaction with external application windows
under test.

## SessionTarget protocol and `tt.open`

Session targets implement the `SessionTarget` protocol:

- `target_key() -> str` — stable non-empty key.
- `required_capabilities() -> frozenset[str]` — required permissions.
- `execute(op, payload) -> Mapping[str, object]` — async effect execution.
- `release() -> None` — async cleanup of held state.

`tt.open(target)` creates a session against the target and returns a
`SessionHandle` (`handle.interact()`, `handle.execute(interaction)`,
`handle.close()`).

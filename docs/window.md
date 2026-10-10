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

## Method reference

All 13 public methods of `WindowFacade` (`src/taketurn/facades/window_facade.py`):

- `attach(platform, pid, handle, adapter, required_caps, timing, *, title_contains, process_name, process_id, assume_ownership) -> SessionId` — attach an existing window target via explicit coordinates, or dispatch to `attach_window` when a title selector is given.
- `find_windows(title_contains, process_name, process_id, adapter) -> list[WindowInfo]` — discover visible windows matching selector criteria. Raises `ValueError` when all selectors are `None`, `CapabilityUnavailableError` (TT-090) when the platform cannot enumerate.
- `attach_window(title_contains, process_name, process_id, adapter, required_caps, timing, *, assume_ownership) -> SessionId` — discover the unique window matching the selector and attach a session. Raises `WindowNotFoundError` (TT-010) on zero or multiple matches.
- `bind(session_id, selector) -> WindowBinding` — bind the unique window matching `selector` to the session. Raises `WindowOwnershipError` when the requested handle differs from the owned handle.
- `bounds(session_id, timing) -> Bounds` — return the client bounds for the session's bound window.
- `focus(session_id, timing) -> bool` — focus the session's bound window once; `True` when the adapter reports focused.
- `key(session_id, key, action, timing) -> Mapping[str, object]` — dispatch a single key action (`press`, `down`, or `up`) to the bound window.
- `type(session_id, text, timing) -> Mapping[str, object]` — focus first, then type text into the bound window. Raises `WindowFocusError` when focus acquisition fails.
- `hotkey(session_id, keys, timing) -> Mapping[str, object]` — dispatch an ordered hotkey chord, held down then released in reverse.
- `click(session_id, at, button, timing) -> Mapping[str, object]` — click at a client point, a named anchor (`center`, `top_left`, `top_right`, `bottom_left`, `bottom_right`), an Observation, or a Bounds instance.
- `drag(session_id, start, end, button, timing) -> Mapping[str, object]` — drag from a start point to an end point in the bound window.
- `scroll(session_id, delta, at, timing) -> Mapping[str, object]` — scroll by `delta` lines at an optional point.
- `close(session_id) -> CloseReport` — close the session, releasing holds without touching the process.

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

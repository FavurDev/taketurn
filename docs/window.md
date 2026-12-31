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

Three more are experimental, for a program that TakeTurn starts itself:

- `launch(argv, *, env, cwd, accessibility, title_contains, window_timeout_s, adapter, timing) -> LaunchedApp` — start a program, wait for its one window and attach a session to it. Linux only; elsewhere it raises `CapabilityUnavailableError` (TT-090) and starts nothing.
- `close_apps(timeout_s) -> list[AppCloseReport]` — end every program that `launch` started. `tt.shutdown()` does this too.
- `capability_contract(adapter) -> dict | None` — what the backend promises, as plain JSON types. See [the contract](platform.md#the-contract).

## Start a program with `launch`

```python
app = tt.window.launch(["mygame", "--windowed"], accessibility=True)
try:
    tt.window.type(app.session_id, "hello")
finally:
    report = app.close()
    print(report.complete, report.killed)
```

`app.close()` closes the session, asks the program and everything it started to end, and kills what has not ended after five seconds. `report.left` names what is still there; after a complete close it is empty. [One kind of helper](platform.md#limits-of-the-selkies-backend) cannot be found. A program that you only attached to is never ended.

### Accessibility settings

`accessibility=True` gives the program the settings of `taketurn.a11y_env()`: `QT_ACCESSIBILITY`, `QT_LINUX_ACCESSIBILITY_ALWAYS_ON` and `GTK_MODULES`. A program reads them once, while it starts. There is no way to turn them on later: close the program and launch it again. If you start the program yourself, add `taketurn.a11y_env()` to its environment.

TakeTurn does not read the accessibility tree. The settings are for a tool next to it that does.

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

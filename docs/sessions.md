# Sessions (`tt.sessions` and `SessionHandle`)

A session connects TakeTurn to a target. Open one when you need to send
actions, inspect the target or [run a sequence](sequence.md). Closing it
releases input held by TakeTurn and leaves the target process running.

## Send one action and check cleanup

Run this script with Python 3.13+ and the [base package](../README.md#installation).
`KeyEcho` is an in-memory target that returns the key it receives. The example
uses temporary storage and sends no input to your desktop.

```python
from tempfile import TemporaryDirectory

from taketurn import SessionAction, TakeTurn


class KeyEcho:
    def target_key(self):
        return "key-echo"

    def required_capabilities(self):
        return frozenset()

    async def execute(self, op, payload):
        if op != "key_press":
            raise ValueError(op)
        return {"key": payload["key"]}

    async def release(self):
        pass  # This target holds no resources.


with TemporaryDirectory() as root:
    tt = TakeTurn(storage_root=root)
    try:
        with tt.open(KeyEcho()) as session:
            print(session.get_summary().status.value, f"active={len(tt.sessions.list())}")
            action = SessionAction(verb="key_press", payload={"key": "enter"})
            print(session.dispatch(action))
        print(session.get_record().status.value, f"active={len(tt.sessions.list())}")
    finally:
        tt.shutdown()
```

```text
ACTIVE active=1
{'key': 'enter'}
CLOSED active=0
```

`tt.open(target)` returns a handle. Leaving the `with` block closes the session even
if an action raises an exception. Its record is still available through the
handle, while `tt.sessions.list()` shows only active sessions. Call
`tt.shutdown()` after the last session to stop the background runtime.

## Choose a session API

| Task | With a handle | With a session ID |
|---|---|---|
| Open a session | `handle = tt.open(target)` | `sid = tt.sessions.create(target)` |
| Inspect a record | `handle.get_record()` | `tt.sessions.get(sid)` |
| Read a summary without the session token | `handle.get_summary()` | Find `sid` in `tt.sessions.list()` |
| Build an interaction | `handle.interact()` | `tt.interact(sid)` |
| Close the session | `handle.close()` | `tt.sessions.close(sid)` |

Pass `handle.session_id` to operations such as [replay](runs.md). Use
`tt.sessions.attach(target)` for an existing target object. For a running
desktop application, [select its window](window.md) with `tt.window.attach_window(...)`.

## Implement a target

The [`SessionTarget` protocol](../src/taketurn/session_target.py) consists of
four methods. Use a stable, nonempty `target_key()` and declare the capabilities
the target needs in `required_capabilities()`. TakeTurn calls `execute(op, payload)`
for each dispatched action. An async `release()` must be safe to repeat and
release only the resources the session holds. `KeyEcho` has nothing to release.

## Troubleshooting

- **`TT-080`** means the client cannot find the session ID. Use the ID returned by the current client.
- **`TT-081`** means the session is closing or closed. Move the action inside the `with` block or open a new session. Closing twice is safe and returns a `CloseReport` with `already_closed=True` on the second call.
- **`TT-082`** signals a target contract error. Check that `target_key()` returns a nonempty string.

[Session handle](../src/taketurn/__init__.py) · [Session methods](../src/taketurn/facades/sessions_facade.py) · [Lifecycle tests](../tests/integration/test_session_lifecycle.py)

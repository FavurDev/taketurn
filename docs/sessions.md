# Sessions (`tt.sessions` / `SessionHandle`)

Sessions bind a target to an opaque `SessionId`. Create them through
`tt.sessions` (or `tt.open` for a fluent handle), inspect them with
records and summaries, dispatch typed actions, and close them cleanly.

```python
from taketurn import TakeTurn

tt = TakeTurn(storage_root="./storage")
try:
    session_id = tt.sessions.create(target)
    record = tt.sessions.get(session_id)
    print(record.session_id, record.status.value, record.api_version)
    active = tt.sessions.list()
    print(len(active))
    report = tt.sessions.close(session_id)
    print(report.already_closed)
finally:
    tt.shutdown()
```

The fluent equivalent via `tt.open(target)` returns a `SessionHandle`:

```python
from taketurn import SessionAction

handle = tt.open(target)
record = handle.get_record()
summary = handle.get_summary()
outcome = handle.dispatch(SessionAction(verb="click", payload={"x": 10, "y": 10}))
report = handle.close()
```

## Lifecycle

### `tt.sessions` (`SessionsFacade`)

- `create(target, timing=None)` — create a session against a `SessionTarget`.
- `attach(target, timing=None)` — attach a session against an existing `SessionTarget`.
- `get(session_id)` — fetch the full `SessionRecord` including status and API version.
- `list()` — enumerate active `SessionSummary` projections on `tt.sessions`.
- `close(session_id)` — idempotent close; releases held input without terminating the target process.

### `SessionHandle` (`tt.open(target)`)

- `get_record()` — full `SessionRecord` for the bound session.
- `get_summary()` — lightweight `SessionSummary` projection that never carries the session token.
- `dispatch(action)` — dispatch a typed `SessionAction` to the bound session target.
- `close()` — idempotent close; releases held input without terminating the target process.

`get_summary` returns a lightweight `SessionSummary` projection that never
carries the session token; `list` on `tt.sessions` enumerates active
sessions. Closing is idempotent and releases held input.
# Sessions (`tt.sessions` / `SessionHandle`)

Sessions bind a target to an opaque `SessionId`. Create them through
`tt.sessions` (or `tt.open` for a fluent handle), inspect them with
records and summaries, dispatch typed actions, and close them cleanly.

```python
from taketurn import SessionAction, TakeTurn

tt = TakeTurn(storage_root="./storage")
try:
    session_id = tt.sessions.create(target)
    record = tt.sessions.get_record(session_id)
    print(record.session_id, record.status.value, record.api_version)
    summary = tt.sessions.get_summary(session_id)
    print(summary.session_id, summary.status.value)
    outcome = tt.sessions.dispatch(session_id, SessionAction(verb="click", payload={"x": 10, "y": 10}))
    print(outcome.get("status"))
    report = tt.sessions.close(session_id)
    print(report.already_closed)
    active = tt.sessions.list()
    print(len(active))
finally:
    tt.shutdown()
```

The fluent equivalent via `tt.open(target)` returns a `SessionHandle`:

```python
handle = tt.open(target)
record = handle.get_record()
summary = handle.get_summary()
outcome = handle.dispatch(SessionAction(verb="click", payload={"x": 10, "y": 10}))
report = handle.close()
```

## Lifecycle

- `create(target)` — create a session against a `SessionTarget`.
- `get_record(session_id)` — full session record including status and API version.
- `get_summary(session_id)` — lightweight `SessionSummary` projection that never carries the session token.
- `dispatch(session_id, action)` — dispatch a typed `SessionAction` to the session target.
- `close(session_id)` — idempotent close; releases held input without terminating the target process.
- `list()` — enumerate active sessions on `tt.sessions`.

`get_summary` returns a lightweight `SessionSummary` projection that never
carries the session token; `list` on `tt.sessions` enumerates active
sessions. Closing is idempotent and releases held input.

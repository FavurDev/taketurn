# Sessions (`tt.sessions` / `SessionHandle`)

Sessions bind a target to an opaque `SessionId`. Create them through
`tt.sessions` (or `tt.open` for a fluent handle), inspect them with
records and summaries, dispatch typed actions, and close them cleanly.

```python
from taketurn import SessionAction, TakeTurn

tt = TakeTurn(storage_root="./storage")
try:
    handle = tt.open(target)
    record = handle.get_record()
    print(record.session_id, record.status.value, record.api_version)
    summary = handle.get_summary()
    print(summary.session_id, summary.status.value)
    outcome = handle.dispatch(SessionAction(verb="click", payload={"x": 10, "y": 10}))
    print(outcome.get("status"))
    handle.record_instrumentation({"source": "walkthrough"})
    report = handle.close()
    print(report.already_closed)
finally:
    tt.shutdown()
```

`get_summary` returns a lightweight `SessionSummary` projection that never
carries the session token; `list` on `tt.sessions` enumerates active
sessions. Closing is idempotent and releases held input.

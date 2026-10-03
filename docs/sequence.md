# Sequences (`interact` / `execute`)

Record an ordered interaction with a builder, then run it locally under
lock with `execute`. Builders are inert: nothing touches the target
until `run()` produces a frozen snapshot and `execute` runs it.

```python
from taketurn import TakeTurn

tt = TakeTurn(storage_root="./storage")
try:
    handle = tt.open(target)
    builder = handle.interact()
    builder.window.click(at={"x": 40, "y": 40}, button="left")
    builder.window.type_text("TakeTurn sequence demo")
    builder.wait(50)
    interaction = builder.run()
    result = handle.execute(interaction)
    print(result.status)
    print(result.failing_operation_id)
    for step in result.steps:
        print(step.operation_id, step.status)
finally:
    tt.shutdown()
```

Each `SequenceResult` reports `status`, `failing_operation_id`, and
per-step outcomes. Budgets (`max_steps`, `max_runtime_ms`) fail honestly
with typed errors instead of hanging. See
`examples/workflow_6_sequence.py` for the full runnable flow.

# Sequences (`interact` / `execute`)

Record an ordered interaction with a builder, then run it locally under
lock with `execute`. Builders are inert: nothing touches the target
until `run()` produces a frozen snapshot and `execute` runs it.

```python
from collections.abc import Mapping

from taketurn import TakeTurn


class DocTarget:
    """Minimal in-snippet SessionTarget double."""

    def target_key(self) -> str:
        return "doc_target"

    def required_capabilities(self) -> frozenset[str]:
        return frozenset()

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        return {"status": "ok", "op": op}

    async def release(self) -> None:
        return None


target = DocTarget()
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

## SessionTarget protocol and `tt.open`

Any session target implements the `SessionTarget` protocol:

- `target_key() -> str` — stable non-empty key identifying the target.
- `required_capabilities() -> frozenset[str]` — permissions required.
- `execute(op, payload) -> Mapping[str, object]` — async effect execution.
- `release() -> None` — async cleanup of held state.

`tt.open(target)` creates a session against the target and returns a
`SessionHandle`. Use `handle.interact()` for an `InteractionBuilder`,
`handle.execute(interaction)` to run it, and `handle.close()` to close.

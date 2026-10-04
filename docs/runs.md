# Runs and Replay (tt.runs)

The `RunsFacade` (`tt.runs`) enumerates stored execution packages, loads
validated packages, replays interactions against new sessions, and compares
executions for equivalence.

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
    run_summaries = tt.runs.list()
    print([summary.run_id for summary in run_summaries])
    pkg = tt.runs.load(run_id="run_12345")
    print(pkg.status, len(pkg.steps), pkg.run_id)
    session_id = tt.sessions.create(target)
    replay_result = tt.runs.replay(run_id=pkg.run_id, session_id=session_id)
    comparison = tt.runs.compare(original_id=pkg.run_id, replay_id=replay_result.run_id)
    print(comparison.equivalent)
    for difference in comparison.differences:
        print(difference)
finally:
    tt.shutdown()
```

## API

- `tt.runs.list()` — enumerate stored run summaries.
- `tt.runs.load(run_id)` — load a validated run package by id.
- `tt.runs.replay(run_id, session_id=...)` — replay a run against a session.
- `tt.runs.compare(original_id, replay_id)` — compare two runs; check
  `comparison.equivalent` and iterate `comparison.differences`.

## SessionTarget protocol and `tt.open`

Session targets implement the `SessionTarget` protocol (`target_key`,
`required_capabilities`, `execute`, `release`). `tt.open(target)` returns a
`SessionHandle` for the fluent interact/execute/close lifecycle.

## Wire stability policy

Wire encodings are frozen once released: `SessionStatus` uses uppercase
(`ACTIVE`, `CANCELLING`, `CLOSED`) while run results use lowercase
(`completed`, `failed`); TTIC handshakes negotiate integer protocol
versions while provider binding snapshots keep string-or-none descriptors.
Future schema changes provide at least one release of dual-version
acceptance.

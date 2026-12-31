# Runs and replay (`tt.runs`)

A run records one execution of a [sequence](sequence.md). Replay sends the
saved operations to an active [session](sessions.md) and produces a new run
linked to the original. Compare the pair to find changes in step results.

## Record, reload and replay

Use Python 3.13+ and the [base package](../README.md#installation). The script
starts with empty temporary storage. Its in-memory target echoes the key name,
so you can run it without a display. No desktop input is sent.

```python
from tempfile import TemporaryDirectory

from taketurn import TakeTurn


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
        with tt.open(KeyEcho()) as first:
            steps = first.interact()
            steps.window.key("enter")
            original = first.execute(steps.run())

        saved = tt.runs.load(original.run_id)
        print("Original", saved.status, saved.steps[0].value)
        with tt.open(KeyEcho()) as second:
            replay = tt.runs.replay(saved.run_id, session_id=second.session_id)

        comparison = tt.runs.compare(saved.run_id, replay.run_id)
        print("Replay", replay.status, replay.steps[0].value)
        print("Equivalent", comparison.equivalent)
        print("Differences", len(comparison.differences))
    finally:
        tt.shutdown()
```

```text
Original completed {'key': 'enter'}
Replay completed {'key': 'enter'}
Equivalent True
Differences 0
```

The first session closes before the second opens. The saved package outlives
the original session. To keep both runs after the script exits, use a
persistent directory for `storage_root` and save the returned run IDs.
A real replay can send input again. Reset the application to the intended
starting state before replaying against a live target.

## Read the comparison

`tt.runs.compare` checks the replay's source ID, then compares the step count
and each step's family, verb, status, value and error code. Equal results
do not establish pixel equality or identical timing. For a visual assertion,
compare the captured images in your test.

For example, if the second target returns `{"key": "return"}`, both runs
can still complete. The comparison then contains one difference with
`index=0` and `field="value"`. Read `comparison.differences[0]` and
inspect its `expected` and `actual` fields for the two values.

## API

| Call | Result |
|---|---|
| `tt.runs.list()` | Summaries of committed runs in this storage root, sorted by start time and run ID. |
| `tt.runs.load(run_id)` | A validated `RunPackage` with the recorded operations and step results. |
| `tt.runs.replay(run_id, session_id=...)` | A `SequenceResult` with a new run ID. |
| `tt.runs.compare(original_id, replay_id)` | A `ReplayComparison` with `equivalent` and `differences`. |

## Troubleshooting

- **`TT-145`** means the run ID is invalid or absent. Check `tt.runs.list()` in the storage root that recorded the interaction.
- **`TT-081`** means the replay session is no longer active. Pass the ID of an open session.
- **`TT-142`** indicates an instrumentation schema change. Check the provider's tool and resource definitions against the recorded versions before recording a new baseline.
- **`ValueError` during comparison** can mean the runs are unrelated. Pass the original first and its own replay second.

## Wire stability policy

Session statuses use uppercase names such as `ACTIVE` and `CLOSED`. Run statuses
use lowercase names such as `completed` and `failed`. TTIC handshakes negotiate
integer protocol versions while provider binding snapshots store strings or
`None`. Released encodings are frozen. Future schema changes provide at least
one release that accepts both versions.

[Generate a regression test](regression.md) · [Run catalog](../src/taketurn/sequence/catalog.py) · [Replay and comparison](../src/taketurn/sequence/replay.py) · [Round-trip test](../tests/integration/test_record_persist_replay_identity.py)

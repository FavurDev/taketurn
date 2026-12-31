# Regression tests (`tt.regression`)

Generate a Python test module from a [recorded run](runs.md) and explicit
expectations. You can check the saved result or execute the generated
operations again in a fresh session.

## Generate a passing test and a failing test

Use Python 3.13+ with the [base package](../README.md#installation).
The built-in runner calls the generated test functions directly, so this
exercise needs no pytest installation, display or external service.
The target echoes the key name in memory. The script removes the tests
and their run packages when it exits.

```python
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from taketurn import (
    ExpectationSet,
    StepStatusExpectation,
    TakeTurn,
    run_regression,
)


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
    storage = Path(root) / "store"
    tt = TakeTurn(storage_root=storage)
    try:
        with tt.open(KeyEcho()) as session:
            steps = session.interact()
            steps.window.key("enter")
            recorded = session.execute(steps.run())

        for expected in ("ok", "failed"):
            check = StepStatusExpectation(step=1, status=expected)
            module = tt.regression.generate(
                run=recorded.run_id,
                expectations=ExpectationSet(items=(check,)),
                targets=(),  # KeyEcho has no window or provider bindings.
                output_path=Path(root) / f"test_{expected}.py",
            )
            with patch.dict(os.environ, TAKETURN_STORAGE_ROOT=str(storage)):
                result = tt.regression.run_regression(test_path=module.output_path)
            print(module.output_path.name, f"tests={result.tests_run} passed={result.passed}")

        with tt.open(KeyEcho()) as fresh:
            run = run_regression(
                Path(root) / "test_ok.py", tt=tt, session_id=fresh.session_id
            )
            print("Fresh run", run.status, run.steps[0].value)
    finally:
        tt.shutdown()
```

```text
test_ok.py tests=1 passed=True
test_failed.py tests=1 passed=False
Fresh run completed {'key': 'enter'}
```

**The second test fails by design.** Both modules inspect the same saved
step. It succeeded, so the assertion expecting `failed` is false.
Print `result.failures` inside the loop to see the failed assertion.

## Saved results and fresh executions

| Goal | Call | What happens |
|---|---|---|
| Generate a module | `tt.regression.generate(...)` | Validates the run and writes a pytest-compatible file. Read `module.output_path` or inspect `module.source`. |
| Run the generated tests | `tt.regression.run_regression(test_path=...)` | Imports the module and calls its test functions. Returns `passed`, `returncode`, `tests_run` and `failures`. |
| Exercise a new session | `taketurn.run_regression(path, tt=tt, session_id=...)` | Sends the generated operations to that session, checks expectations and returns the new `SequenceResult`. A failed assertion raises `AssertionError`. |

In the default create mode, the generated test function loads the source
run if no factory supplies a target. `TAKETURN_STORAGE_ROOT` points the
generated client at that run. `patch.dict` restores the previous environment
after each call. The final line in the output comes from a new execution
against a second `KeyEcho`.

To keep the generated tests, use a persistent storage root and output directory.
Retain the source run alongside tests that load it. The generated checks use
`tt.regression.failure_evidence(...)` as a context manager. Its default
directory is temporary. Preserve any diagnostics you need before cleanup.

## Adapt the checks to your app

1. **Choose a completed run** with at least one step. Pass its ID or `RunPackage` as `run`. Use `tt.runs.list()` to find saved IDs.
2. **Choose what to assert.** Step numbers start at 1. `StepStatusExpectation` checks an operation's status. Use `StructuredFieldExpectation` for a field in an instrumentation result or `ObservationExpectation` for the presence and dimensions of an observation.
3. **Map the bindings.** Inspect `tt.runs.load(run_id)` for `window_target` and `bindings`. Use the recorded window key as a `WindowTarget` binding reference and each provider label as an `InstrumentTarget` binding reference.
4. **Choose an output path** ending in `.py` in an existing directory outside `<storage_root>/runs/`.

The [2048 regression test](../demos/2048game/taketurn-demo/tests/generated/test_regress_double_merge.py)
checks the game's reported board after pressing Left. Its [pytest fixture](../demos/2048game/taketurn-demo/tests/generated/conftest.py)
sets up a live target. The [edits log](../demos/2048game/taketurn-demo/tests/generated/EDITS.md)
describes the changes made to the generated module.

## Troubleshooting

| Code | What to check |
|---|---|
| `TT-151` | Check the run ID, completion status and step count. Supply at least one expectation. |
| `TT-152` | Match the step number, field pointer and binding references to the recording. |
| `TT-154` | Create the output directory first and choose a `.py` file outside the runs directory. |

[Generator](../src/taketurn/regression/generator.py) · [Expectations](../src/taketurn/regression/expectations.py) · [Test runner](../src/taketurn/facades/regression_facade.py) · [Session execution](../src/taketurn/regression/__init__.py)

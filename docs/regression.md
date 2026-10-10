# Regression (`tt.regression`)

Promote a recorded run into a pytest regression module, re-run it, and
capture failure evidence — all through `tt.regression`.

```python
from taketurn import TakeTurn

tt = TakeTurn(storage_root="./storage")
try:
    result = tt.regression.generate(run_id="run_001", output_path="tests/regression/test_run_001.py")
    print(result.path, result.status)
    rerun = tt.regression.run_regression(run_id="run_001")
    print(rerun.status)
    with tt.regression.failure_evidence(run_id="run_001") as evidence_dir:
        print(evidence_dir)
finally:
    tt.shutdown()
```

## Method reference

All public methods of `RegressionFacade`
(`src/taketurn/facades/regression_facade.py`):

- `generate(*args, **kwargs) -> GenerationResult` — generate a regression
  test module via the wrapped generator.
- `run_regression(*args, **kwargs) -> GenerationResult` — generate (and
  record) a regression run; returns the generation result.
- `failure_evidence(*args, **kwargs)` — context manager yielding a
  failure-evidence directory for a regression result.

Closing a session never terminates the target process; wrap usage in
`try/finally` with `tt.shutdown()`.

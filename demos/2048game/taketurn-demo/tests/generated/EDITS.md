# Generated Regression Modules — Re-Pointing Audit Log

Each module below was emitted by `turn.regression.generate(...)`, saved byte-exact under `raw/`,
and transformed by `harness.regen.repoint` applying only edits E1–E4 (ADR-504).

| Module | Source Run ID | Generator Version | Transform Version | Edits Applied |
| --- | --- | --- | --- | --- |
| `test_regress_double_merge.py` | `run_718eda1ab46b6b7a` | `1` | `1` | E1, E2, E3, E4 |
| `test_regress_undo_score.py` | `run_f057a87e7b392f67` | `1` | `1` | E1, E2, E3, E4 |
| `test_regress_achievement.py` | `run_21a411a79c40d89b` | `1` | `1` | E1, E2, E3, E4 |

## Edit definitions

- **E1**: Insert a module docstring naming `SOURCE_RUN_ID`, the scenario, the `catches` target, and the assertion selection list.
- **E2**: Remove the emitted target-binding lines (`tt.window.attach(...)`, `tt.instrument.attach_mcp(...)`) from `run_regression`; binding is performed by the `regression_target` fixture.
- **E3**: Replace the emitted `test_*` function body with the fixture-driven wrapper, keeping the emitted test name.
- **E4**: Add `import pytest` and the `@pytest.mark.gui` / `@pytest.mark.game_seed(n)` decorators.

No other edit is permitted.
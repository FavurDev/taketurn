"""taketurn-regression-repoint: v1 source_run_id=run_21a411a79c40d89b

Scenario: achievement
Catches: patch-3
Assertions: step 4 /achievements_unlocked
"""

# taketurn-regression: version=1
# taketurn-regression: source_run_id=run_21a411a79c40d89b
# taketurn-regression: interaction_id=int_f2712e9e69c9
# taketurn-regression: package_schema_version=1
# DO NOT EDIT BY HAND — regenerate via tt.regression.generate

from __future__ import annotations

import os
import tempfile
import taketurn
import pytest
from taketurn.regression import resolve_pointer

SOURCE_RUN_ID: str = "run_21a411a79c40d89b"


def run_regression(tt: taketurn.TakeTurn, session_id: str) -> taketurn.SequenceResult:
    ix = tt.interact(session_id, evidence=taketurn.EvidencePolicy(retention="always"))
    ix.instrument.call(
        name="load_board",
        arguments={"board": [[64, 64, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]], "score": 0},
        before_ms=0,
        after_ms=0,
        timeout_ms=5000,
    )
    ix.instrument.call(name="get_state", arguments={}, before_ms=0, after_ms=0, timeout_ms=5000)
    ix.window.key("left", before_ms=0, after_ms=200)
    ix.instrument.call(name="get_state", arguments={}, before_ms=0, after_ms=0, timeout_ms=5000)
    ix.observe.screenshot(label="final", before_ms=0, after_ms=0)
    return tt.execute(ix.run())


def check_expectations(result: taketurn.SequenceResult) -> None:
    assert (
        "Tile 128"
        in str(resolve_pointer(result.steps[3].value, "/structured/achievements_unlocked"))
    ), "Expectation failed at step 4: step 4 field '/structured/achievements_unlocked' contains 'Tile 128'"


@pytest.mark.gui
@pytest.mark.game_seed(42)
def test_regression_run_21a411a79c40d89b(regression_target, record_property) -> None:
    result = run_regression(regression_target.turn, regression_target.session_id)
    record_property("run_id", result.run_id)
    record_property("build_id", regression_target.build.build_id)
    record_property("package_path", str(regression_target.package_path_for(result.run_id)))
    check_expectations(result)

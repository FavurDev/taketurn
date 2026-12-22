"""taketurn-regression-repoint: v1 source_run_id=run_f057a87e7b392f67

Scenario: undo_score
Catches: patch-2
Assertions: step 5 /score, step 5 /board, step 5 /history_depth
"""

# taketurn-regression: version=1
# taketurn-regression: source_run_id=run_f057a87e7b392f67
# taketurn-regression: interaction_id=int_066087cf8d8d
# taketurn-regression: package_schema_version=1
# DO NOT EDIT BY HAND — regenerate via tt.regression.generate

from __future__ import annotations

import os
import tempfile
import taketurn
import pytest
from taketurn.regression import resolve_pointer

SOURCE_RUN_ID: str = "run_f057a87e7b392f67"


def run_regression(tt: taketurn.TakeTurn, session_id: str) -> taketurn.SequenceResult:
    ix = tt.interact(session_id, evidence=taketurn.EvidencePolicy(retention="always"))
    ix.instrument.call(
        name="load_board",
        arguments={"board": [[2, 2, 0, 0], [0, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]], "score": 0},
        before_ms=0,
        after_ms=0,
        timeout_ms=5000,
    )
    ix.instrument.call(name="get_state", arguments={}, before_ms=0, after_ms=0, timeout_ms=5000)
    ix.window.key("left", before_ms=0, after_ms=200)
    ix.window.key("u", before_ms=0, after_ms=200)
    ix.instrument.call(name="get_state", arguments={}, before_ms=0, after_ms=0, timeout_ms=5000)
    ix.observe.screenshot(label="final", before_ms=0, after_ms=0)
    return tt.execute(ix.run())


def check_expectations(result: taketurn.SequenceResult) -> None:
    assert (
        resolve_pointer(result.steps[4].value, "/structured/score") == 0
    ), "Expectation failed at step 5: step 5 field '/structured/score' == 0"
    assert (
        resolve_pointer(result.steps[4].value, "/structured/board")
        == [[2, 2, 0, 0], [0, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    ), "Expectation failed at step 5: step 5 field '/structured/board' == [[2, 2, 0, 0], [0, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]"
    assert (
        resolve_pointer(result.steps[4].value, "/structured/history_depth") == 0
    ), "Expectation failed at step 5: step 5 field '/structured/history_depth' == 0"


@pytest.mark.gui
@pytest.mark.game_seed(42)
def test_regression_run_f057a87e7b392f67(regression_target, record_property) -> None:
    result = run_regression(regression_target.turn, regression_target.session_id)
    record_property("run_id", result.run_id)
    record_property("build_id", regression_target.build.build_id)
    record_property("package_path", str(regression_target.package_path_for(result.run_id)))
    check_expectations(result)

"""taketurn-regression-repoint: v1 source_run_id=run_718eda1ab46b6b7a

Scenario: double_merge
Catches: patch-1
Assertions: step 2 /move_count, step 4 /board/0/0, step 4 /board/0/1, step 4 /score, step 4 /move_count
"""

# taketurn-regression: version=1
# taketurn-regression: source_run_id=run_718eda1ab46b6b7a
# taketurn-regression: interaction_id=int_0bad0339f341
# taketurn-regression: package_schema_version=1
# DO NOT EDIT BY HAND — regenerate via tt.regression.generate

from __future__ import annotations

import os
import tempfile
import taketurn
import pytest
from taketurn.regression import resolve_pointer

SOURCE_RUN_ID: str = "run_718eda1ab46b6b7a"


def run_regression(tt: taketurn.TakeTurn, session_id: str) -> taketurn.SequenceResult:
    ix = tt.interact(session_id, evidence=taketurn.EvidencePolicy(retention="always"))
    ix.instrument.call(
        name="load_board",
        arguments={"board": [[2, 2, 4, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]], "score": 0},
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
        resolve_pointer(result.steps[1].value, "/structured/move_count") == 0
    ), "Expectation failed at step 2: step 2 field '/structured/move_count' == 0"
    assert (
        resolve_pointer(result.steps[3].value, "/structured/board/0/0") == 4
    ), "Expectation failed at step 4: step 4 field '/structured/board/0/0' == 4"
    assert (
        resolve_pointer(result.steps[3].value, "/structured/board/0/1") == 4
    ), "Expectation failed at step 4: step 4 field '/structured/board/0/1' == 4"
    assert (
        resolve_pointer(result.steps[3].value, "/structured/score") == 4
    ), "Expectation failed at step 4: step 4 field '/structured/score' == 4"
    assert (
        resolve_pointer(result.steps[3].value, "/structured/move_count") == 1
    ), "Expectation failed at step 4: step 4 field '/structured/move_count' == 1"


@pytest.mark.gui
@pytest.mark.game_seed(42)
def test_regression_run_718eda1ab46b6b7a(regression_target, record_property) -> None:
    result = run_regression(regression_target.turn, regression_target.session_id)
    record_property("run_id", result.run_id)
    record_property("build_id", regression_target.build.build_id)
    record_property("package_path", str(regression_target.package_path_for(result.run_id)))
    check_expectations(result)

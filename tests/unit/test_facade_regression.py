"""Gauntlet 2431d1eb R7c: tt.regression exposure test."""

from __future__ import annotations


def test_tt_regression_exposed(tmp_path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.facades.regression_facade import RegressionFacade

    tt = TakeTurn(storage_root=str(tmp_path / "store"))
    try:
        # Act
        reg = tt.regression
        # Assert
        assert isinstance(reg, RegressionFacade)
        assert callable(getattr(reg, "generate", None))
        assert callable(getattr(reg, "run_regression", None))
        assert getattr(reg, "failure_evidence", None) is not None
    finally:
        tt.shutdown()


def test_run_regression_executes_generated_test_and_reports_failure(tmp_path) -> None:
    """RegressionFacade.run_regression must execute the generated test and report failure."""
    # Arrange
    from taketurn import TakeTurn
    from taketurn.regression.generator import GenerationResult

    failing_test_file = tmp_path / "test_failing_generated.py"
    failing_test_file.write_text(
        "def test_generated_failure() -> None:\n"
        "    assert False, 'intentional regression mismatch'\n",
        encoding="utf-8",
    )
    tt = TakeTurn(storage_root=str(tmp_path / "store"))
    try:
        # Act
        result = tt.regression.run_regression(failing_test_file)

        # Assert
        assert not isinstance(result, GenerationResult), (
            "run_regression must execute tests rather than returning a GenerationResult stub"
        )
        passed = getattr(result, "passed", None)
        returncode = getattr(result, "returncode", None)
        assert passed is False or (isinstance(returncode, int) and returncode != 0)
    finally:
        tt.shutdown()

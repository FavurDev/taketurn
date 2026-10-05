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

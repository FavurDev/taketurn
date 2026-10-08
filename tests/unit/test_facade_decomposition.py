"""Gauntlet 2431d1eb R7a: facade decomposition test."""

from __future__ import annotations

import taketurn


def test_facade_classes_extracted_without_circular_imports() -> None:
    # Arrange
    # Act
    from taketurn.facades.window_facade import WindowFacade
    from taketurn.facades.observe_facade import ObserveFacade
    from taketurn.facades.instrument_facade import InstrumentFacade
    from taketurn.facades.sessions_facade import SessionsFacade
    from taketurn.facades.runs_facade import RunsFacade
    from taketurn.facades.regression_facade import RegressionFacade

    # Assert
    for cls in (
        WindowFacade,
        ObserveFacade,
        InstrumentFacade,
        SessionsFacade,
        RunsFacade,
        RegressionFacade,
    ):
        assert cls.__name__ in taketurn.__all__, f"{cls.__name__} missing from __all__"
        assert getattr(taketurn, cls.__name__) is cls

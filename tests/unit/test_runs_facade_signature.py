"""UT-7.3.21: RunsFacade.replay signature constraints (red phase).

Headless reflection-only test; no I/O, no subprocess.
"""

from __future__ import annotations

import inspect

from taketurn import RunsFacade


def test_runs_facade_replay_signature_keyword_only_and_no_bypass() -> None:
    # Arrange
    # Act
    params = inspect.signature(RunsFacade.replay).parameters
    # Assert
    assert "session_id" in params
    assert params["session_id"].kind == inspect.Parameter.KEYWORD_ONLY
    assert params["session_id"].default == inspect.Parameter.empty
    for param_name in params:
        assert param_name not in (
            "force",
            "skip_check",
            "ignore_drift",
            "bypass",
            "allow_drift",
            "override",
        )

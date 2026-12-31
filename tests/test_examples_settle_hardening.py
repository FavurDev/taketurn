"""Red-phase settle-hardening tests for Phase 6 Sprint 3 Task 7 (TEST 1..6)."""

from __future__ import annotations

import time
from unittest import mock

import pytest
from _pytest.outcomes import Skipped


def test_gate_desktop_delegates_to_shared_helper() -> None:
    # Arrange
    import inspect

    import tests.test_examples as te

    fake_gate = mock.MagicMock()
    with mock.patch("importlib.import_module", return_value=fake_gate) as imp:
        # Act
        te._gate_desktop()
    # Assert
    imp.assert_called_once_with("tests.gui._require_desktop")
    fake_gate._require_windows_interactive_desktop.assert_called_once_with()
    source = inspect.getsource(te._gate_desktop)
    assert "GetDesktopWindow" not in source, "duplicated inline fallback probe must be removed"


def test_gate_desktop_skips_on_import_error() -> None:
    # Arrange
    import tests.test_examples as te

    with (
        mock.patch(
            "importlib.import_module",
            side_effect=ImportError("No module named 'tests.gui._require_desktop'"),
        ),
        pytest.raises(Skipped) as exc_info,
    ):
        # Act / Assert
        te._gate_desktop()
    # Assert: enumerated T4 display reason from the shared desktop gate.
    assert str(exc_info.value) == (
        "ENVIRONMENT_LIMITED:display - interactive desktop event loop required for demo window lifecycle"
    )


@pytest.mark.flaky(reruns=3)
def test_wait_for_settle_succeeds_immediately() -> None:
    # Arrange
    from tests.test_examples import _wait_for_settle

    # Act
    start = time.monotonic()
    result = _wait_for_settle(lambda: True, timeout_sec=2.0, poll_sec=0.05)
    elapsed = time.monotonic() - start
    # Assert
    assert result is True
    assert elapsed < 0.3, f"took too long: {elapsed}"


@pytest.mark.flaky(reruns=3)
def test_wait_for_settle_polls_until_delayed_truthy() -> None:
    # Arrange
    from tests.test_examples import _wait_for_settle

    attempts = 0

    def predicate() -> bool:
        nonlocal attempts
        attempts += 1
        return attempts >= 3

    # Act
    start = time.monotonic()
    result = _wait_for_settle(predicate, timeout_sec=2.0, poll_sec=0.05)
    elapsed = time.monotonic() - start
    # Assert
    assert result is True
    assert attempts == 3
    assert 0.05 <= elapsed <= 1.5, f"elapsed out of range: {elapsed}"


@pytest.mark.flaky(reruns=3)
def test_wait_for_settle_returns_false_on_expiry() -> None:
    # Arrange
    from tests.test_examples import _wait_for_settle

    # Act
    start = time.monotonic()
    result = _wait_for_settle(lambda: False, timeout_sec=0.2, poll_sec=0.05)
    elapsed = time.monotonic() - start
    # Assert
    assert result is False
    assert 0.15 <= elapsed <= 1.05, f"elapsed out of range: {elapsed}"


def test_workflow_5_execution_skips_headless() -> None:
    # Arrange
    import tests.test_examples as te

    with (
        mock.patch.object(
            te,
            "_gate_desktop",
            side_effect=lambda: pytest.skip(
                "ENVIRONMENT_LIMITED:display"
                " - interactive desktop event loop required for demo window lifecycle"
            ),
        ),
        mock.patch("subprocess.run") as run_mock,
        pytest.raises(Skipped),
    ):
        # Act
        te.test_workflow_5_window_execution()
    # Assert
    run_mock.assert_not_called()

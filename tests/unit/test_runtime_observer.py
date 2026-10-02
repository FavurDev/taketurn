"""TD-GP6-2 regression suite for the AsyncRuntime worker-failure observer (UT-7.1.7-7.1.10).

Red phase: the done-callback observer does not exist yet, so the
exactly-one-ERROR-log assertions are expected to fail.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import time
from typing import Any

import pytest

import taketurn._logging as logging_seam


def _wait_for_records(captured: list[str], expected: int, timeout_s: float = 2.0) -> None:
    """Poll briefly until the capture list reaches the expected length."""
    deadline = time.monotonic() + timeout_s
    while len(captured) < expected and time.monotonic() < deadline:
        time.sleep(0.02)


def test_submit_raising_coroutine_emits_exactly_one_error_log() -> None:
    """UT-7.1.7: raising coroutine emits exactly one ERROR log with type and session."""
    # Arrange
    from taketurn.runtime import AsyncRuntime

    captured: list[str] = []
    sink_id = logging_seam.add_sink(
        captured.append, level="ERROR", format_string="{level} | {message} | {extra}"
    )
    rt = AsyncRuntime()
    session_id = "ses_0123456789abcdef0123456789abcdef"
    try:

        async def failing_coro() -> None:
            raise ValueError("worker calculation failed")

        # Act
        future: concurrent.futures.Future[Any] = rt.submit(session_id, failing_coro())
        concurrent.futures.wait([future], timeout=2.0)
        _wait_for_records(captured, 1)
        # Assert
        assert future.done() is True
        assert isinstance(future.exception(), ValueError)
        assert len(captured) == 1
        assert "ERROR" in captured[0]
        assert "ValueError" in captured[0]
        assert "worker calculation failed" in captured[0]
        assert session_id in captured[0]
    finally:
        # Teardown
        rt.shutdown()
        logging_seam.remove_sink(sink_id)


def test_submit_cancelled_coroutine_produces_no_error_log() -> None:
    """UT-7.1.8: cancelled coroutine produces no error log record."""
    # Arrange
    from taketurn.runtime import AsyncRuntime

    captured: list[str] = []
    sink_id = logging_seam.add_sink(
        captured.append, level="ERROR", format_string="{level} | {message} | {extra}"
    )
    rt = AsyncRuntime()
    session_id = "ses_cancelled_test_session"
    try:

        async def long_coro() -> None:
            await asyncio.sleep(10.0)

        # Act
        future: concurrent.futures.Future[Any] = rt.submit(session_id, long_coro())
        future.cancel()
        time.sleep(0.2)
        # Assert
        assert future.cancelled() is True
        assert len(captured) == 0
    finally:
        # Teardown
        rt.shutdown()
        logging_seam.remove_sink(sink_id)


def test_submit_failed_coroutine_re_raises_original_exception_on_result() -> None:
    """UT-7.1.9: failed submit re-raises the original exception via result()."""
    # Arrange
    from taketurn.runtime import AsyncRuntime

    class CustomWorkerError(Exception):
        pass

    async def failing_coro() -> None:
        raise CustomWorkerError("specific worker failure message")

    rt = AsyncRuntime()
    try:
        # Act
        future: concurrent.futures.Future[Any] = rt.submit("ses_reraise_test", failing_coro())
        # Assert
        with pytest.raises(CustomWorkerError) as exc_info:
            future.result(timeout=2.0)
        assert "specific worker failure message" in str(exc_info.value)
        assert exc_info.traceback is not None
    finally:
        # Teardown
        rt.shutdown()


def test_submit_successful_coroutine_produces_no_log_and_returns_value() -> None:
    """UT-7.1.10: successful coroutine produces no log and returns its value."""
    # Arrange
    from taketurn.runtime import AsyncRuntime

    captured: list[str] = []
    sink_id = logging_seam.add_sink(
        captured.append, level="DEBUG", format_string="{level} | {message} | {extra}"
    )
    rt = AsyncRuntime()
    try:

        async def success_coro() -> int:
            return 42

        # Act
        future: concurrent.futures.Future[int] = rt.submit("ses_success_test", success_coro())
        result_value = future.result(timeout=2.0)
        time.sleep(0.2)
        # Assert
        assert result_value == 42
        assert len(captured) == 0
    finally:
        # Teardown
        rt.shutdown()
        logging_seam.remove_sink(sink_id)


def test_submit_redacts_secret_in_exception_message() -> None:
    """Secret redaction: tok_ secret in the exception message is masked."""
    # Arrange
    from taketurn.runtime import AsyncRuntime

    captured: list[str] = []
    sink_id = logging_seam.add_sink(
        captured.append, level="ERROR", format_string="{level} | {message} | {extra}"
    )
    rt = AsyncRuntime()
    try:

        async def failing_coro() -> None:
            raise RuntimeError("Error connecting with tok_secret_12345678")

        # Act
        future: concurrent.futures.Future[Any] = rt.submit("ses_redact_test", failing_coro())
        concurrent.futures.wait([future], timeout=2.0)
        _wait_for_records(captured, 1)
        # Assert
        assert len(captured) == 1
        assert "[REDACTED]" in captured[0]
        assert "tok_secret_12345678" not in captured[0]
    finally:
        # Teardown
        rt.shutdown()
        logging_seam.remove_sink(sink_id)


def test_submit_supports_arbitrary_session_id_object() -> None:
    """Non-string session_id objects are bound and logged safely."""
    # Arrange
    from taketurn.runtime import AsyncRuntime

    captured: list[str] = []
    sink_id = logging_seam.add_sink(
        captured.append, level="ERROR", format_string="{level} | {message} | {extra}"
    )
    rt = AsyncRuntime()
    try:

        async def failing_coro() -> None:
            raise ValueError("non-string session error")

        # Act
        future: concurrent.futures.Future[Any] = rt.submit(12345, failing_coro())
        concurrent.futures.wait([future], timeout=2.0)
        _wait_for_records(captured, 1)
        # Assert
        assert len(captured) == 1
        assert "ValueError" in captured[0]
    finally:
        # Teardown
        rt.shutdown()
        logging_seam.remove_sink(sink_id)

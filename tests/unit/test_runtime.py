"""TDD suite for AsyncRuntime + bridge replacement (Phase 2 Sprint 3 Task 1).

Covers blueprint TEST 1-8. Headless, deterministic, AAA-structured.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import time
from pathlib import Path

import pytest


def test_reentrancy_guard_raises_runtime_conflict_error() -> None:
    # Arrange
    from taketurn.errors import RuntimeConflictError
    from taketurn.runtime import AsyncRuntime

    rt = AsyncRuntime()
    try:

        async def nested() -> None:
            inner = asyncio.sleep(0)
            try:
                rt.run(inner)
            except RuntimeConflictError:
                inner.close()
                raise

        # Act
        with pytest.raises(RuntimeConflictError) as exc_info:
            rt.run(nested())
        # Assert
        assert exc_info.value.code == "TT-110"
        msg = str(exc_info.value).lower()
        assert "re-entrant" in msg or "loop" in msg
    finally:
        # Teardown
        rt.shutdown()


def test_shutdown_idempotent_and_post_shutdown_reject() -> None:
    # Arrange
    from taketurn.errors import RuntimeShutdownError
    from taketurn.runtime import AsyncRuntime

    rt = AsyncRuntime()
    # Act 1 + 2
    rt.shutdown()
    rt.shutdown()
    # Assert 1: no raise above; Act 3 / Assert 2
    coro1 = asyncio.sleep(0)
    try:
        with pytest.raises(RuntimeShutdownError) as exc_info:
            rt.submit("ses_test", coro1)
        assert exc_info.value.code == "TT-111"
    finally:
        coro1.close()
    # Act 4 / Assert 3
    coro2 = asyncio.sleep(0)
    try:
        with pytest.raises(RuntimeShutdownError) as exc_info2:
            rt.run(coro2)
        assert exc_info2.value.code == "TT-111"
    finally:
        coro2.close()


def test_exception_propagation_with_traceback_intact() -> None:
    # Arrange
    from taketurn.runtime import AsyncRuntime

    class CustomFailure(Exception):
        pass

    def _inner() -> None:
        raise CustomFailure("deep error")

    async def failing_coro() -> None:
        _inner()

    rt = AsyncRuntime()
    try:
        # Act
        with pytest.raises(CustomFailure) as exc_info:
            rt.run(failing_coro())
        # Assert
        assert str(exc_info.value) == "deep error"
        tb_names = [frame.name for frame in exc_info.traceback]
        assert "failing_coro" in tb_names
        assert "_inner" in tb_names
    finally:
        # Teardown
        rt.shutdown()


def test_session_execute_dispatches_via_runtime_and_bridge_symbol_absent() -> None:
    # Arrange
    from taketurn.runtime import AsyncRuntime
    from taketurn.session import SessionRegistry
    from tests.fixtures.fake_target import FakeTarget

    rt = AsyncRuntime()
    try:
        registry = SessionRegistry(runtime=rt)
        target = FakeTarget(target_key="test_target")
        session_id = registry.create(target)
        # Act 1
        result = registry.execute(session_id, op="ping", payload={"k": "v"})
        # Assert 1
        assert result["status"] == "ok"
        assert result["op"] == "ping"
        assert result["echo"] == {"k": "v"}
        # Act 2
        source = Path("src/taketurn/session.py").read_text(encoding="utf-8")
        # Assert 2
        assert "_dispatch_target_execute" not in source
        assert "asyncio.run(" not in source
    finally:
        # Teardown
        rt.shutdown()


def test_concurrent_submit_executes_without_blocking_overlap() -> None:
    # Arrange
    from taketurn.runtime import AsyncRuntime
    from tests.fixtures.fake_target import FakeTarget

    rt = AsyncRuntime()
    try:
        target1 = FakeTarget(target_key="t1", delay_s=0.05)
        target2 = FakeTarget(target_key="t2", delay_s=0.05)
        intervals: dict[str, tuple[float, float]] = {}

        async def run_tracked(name: str, target: FakeTarget, op: str) -> object:
            # Arrange (inner): record start, execute via FakeTarget, record end.
            start = time.monotonic()
            try:
                return await target.execute(op, {})
            finally:
                intervals[name] = (start, time.monotonic())

        # Act
        f1 = rt.submit("ses_1", run_tracked("op1", target1, "op1"))
        f2 = rt.submit("ses_2", run_tracked("op2", target2, "op2"))
        done, _ = concurrent.futures.wait([f1, f2], timeout=5.0)
        # Assert
        assert f1.done() and f2.done()
        assert f1.exception() is None
        assert f2.exception() is None
        assert len(target1.call_log) == 1 and len(target2.call_log) == 1
        s1, e1 = intervals["op1"]
        s2, e2 = intervals["op2"]
        assert s2 < e1 and s1 < e2, "execution intervals must overlap"
    finally:
        # Teardown
        rt.shutdown()


def test_facade_shutdown_exists_and_idempotent(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.errors import RuntimeShutdownError

    facade = TakeTurn(storage_root=tmp_path)
    try:
        # Act
        assert hasattr(facade, "shutdown")
        assert facade._runtime.is_running is True
        facade.shutdown()
        facade.shutdown()
        # Assert
        assert facade._runtime.is_running is False
        coro_a = asyncio.sleep(0)
        try:
            with pytest.raises(RuntimeShutdownError):
                facade._runtime.submit("ses_x", coro_a)
        finally:
            coro_a.close()
        coro_b = asyncio.sleep(0)
        try:
            with pytest.raises(RuntimeShutdownError):
                facade._runtime.run(coro_b)
        finally:
            coro_b.close()
    finally:
        # Teardown
        facade.shutdown()


def test_phase2_allowed_contains_runtime() -> None:
    # Arrange
    source = Path("tests/test_mcp_pin.py").read_text(encoding="utf-8")
    # Act
    found = '"runtime.py"' in source or "'runtime.py'" in source
    # Assert
    assert found, "PHASE2_ALLOWED must contain runtime.py"


def test_error_taxonomy_codes() -> None:
    # Arrange
    from taketurn.errors import (
        RuntimeConflictError,
        RuntimeShutdownError,
        TakeTurnError,
    )

    # Act
    conflict = RuntimeConflictError()
    shutdown_err = RuntimeShutdownError()
    custom_conflict = RuntimeConflictError("custom guidance")
    custom_shutdown = RuntimeShutdownError("custom down")
    # Assert
    assert isinstance(conflict, TakeTurnError)
    assert isinstance(shutdown_err, TakeTurnError)
    assert RuntimeConflictError.code == "TT-110"
    assert RuntimeShutdownError.code == "TT-111"
    assert "[TT-110]" in str(conflict)
    assert "[TT-111]" in str(shutdown_err)
    assert "custom guidance" in str(custom_conflict)
    assert "custom down" in str(custom_shutdown)

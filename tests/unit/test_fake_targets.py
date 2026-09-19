"""Red-phase unit tests for FakeTarget and FakeMcpTarget fixtures (Sprint 2 Task 4).

Expected to FAIL (red) until tests/fixtures/fake_target.py and
tests/fixtures/fake_mcp_target.py are implemented.
"""

from __future__ import annotations

import asyncio
import time
from unittest import mock

import pytest


def test_fake_target_conforms_to_session_target_protocol() -> None:
    # Arrange
    from taketurn.session import SessionTarget
    from tests.fixtures.fake_target import FakeTarget

    target = FakeTarget(target_key="ses_test_target_1", delay_s=0.0)
    # Act
    is_protocol = isinstance(target, SessionTarget)
    key = target.target_key()
    caps = target.required_capabilities()
    # Assert
    assert is_protocol is True
    assert key == "ses_test_target_1"
    assert caps == frozenset()


def test_fake_target_execute_delay_marker_and_result_shape() -> None:
    # Arrange
    from tests.fixtures.fake_target import FakeTarget

    target = FakeTarget(target_key="test_target_delay", delay_s=0.05)
    payload = {"action": "probe", "param": 42}
    sleep_calls: list[float] = []
    real_sleep = asyncio.sleep

    async def _recording_sleep(delay: float) -> None:
        sleep_calls.append(delay)
        await real_sleep(delay)

    async def _run() -> tuple[object, float]:
        start = time.monotonic()
        result = await target.execute(op="ping", payload=payload)
        elapsed = time.monotonic() - start
        return result, elapsed

    # Act
    with mock.patch("asyncio.sleep", side_effect=_recording_sleep):
        result, elapsed = asyncio.run(_run())
    # Assert
    assert sleep_calls == [0.05]
    assert elapsed >= 0.045
    assert result["status"] == "ok"
    assert result["op"] == "ping"
    assert result["target_key"] == "test_target_delay"
    assert result["echo"] == payload
    assert result["marker"] == "execute:ping:1"
    assert target.markers == ["execute:ping:1"]
    assert len(target.call_log) == 1


def test_fake_target_release_counter_liveness_and_execute_continue() -> None:
    # Arrange
    from tests.fixtures.fake_target import FakeTarget

    target = FakeTarget(target_key="test_target_liveness")

    async def _run() -> tuple[int, bool, int, object]:
        await target.release()
        count_after_first = target.release_count
        alive_after_first = target.alive
        await target.release()
        count_after_second = target.release_count
        post_release_exec = await target.execute("noop", {"key": "value"})
        return (
            count_after_first,
            alive_after_first,
            count_after_second,
            post_release_exec,
        )

    # Act
    count_after_first, alive_after_first, count_after_second, post_release_exec = (
        asyncio.run(_run())
    )
    # Assert
    assert count_after_first == 1
    assert alive_after_first is True
    assert count_after_second == 2
    assert target.alive is True
    assert post_release_exec["status"] == "ok"
    assert target.markers == ["release:1", "release:2", "execute:noop:1"]


def test_fake_target_empty_key_rejected() -> None:
    # Arrange
    from tests.fixtures.fake_target import FakeTarget

    invalid_keys = ["", "   ", "\t\n"]
    # Act & Assert
    for key in invalid_keys:
        with pytest.raises(ValueError, match="non-empty"):
            FakeTarget(target_key=key)


def test_fake_mcp_target_conforms_to_session_target_protocol() -> None:
    # Arrange
    from taketurn.session import SessionTarget
    from tests.fixtures.fake_mcp_target import FakeMcpTarget

    target = FakeMcpTarget(endpoint="mcp://local/server", connection_id="con_123")
    # Act
    is_protocol = isinstance(target, SessionTarget)
    key = target.target_key()
    caps = target.required_capabilities()
    # Assert
    assert is_protocol is True
    assert key == "mcp://local/server#con_123"
    assert caps == frozenset()


def test_fake_mcp_target_key_and_simulated_execution() -> None:
    # Arrange
    from tests.fixtures.fake_mcp_target import FakeMcpTarget

    target = FakeMcpTarget(endpoint="mcp://internal/tool", connection_id="con_tool_abc")
    op_payload = {"tool": "calculator", "args": {"x": 10, "y": 20}}
    # Act
    result = asyncio.run(target.execute("tools/call", op_payload))
    # Assert
    assert result["status"] == "ok"
    assert result["op"] == "tools/call"
    assert result["endpoint"] == "mcp://internal/tool"
    assert result["connection_id"] == "con_tool_abc"
    assert result["result"] == op_payload
    assert result["simulated"] is True
    assert "mcp_execute:tools/call:1" in target.markers


def test_fake_mcp_target_release_idempotent() -> None:
    # Arrange
    from tests.fixtures.fake_mcp_target import FakeMcpTarget

    target = FakeMcpTarget()

    async def _run() -> None:
        await target.release()
        await target.release()

    # Act
    asyncio.run(_run())
    # Assert
    assert target.release_count == 2
    assert target.alive is True
    assert target.markers == ["mcp_release:1", "mcp_release:2"]


def test_fake_targets_multi_instance_state_isolation() -> None:
    # Arrange
    from tests.fixtures.fake_target import FakeTarget

    target_a = FakeTarget(target_key="target_a", delay_s=0.0)
    target_b = FakeTarget(target_key="target_b", delay_s=0.0)

    async def _run() -> None:
        await target_a.execute("op_a", {"id": 1})
        await target_a.release()

    # Act
    asyncio.run(_run())
    # Assert
    assert target_a.release_count == 1
    assert target_a.markers == ["execute:op_a:1", "release:1"]
    assert len(target_a.call_log) == 1
    assert target_b.release_count == 0
    assert target_b.markers == []
    assert len(target_b.call_log) == 0


def test_fake_target_execute_release_execute_aliveness() -> None:
    # Arrange
    from tests.fixtures.fake_target import FakeTarget

    target = FakeTarget(target_key="test_target_blueprint_t8")

    async def _run() -> tuple[object, object, bool]:
        first = await target.execute("test_op", {})
        await target.release()
        alive = target.alive
        second = await target.execute("subsequent_op", {})
        return first, second, alive

    # Act
    first, second, alive = asyncio.run(_run())
    # Assert
    assert alive is True
    assert target.alive is True
    assert target.release_count == 1
    assert second["status"] == "ok"

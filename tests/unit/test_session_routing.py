"""Red-phase routing tests for SessionRegistry list_active/get/execute (Task 5)."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping

import pytest

from taketurn.errors import (
    SessionClosedError,
    SessionNotFoundError,
    TargetOperationError,
)
from taketurn.models import OperationTiming, SessionId, SessionStatus
from taketurn.session import SessionRegistry
from tests.fixtures.fake_target import FakeTarget


def test_get_unknown_session_raises_session_not_found() -> None:
    # Arrange
    registry = SessionRegistry()
    unknown_id = SessionId("ses_00000000000000000000000000000000")
    # Act
    with pytest.raises(SessionNotFoundError) as exc_info:
        registry.get(unknown_id)
    # Assert
    assert exc_info.value.code == "TT-080"
    assert str(unknown_id) in str(exc_info.value)
    assert exc_info.value.session_id == unknown_id


def test_execute_unknown_session_raises_session_not_found_no_fallback() -> None:
    # Arrange
    registry = SessionRegistry()
    target = FakeTarget(target_key="valid_target")
    live_id = registry.create(target)
    unknown_id = SessionId("ses_deadbeefdeadbeefdeadbeefdeadbeef")
    assert live_id != unknown_id
    # Act
    with pytest.raises(SessionNotFoundError) as exc_info:
        registry.execute(unknown_id, op="test_op", payload={"data": 123})
    # Assert
    assert exc_info.value.session_id == unknown_id
    assert len(target.call_log) == 0


def test_execute_closed_session_raises_session_closed_error() -> None:
    # Arrange
    registry = SessionRegistry()
    target = FakeTarget(target_key="valid_target")
    session_id = registry.create(target)
    record = registry.get(session_id)
    registry._sessions[session_id] = dataclasses.replace(
        record, status=SessionStatus.CLOSED
    )
    # Act
    with pytest.raises(SessionClosedError) as exc_info:
        registry.execute(session_id, op="test_op", payload={})
    # Assert
    assert exc_info.value.code == "TT-081"
    assert exc_info.value.session_id == session_id
    assert exc_info.value.status == "CLOSED"
    assert len(target.call_log) == 0


def test_execute_cancelling_session_raises_session_closed_error() -> None:
    # Arrange
    registry = SessionRegistry()
    target = FakeTarget(target_key="valid_target")
    session_id = registry.create(target)
    record = registry.get(session_id)
    registry._sessions[session_id] = dataclasses.replace(
        record, status=SessionStatus.CANCELLING
    )
    # Act
    with pytest.raises(SessionClosedError) as exc_info:
        registry.execute(session_id, op="test_op", payload={})
    # Assert
    assert exc_info.value.code == "TT-081"
    assert exc_info.value.status == "CANCELLING"


def test_list_active_empty_registry_returns_empty_list() -> None:
    # Arrange
    registry = SessionRegistry()
    # Act
    active = registry.list_active()
    # Assert
    assert active == []
    assert isinstance(active, list)


def test_list_active_returns_summaries_in_creation_order_omitting_tokens() -> None:
    # Arrange
    registry = SessionRegistry()
    t1 = FakeTarget(target_key="target_1")
    t2 = FakeTarget(target_key="target_2")
    s1 = registry.create(t1)
    s2 = registry.create(t2)
    # Act
    summaries = registry.list_active()
    # Assert
    assert len(summaries) == 2
    assert summaries[0].session_id == s1
    assert summaries[0].target_key == "target_1"
    assert summaries[0].status == SessionStatus.ACTIVE
    assert summaries[1].session_id == s2
    assert summaries[1].target_key == "target_2"
    assert hasattr(summaries[0], "to_dict")
    assert "token" not in summaries[0].to_dict()


def test_execute_target_operation_error_propagates_and_session_remains_usable() -> None:
    # Arrange
    class FailingFakeTarget(FakeTarget):
        async def execute(
            self, op: str, payload: Mapping[str, object]
        ) -> Mapping[str, object]:
            if op == "fail":
                self.call_log.append((op, dict(payload)))
                raise TargetOperationError(
                    op=op, target_key=self.target_id, message="target rejected op"
                )
            return await super().execute(op, payload)

    registry = SessionRegistry()
    target = FailingFakeTarget(target_key="error_target")
    session_id = registry.create(target)
    # Act & Assert (propagation)
    with pytest.raises(TargetOperationError) as exc_info:
        registry.execute(session_id, op="fail", payload={"param": "value"})
    assert exc_info.value.code == "TT-083"
    assert exc_info.value.op == "fail"
    assert exc_info.value.target_key == "error_target"
    # Act & Assert (subsequent usability)
    result = registry.execute(session_id, op="recover_op", payload={"step": 2})
    assert result["status"] == "ok"
    assert result["op"] == "recover_op"
    assert len(target.call_log) == 2


def test_execute_accepts_timing_parameter_without_error() -> None:
    # Arrange
    registry = SessionRegistry()
    target = FakeTarget(target_key="timed_target")
    session_id = registry.create(target)
    timing = OperationTiming(before_ms=50, after_ms=10)
    # Act
    result = registry.execute(session_id, op="timed_op", payload={}, timing=timing)
    # Assert
    assert result["status"] == "ok"
    assert len(target.call_log) == 1


def test_resources_attribute_absent_on_registry() -> None:
    # Arrange
    registry = SessionRegistry()
    # Act
    has_attr = hasattr(registry, "_resources")
    # Assert
    assert has_attr is False


def test_list_active_derives_resource_count_from_ledger() -> None:
    # Arrange
    from taketurn.models import ResourceKind

    registry = SessionRegistry()
    target = FakeTarget(target_key="ledger_test_target")
    session_id = registry.create(target)

    async def dummy_releaser() -> None:
        return None

    # Act & Assert (zero resources)
    summaries = registry.list_active()
    assert summaries[0].resource_count == 0
    # Act & Assert (registered resources)
    registry._ledgers[session_id].register(ResourceKind.TASK, "task_1", dummy_releaser)
    registry._ledgers[session_id].register(ResourceKind.LOCK, "lock_1", dummy_releaser)
    summaries_updated = registry.list_active()
    assert summaries_updated[0].resource_count == 2
    # Act & Assert (post-close)
    registry.close(session_id)
    summaries_closed = registry.list_active()
    assert summaries_closed == []

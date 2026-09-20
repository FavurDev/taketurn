"""Red-phase integration tests for session persistence (Phase 2 Sprint 2 Task 6).

Covers M2 UT-12 (lifecycle with FakeTarget), M2 UT-10 (persistence
roundtrip and token secrecy), and closed_at immutability.
Expected to FAIL (red) until close/persistence exist in session.py.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from taketurn.artifacts import StorageManager
from taketurn.models import ResourceKind, SessionRecord, SessionStatus
from taketurn.session import SessionRegistry
from tests.fixtures.fake_target import FakeTarget


async def _noop() -> None:
    return None


def test_session_lifecycle_with_fake_target() -> None:
    # Arrange
    target = FakeTarget(target_key="tgt_live_1")
    registry = SessionRegistry()
    session_id = registry.create(target)
    registry._ledgers[session_id].register(ResourceKind.TASK, "res_1", _noop)
    assert target.alive is True
    assert target.release_count == 0
    assert registry._ledgers[session_id].resource_count == 1
    # Act
    report = registry.close(session_id)
    exec_result = asyncio.run(target.execute("ping", {"msg": "hello"}))
    # Assert
    assert report.already_closed is False
    assert registry._ledgers[session_id].resource_count == 0
    assert target.release_count == 1
    assert target.alive is True
    assert exec_result["status"] == "ok"
    assert exec_result["echo"]["msg"] == "hello"


def test_session_persistence_roundtrip_and_token_secrecy(tmp_path: Path) -> None:
    # Arrange
    storage_manager = StorageManager(tmp_path)
    registry = SessionRegistry(storage_manager=storage_manager)
    session_id = registry.create(FakeTarget(target_key="tgt_persist"))
    raw_token_str = registry._sessions[session_id].token.unwrap()
    # Act
    report = registry.close(session_id)
    payload = storage_manager.read_json(f"sessions/{session_id}.json")
    loaded_record = SessionRecord.from_dict(payload)
    raw_text = (tmp_path / "sessions" / f"{session_id}.json").read_text(
        encoding="utf-8"
    )
    # Assert
    assert report.already_closed is False
    assert loaded_record.session_id == session_id
    assert loaded_record.status == SessionStatus.CLOSED
    assert loaded_record.closed_at is not None
    assert loaded_record.target_key == "tgt_persist"
    assert loaded_record.schema_version == 1
    assert "token" not in payload
    assert raw_token_str not in raw_text
    assert raw_token_str not in repr(registry._sessions[session_id])
    assert repr(registry._sessions[session_id].token) == "<SecretToken: [REDACTED]>"


def test_session_persistence_closed_at_immutable_on_second_close(
    tmp_path: Path,
) -> None:
    # Arrange
    storage_manager = StorageManager(tmp_path)
    registry = SessionRegistry(storage_manager=storage_manager)
    session_id = registry.create(FakeTarget(target_key="tgt_immut"))
    # Act
    registry.close(session_id)
    payload_1 = storage_manager.read_json(f"sessions/{session_id}.json")
    closed_at_str_1 = payload_1["closed_at"]
    registry.close(session_id)
    payload_2 = storage_manager.read_json(f"sessions/{session_id}.json")
    closed_at_str_2 = payload_2["closed_at"]
    # Assert
    assert closed_at_str_1 is not None
    assert closed_at_str_1 == closed_at_str_2

"""Red-phase unit tests for SessionRegistry create/attach (AC-1..AC-8)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import timezone
from typing import Any

import pytest

from taketurn.errors import SessionTargetError, TakeTurnError
from taketurn.models import SecretToken, SessionStatus
from taketurn.session import SessionRegistry


class DummyTarget:
    """SessionTarget-conforming test double."""

    def __init__(self, key: str) -> None:
        """Store the target key returned by target_key."""
        self._key = key

    def target_key(self) -> str:
        """Return the configured opaque stable identity."""
        return self._key

    def required_capabilities(self) -> frozenset[str]:
        """Return no required capabilities."""
        return frozenset()

    async def execute(
        self, op: str, payload: Mapping[str, object]
    ) -> Mapping[str, object]:
        """Return an empty result mapping."""
        return {}

    async def release(self) -> None:
        """Release nothing; idempotent no-op."""
        return None


class MockIdSource:
    """Deterministic sequential ID source matching ses_+32-hex shape."""

    def __init__(self, ids: list[str] | None = None) -> None:
        """Store the queued IDs and initialise the call count."""
        default_ids = [
            "ses_00000000000000000000000000000001",
            "ses_00000000000000000000000000000002",
            "ses_00000000000000000000000000000003",
        ]
        self._ids: list[str] = list(ids) if ids is not None else default_ids
        self.calls: int = 0

    def __call__(self) -> str:
        """Return the next queued ID."""
        self.calls += 1
        return self._ids[(self.calls - 1) % len(self._ids)]


class MockTokenSource:
    """Deterministic token source returning a fixed SecretToken."""

    def __init__(self) -> None:
        """Initialise the call count."""
        self.calls: int = 0

    def __call__(self) -> SecretToken:
        """Return the fixed mock secret token."""
        self.calls += 1
        return SecretToken("mock_secret_token_value_32_bytes_len")


def test_registry_holds_instance_state_only() -> None:
    # Arrange
    reg_a = SessionRegistry()
    reg_b = SessionRegistry()
    target_a = DummyTarget(key="target_1")
    # Act
    session_id = reg_a.create(target_a)
    # Assert
    assert (session_id in reg_a._sessions) is True
    assert (session_id in reg_b._sessions) is False
    assert len(reg_b._sessions) == 0
    import taketurn.session as registry_module

    assert not any(
        isinstance(v, dict) and len(v) > 0
        for k, v in vars(registry_module).items()
        if not (k.startswith("__") and k.endswith("__"))
    )


def test_create_issues_opaque_id_matching_format() -> None:
    # Arrange
    reg = SessionRegistry()
    target = DummyTarget(key="window_1")
    # Act
    session_id = reg.create(target)
    # Assert
    assert str(session_id).startswith("ses_") is True
    assert len(str(session_id)) == 36
    assert re.fullmatch(r"^ses_[0-9a-f]{32}$", str(session_id)) is not None


def test_attach_sets_origin_attached() -> None:
    # Arrange
    reg = SessionRegistry()
    target = DummyTarget(key="existing_target")
    # Act
    session_id = reg.attach(target)
    # Assert
    record = reg._sessions[session_id]
    assert record.origin == "attached"
    assert record.status == SessionStatus.ACTIVE
    assert record.target_key == "existing_target"


def test_sequential_sessions_receive_distinct_ids() -> None:
    # Arrange
    reg = SessionRegistry()
    t1 = DummyTarget(key="t1")
    t2 = DummyTarget(key="t2")
    # Act
    id_1 = reg.create(t1)
    id_2 = reg.create(t2)
    # Assert
    assert id_1 != id_2
    assert re.fullmatch(r"^ses_[0-9a-f]{32}$", str(id_1)) is not None
    assert re.fullmatch(r"^ses_[0-9a-f]{32}$", str(id_2)) is not None
    assert reg._sessions[id_1].session_id == id_1
    assert reg._sessions[id_2].session_id == id_2


def test_independent_registries_issue_non_colliding_ids() -> None:
    # Arrange
    reg_a = SessionRegistry()
    reg_b = SessionRegistry()
    t: Any = DummyTarget(key="shared_target_key")
    # Act
    id_a = reg_a.create(t)
    id_b = reg_b.create(t)
    # Assert
    assert id_a != id_b
    assert id_a in reg_a._sessions
    assert id_a not in reg_b._sessions
    assert id_b in reg_b._sessions
    assert id_b not in reg_a._sessions


def test_empty_target_key_raises_session_target_error_before_side_effects() -> None:
    # Arrange
    id_source = MockIdSource()
    token_source = MockTokenSource()
    reg = SessionRegistry(id_source=id_source, token_source=token_source)  # type: ignore[arg-type]
    bad_target = DummyTarget(key="")
    ws_target = DummyTarget(key="   ")
    # Act & Assert
    with pytest.raises(SessionTargetError) as exc_info:
        reg.create(bad_target)
    # Assert
    assert exc_info.value.code == "TT-082"
    assert (
        "target_key() must return a non-empty string" in exc_info.value.contract_clause
    )
    assert id_source.calls == 0
    assert token_source.calls == 0
    assert len(reg._sessions) == 0
    with pytest.raises(SessionTargetError):
        reg.attach(ws_target)
    assert id_source.calls == 0
    assert token_source.calls == 0
    assert len(reg._sessions) == 0


def test_session_record_attributes_and_secret_token_minting() -> None:
    # Arrange
    reg = SessionRegistry()
    target = DummyTarget(key="target_k")
    # Act
    session_id = reg.create(target)
    # Assert
    rec = reg._sessions[session_id]
    assert isinstance(rec.token, SecretToken) is True
    assert rec.token.unwrap() != ""
    assert rec.status == SessionStatus.ACTIVE
    assert rec.created_at.tzinfo == timezone.utc
    assert reg._ledgers[session_id].resource_count == 0


def test_session_target_error_code_and_clause_attribute() -> None:
    # Arrange
    clause = "target_key() must return a non-empty string"
    msg = "got empty string"
    # Act
    err = SessionTargetError(contract_clause=clause, message=msg)
    # Assert
    assert isinstance(err, TakeTurnError) is True
    assert err.code == "TT-082"
    assert err.contract_clause == clause
    assert "[TT-082]" in str(err)
    assert clause in str(err)
    assert msg in str(err)


def test_create_sets_origin_created() -> None:
    # Arrange
    reg = SessionRegistry()
    target = DummyTarget(key="fresh_target")
    # Act
    session_id = reg.create(target)
    # Assert
    record = reg._sessions[session_id]
    assert record.origin == "created"
    assert record.status == SessionStatus.ACTIVE
    assert record.target_key == "fresh_target"


def test_created_vs_attached_record_equivalence_origin_only() -> None:
    # Arrange
    id_source = MockIdSource(
        ["ses_00000000000000000000000000000001", "ses_00000000000000000000000000000002"]
    )
    token_source = MockTokenSource()
    reg = SessionRegistry(id_source=id_source, token_source=token_source)  # type: ignore[arg-type]
    target1 = DummyTarget(key="shared_target_key")
    target2 = DummyTarget(key="shared_target_key")
    # Act
    id1 = reg.create(target1)
    id2 = reg.attach(target2)
    rec1 = reg.get(id1)
    rec2 = reg.get(id2)
    # Assert
    assert rec1.origin == "created"
    assert rec2.origin == "attached"
    assert rec1.target_key == rec2.target_key == "shared_target_key"
    assert rec1.status == rec2.status == SessionStatus.ACTIVE
    assert rec1.schema_version == rec2.schema_version == 1
    assert rec1.closed_at is None and rec2.closed_at is None
    # Note: Task 5 _birth snapshots capabilities for both create and attach per architecture.
    # Verify both records carry equal non-None capability snapshots containing platform/backend keys.
    assert rec1.capabilities is not None and rec2.capabilities is not None
    assert rec1.capabilities == rec2.capabilities
    assert "platform" in rec1.capabilities and "backend" in rec1.capabilities
    # Note: cancel_scope_id is set to str(session_id) upon record construction.
    assert rec1.cancel_scope_id == str(id1)
    assert rec2.cancel_scope_id == str(id2)


def test_birth_sequence_side_effects_symmetry() -> None:
    # Arrange
    from taketurn.session import ResourceLedger

    reg = SessionRegistry()
    t_create = DummyTarget(key="birth_create_key")
    t_attach = DummyTarget(key="birth_attach_key")
    # Act
    s_create = reg.create(t_create)
    s_attach = reg.attach(t_attach)
    # Assert
    assert (s_create in reg._sessions and s_attach in reg._sessions) is True
    assert (s_create in reg._targets and s_attach in reg._targets) is True
    assert isinstance(reg._ledgers[s_create], ResourceLedger) is True
    assert reg._ledgers[s_create].resource_count == 0
    assert isinstance(reg._ledgers[s_attach], ResourceLedger) is True
    assert reg._ledgers[s_attach].resource_count == 0
    assert (
        reg._cancel_callbacks[s_create] == [] and reg._cancel_callbacks[s_attach] == []
    )
    assert (
        reg._in_flight_tasks[s_create] == set()
        and reg._in_flight_tasks[s_attach] == set()
    )
    assert hasattr(reg, "_resources") is False


def test_noqa_e731_absence_in_session_module() -> None:
    # Arrange
    from pathlib import Path

    session_path = Path(__file__).parents[2] / "src" / "taketurn" / "session.py"
    source_text = session_path.read_text(encoding="utf-8")
    # Act
    matches = re.findall(r"#\s*noqa:\s*E731", source_text)
    # Assert
    assert matches == []


def test_default_id_source_returns_valid_prefixed_uuid4_hex() -> None:
    # Arrange
    from taketurn.session import _default_id_source as func

    # Act
    id1 = func()
    id2 = func()
    # Assert
    assert isinstance(id1, str) and isinstance(id2, str)
    assert id1 != id2
    assert re.fullmatch(r"^ses_[0-9a-f]{32}$", id1) is not None
    assert re.fullmatch(r"^ses_[0-9a-f]{32}$", id2) is not None


def test_default_token_source_returns_valid_secret_token() -> None:
    # Arrange
    from taketurn.session import _default_token_source as func

    # Act
    tok1 = func()
    tok2 = func()
    # Assert
    assert isinstance(tok1, SecretToken) and isinstance(tok2, SecretToken)
    assert tok1.unwrap() != tok2.unwrap()
    assert len(tok1.unwrap()) > 0


def test_empty_target_key_fails_in_birth_before_id_generation() -> None:
    # Arrange
    id_source = MockIdSource()
    token_source = MockTokenSource()
    reg = SessionRegistry(id_source=id_source, token_source=token_source)  # type: ignore[arg-type]
    bad_target = DummyTarget(key="")
    # Act
    with pytest.raises(SessionTargetError):
        reg.create(bad_target)
    with pytest.raises(SessionTargetError):
        reg.attach(bad_target)
    # Assert
    assert id_source.calls == 0
    assert token_source.calls == 0
    assert len(reg._sessions) == 0

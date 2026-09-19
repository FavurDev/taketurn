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
    assert reg._resources[session_id] == []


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

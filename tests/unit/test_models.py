"""Red-phase unit tests for M1 public value types (takedown models).

Covers M1 UT-1..UT-5 plus OperationTiming validation, SecretToken elision,
defaults, SessionStatus members, M1 persisted-subset fence, and the leaf
import-surface constraint. Expected to FAIL (red) until models.py exists.
"""

from __future__ import annotations

import ast
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest


def test_connection_definition_round_trip() -> None:
    # Arrange
    from taketurn.models import ConnectionDefinition, ConnectionId

    now = datetime(2026, 9, 19, 12, 0, 0, tzinfo=timezone.utc)
    connection = ConnectionDefinition(
        connection_id=ConnectionId("con_1234567890abcdef"),
        name="primary_mcp",
        provider_kind="mcp",
        transport="stdio",
        endpoint="python -m my_mcp_server",
        created_at=now,
        allow_remote=False,
        secret_ref="vault://tokens/mcp",
        protocol_version="2026-07-28",
    )
    # Act
    payload = connection.to_dict()
    restored = ConnectionDefinition.from_dict(payload)
    # Assert
    assert restored.connection_id == connection.connection_id
    assert restored.name == connection.name
    assert restored.provider_kind == connection.provider_kind
    assert restored.transport == connection.transport
    assert restored.endpoint == connection.endpoint
    assert restored.created_at == connection.created_at
    assert restored.schema_version == 1
    assert restored.allow_remote == connection.allow_remote
    assert restored.secret_ref == connection.secret_ref
    assert restored.protocol_version == connection.protocol_version
    assert restored.extra == {}
    assert restored == connection


def test_session_record_round_trip_persisted_subset() -> None:
    # Arrange
    from taketurn.models import SecretToken, SessionId, SessionRecord, SessionStatus

    now = datetime(2026, 9, 19, 12, 0, 0, tzinfo=timezone.utc)
    record = SessionRecord(
        session_id=SessionId("ses_abcdef1234567890"),
        status=SessionStatus.ACTIVE,
        origin="created",
        target_key="window_hwnd_12345",
        created_at=now,
        closed_at=None,
        token=SecretToken("live_session_credential_abcdef123456"),
    )
    # Act
    payload = record.to_dict()
    restored = SessionRecord.from_dict(payload)
    # Assert
    assert restored.session_id == record.session_id
    assert restored.status == record.status
    assert restored.origin == record.origin
    assert restored.target_key == record.target_key
    assert restored.created_at == record.created_at
    assert restored.closed_at is None
    assert restored.schema_version == 1
    assert restored.token is None
    assert restored.extra == {}


def test_unknown_fields_preserved_in_extra() -> None:
    # Arrange
    from taketurn.models import ConnectionDefinition

    payload = {
        "schema_version": 1,
        "connection_id": "con_future_001",
        "name": "future_mcp",
        "provider_kind": "mcp",
        "transport": "streamable_http",
        "endpoint": "http://127.0.0.1:8080/mcp",
        "created_at": "2026-09-19T12:00:00+00:00",
        "custom_metadata_tag": "forward_compatibility_tag",
        "nested_future_field": {"retries": 3, "fallback": True},
    }
    # Act
    connection = ConnectionDefinition.from_dict(payload)
    serialized = connection.to_dict()
    # Assert
    assert connection.extra["custom_metadata_tag"] == "forward_compatibility_tag"
    assert connection.extra["nested_future_field"] == {"retries": 3, "fallback": True}
    assert serialized["custom_metadata_tag"] == "forward_compatibility_tag"
    assert serialized["nested_future_field"] == {"retries": 3, "fallback": True}
    # Act (second round)
    again = ConnectionDefinition.from_dict(serialized)
    # Assert
    assert again.extra["custom_metadata_tag"] == "forward_compatibility_tag"
    assert again.extra["nested_future_field"] == {"retries": 3, "fallback": True}


def test_schema_version_unsupported_major_rejected_connection() -> None:
    # Arrange
    from taketurn.errors import SchemaVersionError
    from taketurn.models import ConnectionDefinition

    payload = {
        "schema_version": 2,
        "connection_id": "con_v2_unsupported",
        "name": "unsupported_version_mcp",
        "provider_kind": "mcp",
        "transport": "stdio",
        "endpoint": "python -m server",
        "created_at": "2026-09-19T12:00:00+00:00",
    }
    # Act & Assert
    with pytest.raises(SchemaVersionError) as exc_info:
        ConnectionDefinition.from_dict(payload)
    assert "2" in str(exc_info.value)
    assert "1" in str(exc_info.value)


def test_schema_version_unsupported_major_rejected_session() -> None:
    # Arrange
    from taketurn.errors import SchemaVersionError
    from taketurn.models import SessionRecord

    payload = {
        "schema_version": 2,
        "session_id": "ses_v2_unsupported",
        "status": "ACTIVE",
        "origin": "created",
        "target_key": "target",
        "created_at": "2026-09-19T12:00:00+00:00",
    }
    # Act & Assert
    with pytest.raises(SchemaVersionError) as exc_info:
        SessionRecord.from_dict(payload)
    assert "2" in str(exc_info.value)
    assert "1" in str(exc_info.value)


def test_from_dict_type_mismatch_raises_value_error() -> None:
    # Arrange
    from taketurn.models import ConnectionDefinition, SessionRecord

    payload_bad_name = {
        "schema_version": 1,
        "connection_id": "con_001",
        "name": 12345,
        "provider_kind": "mcp",
        "transport": "stdio",
        "endpoint": "command",
        "created_at": "2026-09-19T12:00:00+00:00",
    }
    payload_bad_status = {
        "schema_version": 1,
        "session_id": "ses_001",
        "status": "NON_EXISTENT_STATUS",
        "origin": "created",
        "target_key": "target",
        "created_at": "2026-09-19T12:00:00+00:00",
    }
    payload_bad_remote = {
        "schema_version": 1,
        "connection_id": "con_001",
        "name": "n",
        "provider_kind": "mcp",
        "transport": "stdio",
        "endpoint": "command",
        "created_at": "2026-09-19T12:00:00+00:00",
        "allow_remote": "yes",
    }
    payload_bad_dt = {
        "schema_version": 1,
        "connection_id": "con_001",
        "name": "n",
        "provider_kind": "mcp",
        "transport": "stdio",
        "endpoint": "command",
        "created_at": "not-a-datetime",
    }
    # Act & Assert
    with pytest.raises(ValueError, match="name"):
        ConnectionDefinition.from_dict(payload_bad_name)
    with pytest.raises(ValueError, match="status"):
        SessionRecord.from_dict(payload_bad_status)
    with pytest.raises(ValueError, match="allow_remote"):
        ConnectionDefinition.from_dict(payload_bad_remote)
    with pytest.raises(ValueError, match="created_at"):
        ConnectionDefinition.from_dict(payload_bad_dt)


def test_secret_token_omitted_from_to_dict_and_json() -> None:
    # Arrange
    from taketurn.models import SecretToken, SessionId, SessionRecord, SessionStatus

    secret_value = "super_sensitive_token_bytes_xyz_789"
    record = SessionRecord(
        session_id=SessionId("ses_secret_test_001"),
        status=SessionStatus.ACTIVE,
        origin="created",
        target_key="target_1",
        created_at=datetime(2026, 9, 19, 12, 0, 0, tzinfo=timezone.utc),
        token=SecretToken(secret_value),
    )
    # Act
    serialized = record.to_dict()
    json_string = json.dumps(serialized)
    # Assert
    assert "token" not in serialized
    assert secret_value not in json_string
    assert "[REDACTED]" not in json_string


def test_secret_token_repr_and_str_elides_value() -> None:
    # Arrange
    from taketurn.models import SecretToken

    secret_value = "super_sensitive_token_bytes_xyz_789"
    token = SecretToken(secret_value)
    # Act
    str_repr = str(token)
    repr_repr = repr(token)
    # Assert
    assert secret_value not in str_repr
    assert secret_value not in repr_repr
    assert str_repr == "<SecretToken: [REDACTED]>"
    assert repr_repr == "<SecretToken: [REDACTED]>"
    assert token.unwrap() == secret_value


def test_secret_token_equality_semantics() -> None:
    # Arrange
    from taketurn.models import SecretToken

    # Act
    a = SecretToken("same-value")
    b = SecretToken("same-value")
    c = SecretToken("other-value")
    # Assert
    assert a == b
    assert a != c
    assert (a == "same-value") is False


def test_operation_timing_construction_validation() -> None:
    # Arrange
    from taketurn.models import OperationTiming

    # Act
    valid_timing = OperationTiming(before_ms=100, after_ms=200, timeout_ms=5000)
    default_timing = OperationTiming()
    # Assert
    assert (valid_timing.before_ms, valid_timing.after_ms, valid_timing.timeout_ms) == (
        100,
        200,
        5000,
    )
    assert default_timing.before_ms == 0
    assert default_timing.after_ms == 0
    assert default_timing.timeout_ms is None
    with pytest.raises(ValueError, match="before_ms"):
        OperationTiming(before_ms=-1)
    with pytest.raises(ValueError, match="after_ms"):
        OperationTiming(after_ms=-5)
    with pytest.raises(ValueError, match="before_ms"):
        OperationTiming(before_ms=True)
    with pytest.raises(ValueError, match="before_ms"):
        OperationTiming(before_ms=12.5)
    with pytest.raises(ValueError, match="timeout_ms"):
        OperationTiming(timeout_ms=-100)
    with pytest.raises(ValueError, match="timeout_ms"):
        OperationTiming(timeout_ms=1.5)


def test_operation_timing_frozen() -> None:
    # Arrange
    import dataclasses

    from taketurn.models import OperationTiming

    timing = OperationTiming()
    # Act & Assert
    with pytest.raises(dataclasses.FrozenInstanceError):
        timing.before_ms = 5  # type: ignore[misc]


def test_connection_definition_defaults() -> None:
    # Arrange
    from taketurn.models import ConnectionDefinition, ConnectionId

    now = datetime(2026, 9, 19, 12, 0, 0, tzinfo=timezone.utc)
    # Act
    conn = ConnectionDefinition(
        connection_id=ConnectionId("con_x"),
        name="n",
        provider_kind="mcp",
        transport="stdio",
        endpoint="cmd",
        created_at=now,
    )
    # Assert
    assert conn.allow_remote is False
    assert conn.secret_ref is None
    assert conn.protocol_version is None
    assert conn.schema_version == 1


def test_session_status_members() -> None:
    # Arrange
    from taketurn.models import SessionStatus

    # Act & Assert
    assert SessionStatus("ACTIVE") is SessionStatus.ACTIVE
    assert SessionStatus("CANCELLING") is SessionStatus.CANCELLING
    assert SessionStatus("CLOSED") is SessionStatus.CLOSED
    assert {s.value for s in SessionStatus} == {"ACTIVE", "CANCELLING", "CLOSED"}


def test_session_record_m1_persisted_subset_only() -> None:
    # Arrange
    import dataclasses

    from taketurn.models import SessionRecord

    # Act
    field_names = {f.name for f in dataclasses.fields(SessionRecord)}
    # Assert
    assert field_names == {
        "session_id",
        "status",
        "origin",
        "target_key",
        "created_at",
        "schema_version",
        "api_version",
        "closed_at",
        "token",
        "capabilities",
        "cancel_scope_id",
        "extra",
    }


def test_models_import_surface_is_leaf() -> None:
    # Arrange
    source_path = Path("src/taketurn/models.py")
    # Act
    assert source_path.is_file(), "src/taketurn/models.py is missing (red phase)"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    # Assert
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module is not None
            and node.module.startswith("taketurn")
        ):
            assert node.module == "taketurn.errors", f"models.py imports from {node.module}"
            names = [a.name for a in node.names]
            assert names == [
                "SchemaVersionError",
                "SecretTokenEmptyError",
            ], f"unexpected names {names}"
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("taketurn"), f"models.py imports {alias.name}"
    text = source_path.read_text(encoding="utf-8")
    assert "pydantic" not in text
    assert "marshmallow" not in text


def test_resource_kind_enum_members_and_values() -> None:
    # Arrange
    from taketurn.models import ResourceKind

    expected = ["TASK", "LOCK", "FILE_HANDLE", "TOKEN", "INPUT_HOLD", "CONNECTION"]
    # Act
    names = [m.name for m in ResourceKind]
    values = [m.value for m in ResourceKind]
    # Assert
    assert names == expected
    assert values == expected
    assert ResourceKind.CONNECTION.value == "CONNECTION"
    assert isinstance(ResourceKind.CONNECTION, str)
    assert len(list(ResourceKind)) == 6


def test_cleanup_warning_round_trip_with_all_kinds() -> None:
    # Arrange
    from taketurn.models import CleanupWarning, ResourceKind

    # Act & Assert (one observable outcome per kind: exact round-trip identity)
    for kind in ResourceKind:
        payload = {
            "schema_version": 1,
            "kind": kind.value,
            "handle": f"handle_{kind.value.lower()}",
            "message": f"err_{kind.value.lower()}",
        }
        # Act
        warning = CleanupWarning.from_dict(payload)
        serialized = warning.to_dict()
        # Assert
        assert warning.kind == kind
        assert serialized == payload


def test_session_record_round_trip_with_cleanup_warning_non_connection() -> None:
    # Arrange
    from taketurn.models import CloseReport, ResourceKind

    payload: dict[str, object] = {
        "schema_version": 1,
        "session_id": "ses_abcdef1234567890",
        "already_closed": False,
        "released": ["h1"],
        "warnings": [
            {"schema_version": 1, "kind": "FILE_HANDLE", "handle": "h1", "message": "m1"},
            {"schema_version": 1, "kind": "TASK", "handle": "t1", "message": "m2"},
        ],
    }
    # Act
    report = CloseReport.from_dict(payload)
    serialized = report.to_dict()
    # Assert
    assert report.warnings[0].kind is ResourceKind.FILE_HANDLE
    assert report.warnings[1].kind is ResourceKind.TASK
    assert serialized == payload


def test_secret_token_empty_raises_typed_error() -> None:
    # Arrange
    import taketurn.errors as errors_module

    from taketurn.models import SecretToken

    SecretTokenEmptyError = getattr(errors_module, "SecretTokenEmptyError")
    # Act & Assert
    with pytest.raises(SecretTokenEmptyError) as exc_info:
        SecretToken("")
    exc = exc_info.value
    assert isinstance(exc, ValueError) is True
    assert isinstance(exc, errors_module.TakeTurnError) is True
    assert exc.code == "TT-146"
    assert exc.envelope() == {"code": "TT-146", "message": "value must be a non-empty string"}


def test_secret_token_rejects_non_string_types_with_typed_error() -> None:
    # Arrange
    import taketurn.errors as errors_module

    from taketurn.models import SecretToken

    SecretTokenEmptyError = getattr(errors_module, "SecretTokenEmptyError")
    # Act & Assert
    for bad in (None, 123, []):
        with pytest.raises(SecretTokenEmptyError) as exc_info:
            SecretToken(bad)  # type: ignore[arg-type]
        assert exc_info.value.code == "TT-146"


def test_secret_token_accepts_valid_value_and_redacts() -> None:
    # Arrange
    from taketurn.models import SecretToken

    token_val = "secret_api_key_xyz_789"
    # Act
    tok = SecretToken(token_val)
    # Assert
    assert tok.unwrap() == token_val
    assert str(tok) == "<SecretToken: [REDACTED]>"
    assert repr(tok) == "<SecretToken: [REDACTED]>"

"""Gap-closure tests for models.py line coverage (Sprint 4 Task 9)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from taketurn.errors import SchemaVersionError
from taketurn.models import (
    CleanupWarning,
    CloseReport,
    ConnectionDefinition,
    ConnectionId,
    ResourceKind,
    SecretToken,
    SessionId,
    SessionRecord,
    SessionStatus,
    SessionSummary,
)


def _now() -> datetime:
    # Arrange helper.
    return datetime(2026, 9, 19, 12, 0, 0, tzinfo=timezone.utc)


def test_secret_token_guards() -> None:
    # Arrange / Act / Assert
    with pytest.raises(ValueError):
        SecretToken("")
    with pytest.raises(ValueError):
        SecretToken(123)  # type: ignore[arg-type]


def test_cleanup_warning_round_trip_and_guards() -> None:
    # Arrange
    warn = CleanupWarning(kind=ResourceKind.TASK, handle="h1", message="m")
    # Act
    payload = warn.to_dict()
    restored = CleanupWarning.from_dict(payload)
    # Assert
    assert restored == warn
    assert payload["schema_version"] == 1
    with pytest.raises(ValueError):
        CleanupWarning.from_dict(["x"])  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        CleanupWarning.from_dict(
            {"schema_version": True, "kind": "TASK", "handle": "h", "message": "m"}
        )
    with pytest.raises(SchemaVersionError):
        CleanupWarning.from_dict(
            {"schema_version": 9, "kind": "TASK", "handle": "h", "message": "m"}
        )
    with pytest.raises(ValueError):
        CleanupWarning.from_dict(
            {"schema_version": 1, "kind": 5, "handle": "h", "message": "m"}
        )
    with pytest.raises(ValueError):
        CleanupWarning.from_dict(
            {"schema_version": 1, "kind": "NOPE", "handle": "h", "message": "m"}
        )
    with pytest.raises(ValueError):
        CleanupWarning.from_dict(
            {"schema_version": 1, "kind": "TASK", "handle": "", "message": "m"}
        )
    with pytest.raises(ValueError):
        CleanupWarning.from_dict(
            {"schema_version": 1, "kind": "TASK", "handle": "h", "message": 7}
        )


def test_session_summary_round_trip_and_guards() -> None:
    # Arrange
    summary = SessionSummary(
        session_id=SessionId("ses_1"),
        status=SessionStatus.ACTIVE,
        origin="created",
        target_key="tk",
        created_at=_now(),
        resource_count=2,
        extra={"note": "x"},
    )
    # Act
    payload = summary.to_dict()
    restored = SessionSummary.from_dict(payload)
    # Assert
    assert restored == summary
    assert payload["note"] == "x"
    with pytest.raises(ValueError):
        SessionSummary.from_dict([])  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        SessionSummary.from_dict({"session_id": "s"})
    with pytest.raises(ValueError):
        SessionSummary.from_dict(
            {
                "schema_version": 1,
                "session_id": "",
                "status": "ACTIVE",
                "origin": "created",
                "target_key": "t",
                "created_at": _now().isoformat(),
            }
        )
    with pytest.raises(ValueError):
        SessionSummary.from_dict(
            {
                "schema_version": 1,
                "session_id": "s",
                "status": 5,
                "origin": "created",
                "target_key": "t",
                "created_at": _now().isoformat(),
            }
        )
    with pytest.raises(ValueError):
        SessionSummary.from_dict(
            {
                "schema_version": 1,
                "session_id": "s",
                "status": "BOGUS",
                "origin": "created",
                "target_key": "t",
                "created_at": _now().isoformat(),
            }
        )
    with pytest.raises(ValueError):
        SessionSummary.from_dict(
            {
                "schema_version": 1,
                "session_id": "s",
                "status": "ACTIVE",
                "origin": "weird",
                "target_key": "t",
                "created_at": _now().isoformat(),
            }
        )
    with pytest.raises(ValueError):
        SessionSummary.from_dict(
            {
                "schema_version": 1,
                "session_id": "s",
                "status": "ACTIVE",
                "origin": "created",
                "target_key": "",
                "created_at": _now().isoformat(),
            }
        )
    with pytest.raises(ValueError):
        SessionSummary.from_dict(
            {
                "schema_version": 1,
                "session_id": "s",
                "status": "ACTIVE",
                "origin": "created",
                "target_key": "t",
                "created_at": "nope",
            }
        )
    with pytest.raises(ValueError):
        SessionSummary.from_dict(
            {
                "schema_version": 1,
                "session_id": "s",
                "status": "ACTIVE",
                "origin": "created",
                "target_key": "t",
                "created_at": _now().isoformat(),
                "resource_count": -1,
            }
        )
    with pytest.raises(ValueError):
        SessionSummary.from_dict(
            {
                "schema_version": 1,
                "session_id": "s",
                "status": "ACTIVE",
                "origin": "created",
                "target_key": "t",
                "created_at": _now().isoformat(),
                "resource_count": True,
            }
        )
    with pytest.raises(ValueError):
        SessionSummary.from_dict(
            {
                "schema_version": 1,
                "session_id": "s",
                "status": "ACTIVE",
                "origin": "created",
                "target_key": "t",
                "created_at": 123,
            }
        )


def test_close_report_round_trip_and_guards() -> None:
    # Arrange
    warn = CleanupWarning(kind=ResourceKind.LOCK, handle="h", message="m")
    report = CloseReport(
        session_id=SessionId("ses_9"),
        already_closed=True,
        released=("a", "b"),
        warnings=(warn,),
        extra={"k": "v"},
    )
    # Act
    payload = report.to_dict()
    restored = CloseReport.from_dict(payload)
    # Assert
    assert restored == report
    assert payload["k"] == "v"
    with pytest.raises(ValueError):
        CloseReport.from_dict("x")  # type: ignore[arg-type]
    with pytest.raises(SchemaVersionError):
        CloseReport.from_dict({"schema_version": 5, "session_id": "s"})
    with pytest.raises(ValueError):
        CloseReport.from_dict({"schema_version": 1, "session_id": ""})
    with pytest.raises(ValueError):
        CloseReport.from_dict(
            {"schema_version": 1, "session_id": "s", "already_closed": "yes"}
        )
    with pytest.raises(ValueError):
        CloseReport.from_dict({"schema_version": 1, "session_id": "s", "released": "a"})
    with pytest.raises(ValueError):
        CloseReport.from_dict(
            {"schema_version": 1, "session_id": "s", "released": ["a", 5]}
        )
    with pytest.raises(ValueError):
        CloseReport.from_dict({"schema_version": 1, "session_id": "s", "warnings": "w"})
    with pytest.raises(ValueError):
        CloseReport.from_dict(
            {"schema_version": 1, "session_id": "s", "warnings": ["w"]}
        )


def test_getattr_operation_timing_and_error() -> None:
    # Arrange
    import taketurn.models as models_mod

    # Act
    timing_cls = models_mod.__getattr__("OperationTiming")
    # Assert
    assert timing_cls.__name__ == "OperationTiming"
    with pytest.raises(AttributeError):
        models_mod.__getattr__("Nope")


def test_require_schema_version_bool_rejected() -> None:
    # Arrange
    from taketurn.models import _require_schema_version

    # Act / Assert
    with pytest.raises(ValueError):
        _require_schema_version({"schema_version": True}, 1)


def test_parse_created_at_guards() -> None:
    # Arrange
    from taketurn.models import _parse_created_at

    # Act / Assert
    with pytest.raises(ValueError):
        _parse_created_at(123)
    with pytest.raises(ValueError):
        _parse_created_at("not-a-date")


def test_connection_definition_guards_and_extra_collision() -> None:
    # Arrange
    base: dict[str, Any] = {
        "schema_version": 1,
        "connection_id": "con_1",
        "name": "n",
        "provider_kind": "mcp",
        "transport": "stdio",
        "endpoint": "cmd",
        "created_at": _now().isoformat(),
    }
    # Act / Assert
    with pytest.raises(ValueError):
        ConnectionDefinition.from_dict(["x"])  # type: ignore[arg-type]
    bad = dict(base)
    bad["connection_id"] = ""
    with pytest.raises(ValueError):
        ConnectionDefinition.from_dict(bad)
    bad = dict(base)
    bad["provider_kind"] = "http"
    with pytest.raises(ValueError):
        ConnectionDefinition.from_dict(bad)
    bad = dict(base)
    bad["transport"] = "ws"
    with pytest.raises(ValueError):
        ConnectionDefinition.from_dict(bad)
    bad = dict(base)
    bad["endpoint"] = ""
    with pytest.raises(ValueError):
        ConnectionDefinition.from_dict(bad)
    bad = dict(base)
    bad["secret_ref"] = 5
    with pytest.raises(ValueError):
        ConnectionDefinition.from_dict(bad)
    bad = dict(base)
    bad["protocol_version"] = 5
    with pytest.raises(ValueError):
        ConnectionDefinition.from_dict(bad)
    conn = ConnectionDefinition(
        connection_id=ConnectionId("con_1"),
        name="n",
        provider_kind="mcp",
        transport="stdio",
        endpoint="cmd",
        created_at=_now(),
        extra={"name": "shadow", "custom": 1},
    )
    payload = conn.to_dict()
    assert payload["name"] == "n"
    assert payload["custom"] == 1


def test_session_record_guards_and_token_omission() -> None:
    # Arrange
    base: dict[str, Any] = {
        "schema_version": 1,
        "session_id": "ses_1",
        "status": "ACTIVE",
        "origin": "created",
        "target_key": "t",
        "created_at": _now().isoformat(),
    }
    # Act / Assert
    with pytest.raises(ValueError):
        SessionRecord.from_dict("x")  # type: ignore[arg-type]
    bad = dict(base)
    bad["session_id"] = ""
    with pytest.raises(ValueError):
        SessionRecord.from_dict(bad)
    bad = dict(base)
    bad["status"] = 5
    with pytest.raises(ValueError):
        SessionRecord.from_dict(bad)
    bad = dict(base)
    bad["origin"] = "x"
    with pytest.raises(ValueError):
        SessionRecord.from_dict(bad)
    bad = dict(base)
    bad["target_key"] = ""
    with pytest.raises(ValueError):
        SessionRecord.from_dict(bad)
    bad = dict(base)
    bad["closed_at"] = 5
    with pytest.raises(ValueError):
        SessionRecord.from_dict(bad)
    bad = dict(base)
    bad["closed_at"] = "nope"
    with pytest.raises(ValueError):
        SessionRecord.from_dict(bad)
    bad = dict(base)
    bad["capabilities"] = "x"
    with pytest.raises(ValueError):
        SessionRecord.from_dict(bad)
    bad = dict(base)
    bad["cancel_scope_id"] = 5
    with pytest.raises(ValueError):
        SessionRecord.from_dict(bad)
    rec = SessionRecord(
        session_id=SessionId("ses_1"),
        status=SessionStatus.ACTIVE,
        origin="created",
        target_key="t",
        created_at=_now(),
        closed_at=_now(),
        token=SecretToken("sekret"),
        capabilities={"a": 1},
        extra={"token": "shadow", "z": 2},
    )
    payload = rec.to_dict()
    assert "sekret" not in str(payload)
    assert payload["z"] == 2
    assert payload["closed_at"] is not None
    parsed = SessionRecord.from_dict({**payload, "token": "sekret", "extra2": 1})
    assert parsed.token is None
    assert parsed.extra.get("extra2") == 1
    assert parsed.capabilities == {"a": 1}

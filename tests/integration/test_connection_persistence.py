"""Cross-process connection persistence integration tests (Phase 2 Sprint 4 Task 2).

Covers M3 UT-15 (cross-process round-trip via a fresh interpreter) and UT-16
(negative root isolation), plus on-disk layout and subprocess stderr surfacing.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from taketurn import ConnectionDefinition, ConnectionId, TakeTurn
from taketurn.errors import ConnectionNotFoundError

_READER_CODE = (
    "import json, sys, pathlib; import taketurn; "
    "root = pathlib.Path(sys.argv[1]); cid = sys.argv[2]; "
    "tt = taketurn.TakeTurn(storage_root=root); "
    "conn_def = tt.connections.get(cid); "
    "print(json.dumps(conn_def.to_dict()))"
)


def _run_subprocess_reader(
    storage_root: Path, connection_id: str
) -> tuple[int, str, str]:
    """Read a connection definition in a fresh interpreter via subprocess.

    Args:
        storage_root: Storage root the child facade opens.
        connection_id: Connection ID the child retrieves.

    Returns:
        Tuple of (returncode, stdout, stderr) from the child process.
    """
    proc = subprocess.run(
        [sys.executable, "-c", _READER_CODE, str(storage_root), connection_id],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return proc.returncode, proc.stdout, proc.stderr


def test_connection_persistence_cross_process_roundtrip(tmp_path: Path) -> None:
    # Arrange
    tt_primary = TakeTurn(storage_root=tmp_path)
    original_def = ConnectionDefinition(
        connection_id=ConnectionId("con_roundtrip123"),
        name="postgres-mcp",
        provider_kind="mcp",
        transport="stdio",
        endpoint="npx -y @modelcontextprotocol/server-postgres postgres://localhost/db",
        created_at=datetime(2026, 9, 20, 12, 0, 0, tzinfo=timezone.utc),
        schema_version=1,
        allow_remote=True,
        secret_ref="env:PG_PASSWORD",
        protocol_version="2026-07-28",
        extra={"custom_tag": "analytics", "retry_count": 3},
    )
    registered_id = tt_primary.connections.register(original_def)
    assert registered_id == original_def.connection_id
    # Act
    returncode, stdout, stderr = _run_subprocess_reader(tmp_path, str(registered_id))
    # Assert
    assert returncode == 0, f"Subprocess failed.\nSTDOUT: {stdout}\nSTDERR: {stderr}"
    child_dict = json.loads(stdout.strip())
    assert child_dict["connection_id"] == "con_roundtrip123"
    assert child_dict["name"] == "postgres-mcp"
    assert child_dict["provider_kind"] == "mcp"
    assert child_dict["transport"] == "stdio"
    assert (
        child_dict["endpoint"]
        == "npx -y @modelcontextprotocol/server-postgres postgres://localhost/db"
    )
    assert child_dict["allow_remote"] is True
    assert child_dict["secret_ref"] == "env:PG_PASSWORD"
    assert child_dict["protocol_version"] == "2026-07-28"
    assert child_dict["schema_version"] == 1
    assert child_dict["created_at"] == original_def.created_at.isoformat()
    assert child_dict["custom_tag"] == "analytics"
    assert child_dict["retry_count"] == 3
    deserialized_def = ConnectionDefinition.from_dict(child_dict)
    assert deserialized_def == original_def


def test_connection_persistence_negative_root_isolation(tmp_path: Path) -> None:
    # Arrange
    root_a = tmp_path / "root_a"
    root_b = tmp_path / "root_b"
    tt_a = TakeTurn(storage_root=root_a)
    tt_b = TakeTurn(storage_root=root_b)
    conn_def = ConnectionDefinition(
        connection_id=ConnectionId("con_isolated_1"),
        name="root-a-service",
        provider_kind="mcp",
        transport="streamable_http",
        endpoint="http://localhost:8080/mcp",
        created_at=datetime.now(timezone.utc),
    )
    tt_a.connections.register(conn_def)
    # Act
    list_b = tt_b.connections.list()
    # Assert
    assert len(list_b) == 0
    assert list_b == []
    with pytest.raises(ConnectionNotFoundError):
        tt_b.connections.get("con_isolated_1")
    assert (root_b / "connections" / "con_isolated_1.json").exists() is False
    assert (root_a / "connections" / "con_isolated_1.json").exists() is True


def test_connection_persisted_file_layout(tmp_path: Path) -> None:
    # Arrange
    tt = TakeTurn(storage_root=tmp_path)
    conn_def = ConnectionDefinition(
        connection_id=ConnectionId(""),
        name="layout-test-service",
        provider_kind="mcp",
        transport="stdio",
        endpoint="cmd /c echo test",
        created_at=datetime.now(timezone.utc),
    )
    # Act
    issued_id = tt.connections.register(conn_def)
    file_path = tmp_path / "connections" / f"{issued_id}.json"
    payload = json.loads(file_path.read_text(encoding="utf-8"))
    # Assert
    assert str(issued_id).startswith("con_") is True
    assert len(str(issued_id)) > 4
    assert file_path.is_file() is True
    assert payload["schema_version"] == 1
    assert payload["connection_id"] == str(issued_id)
    assert payload["name"] == "layout-test-service"
    assert "secret_ref" in payload and payload["secret_ref"] is None


def test_connection_persistence_subprocess_stderr_surfacing(tmp_path: Path) -> None:
    # Arrange
    TakeTurn(storage_root=tmp_path)
    missing_id = "con_nonexistent_999"
    # Act
    returncode, stdout, stderr = _run_subprocess_reader(tmp_path, missing_id)
    # Assert
    assert returncode != 0
    assert "ConnectionNotFoundError" in stderr
    assert missing_id in stderr
    diag_msg = (
        f"Subprocess exited with code {returncode}.\nSTDOUT: {stdout}\nSTDERR: {stderr}"
    )
    assert "STDERR:" in diag_msg and "ConnectionNotFoundError" in diag_msg

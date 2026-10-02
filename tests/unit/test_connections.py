"""Red-phase unit tests for ConnectionRegistry persistence (AC-1..AC-5, UT-13/UT-14)."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, cast

import pytest

from taketurn.artifacts import StorageManager
from taketurn.connections import ConnectionRegistry, _default_id_source
from taketurn.errors import ConnectionExistsError, ConnectionNotFoundError
from taketurn.models import ConnectionDefinition, ConnectionId


class MockIdSource:
    """Deterministic ID generator queueing con_-prefixed 32-hex IDs."""

    def __init__(self, ids: list[str] | None = None) -> None:
        """Store the queued IDs and initialise the call count."""
        default_ids = [
            "con_00000000000000000000000000000001",
            "con_00000000000000000000000000000002",
            "con_00000000000000000000000000000003",
        ]
        self._ids: list[str] = list(ids) if ids is not None else default_ids
        self.calls: int = 0

    def __call__(self) -> str:
        """Return the next queued ID."""
        self.calls += 1
        return self._ids[(self.calls - 1) % len(self._ids)]


def _make_definition(
    name: str = "srv_a",
    connection_id: str = "con_1",
    endpoint: str = "http://localhost:8000",
    transport: Literal["streamable_http", "stdio"] = "streamable_http",
    secret_ref: str | None = "SEC_KEY",
) -> ConnectionDefinition:
    return ConnectionDefinition(
        connection_id=ConnectionId(connection_id),
        name=name,
        provider_kind="mcp",
        transport=transport,
        endpoint=endpoint,
        created_at=datetime.now(timezone.utc),
        allow_remote=False,
        secret_ref=secret_ref,
        protocol_version="2026-07-28",
        extra={"custom_field": "val"},
    )


def test_register_persists_valid_definition_and_roundtrips_intact(
    tmp_path: Path,
) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    reg = ConnectionRegistry(storage_manager=storage)
    valid_def = _make_definition()
    # Act
    cid = reg.register(valid_def)
    loaded_def = reg.get(cid)
    raw_json = storage.read_json(f"connections/{cid}.json")
    # Assert
    assert cid == "con_1"
    assert loaded_def == valid_def
    assert raw_json["schema_version"] == 1


def test_ut13_register_duplicate_name_raises_connection_exists_and_preserves_original(
    tmp_path: Path,
) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    reg = ConnectionRegistry(storage_manager=storage)
    def1 = _make_definition(name="server_dup", endpoint="http://first.endpoint")
    id1 = reg.register(def1)
    initial_stored = storage.read_json(f"connections/{id1}.json")
    def2 = _make_definition(name="server_dup", endpoint="http://second.endpoint")
    # Act
    with pytest.raises(ConnectionExistsError) as exc_info:
        reg.register(def2, replace=False)
    # Assert
    assert exc_info.value.code == "TT-101"
    assert exc_info.value.name == "server_dup"
    assert exc_info.value.existing_id == str(id1)
    assert "[TT-101]" in str(exc_info.value)
    assert storage.read_json(f"connections/{id1}.json") == initial_stored


def test_ut14_remove_semantics_existing_and_absent(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    reg = ConnectionRegistry(storage_manager=storage)
    cid = reg.register(_make_definition())
    assert len(reg.list()) == 1
    # Act & Assert (removal of existing)
    res1 = reg.remove(cid)
    assert res1 is True
    assert reg.list() == []
    with pytest.raises(ConnectionNotFoundError):
        reg.get(cid)
    # Act & Assert (removal of absent)
    res2 = reg.remove("con_nonexistent_999")
    assert res2 is False


def test_register_empty_name_raises_value_error_before_storage(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    mock_id_source = MockIdSource()
    reg = ConnectionRegistry(storage_manager=storage, id_source=mock_id_source)
    empty_def = _make_definition(name="")
    ws_def = _make_definition(name="   ")
    # Act & Assert
    with pytest.raises(ValueError, match="name must be a non-empty string"):
        reg.register(empty_def)
    with pytest.raises(ValueError, match="name must be a non-empty string"):
        reg.register(ws_def)
    assert mock_id_source.calls == 0
    assert storage.list_json("connections") == []


def test_register_unknown_transport_raises_value_error_before_storage(
    tmp_path: Path,
) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    mock_id_source = MockIdSource()
    reg = ConnectionRegistry(storage_manager=storage, id_source=mock_id_source)
    bad_transport = cast("Literal['streamable_http', 'stdio']", "http_sse")
    bad_def = _make_definition(transport=bad_transport)
    # Act & Assert
    with pytest.raises(ValueError, match="transport must be 'streamable_http' or 'stdio'"):
        reg.register(bad_def)
    assert mock_id_source.calls == 0
    assert storage.list_json("connections") == []


def test_persisted_connection_payload_excludes_credentials(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    reg = ConnectionRegistry(storage_manager=storage)
    def_obj = _make_definition(name="secure_mcp", secret_ref="SECRET_VAULT_KEY_123")
    # Act
    cid = reg.register(def_obj)
    raw_json = storage.read_json(f"connections/{cid}.json")
    # Assert
    assert "secret_ref" in raw_json
    assert raw_json["secret_ref"] == "SECRET_VAULT_KEY_123"
    for key in ("secret", "password", "api_key", "token", "credential", "value"):
        assert key not in raw_json
    assert ConnectionDefinition.from_dict(raw_json).secret_ref == "SECRET_VAULT_KEY_123"


def test_register_replace_true_overwrites_existing_record(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    reg = ConnectionRegistry(storage_manager=storage)
    def1 = _make_definition(name="dup_name", endpoint="http://old")
    reg.register(def1)
    def2 = _make_definition(name="dup_name", endpoint="http://new")
    # Act
    id2 = reg.register(def2, replace=True)
    # Assert
    assert reg.get(id2).endpoint == "http://new"
    assert len(reg.list()) == 1


def test_default_id_source_returns_con_prefixed_uuid4_hex() -> None:
    # Arrange & Act
    id1 = _default_id_source()
    id2 = _default_id_source()
    # Assert
    assert id1.startswith("con_") is True
    assert len(id1) == 36
    assert re.fullmatch(r"^con_[0-9a-f]{32}$", id1) is not None
    assert id1 != id2


def test_list_returns_all_stored_definitions_or_empty(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    reg = ConnectionRegistry(storage_manager=storage)
    # Act & Assert
    assert reg.list() == []
    reg.register(_make_definition(name="srv1", connection_id="con_srv1"))
    reg.register(_make_definition(name="srv2", connection_id="con_srv2"))
    reg.register(_make_definition(name="srv3", connection_id="con_srv3"))
    res = reg.list()
    assert len(res) == 3
    assert {d.name for d in res} == {"srv1", "srv2", "srv3"}


def test_get_unknown_connection_id_raises_connection_not_found(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    reg = ConnectionRegistry(storage_manager=storage)
    # Act & Assert
    with pytest.raises(ConnectionNotFoundError) as exc_info:
        reg.get("con_unknown_000000000000000000000000")
    assert exc_info.value.code == "TT-100"
    assert exc_info.value.connection_id == "con_unknown_000000000000000000000000"
    assert "[TT-100]" in str(exc_info.value)


def test_facade_exposes_connections_property(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn

    facade = TakeTurn(storage_root=tmp_path)
    # Act
    connections_reg = facade.connections
    # Assert
    assert isinstance(connections_reg, ConnectionRegistry) is True
    cid = connections_reg.register(_make_definition(name="facade_srv"))
    assert (tmp_path / "connections").exists() is True
    assert connections_reg.get(cid).name == "facade_srv"


def test_mcp_pin_allowlist_contains_connections_py() -> None:
    # Arrange
    pin_path = Path(__file__).parents[1] / "test_mcp_pin.py"
    source_text = pin_path.read_text(encoding="utf-8")
    # Act
    found = re.findall(r"connections\.py", source_text)
    # Assert
    assert found != []


# --- Gauntlet 5b56a736 red-phase connection tests (append-only) ---


def test_connection_registry_get_by_name(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    reg = ConnectionRegistry(storage_manager=storage)
    reg.register(_make_definition(name="prod_mcp"))
    # Act
    found = reg.get_by_name("prod_mcp")
    # Assert
    assert found.name == "prod_mcp"


def test_connection_registry_get_by_name_unknown_raises(tmp_path: Path) -> None:
    # Arrange
    from taketurn.errors import ConnectionNotFoundError

    storage = StorageManager(tmp_path)
    reg = ConnectionRegistry(storage_manager=storage)
    # Act & Assert
    with pytest.raises(ConnectionNotFoundError) as exc_info:
        reg.get_by_name("missing_conn")
    assert exc_info.value.code == "TT-100"


def test_connection_registry_masks_secrets(tmp_path: Path) -> None:
    # Arrange
    from datetime import datetime, timezone

    storage = StorageManager(tmp_path)
    reg = ConnectionRegistry(storage_manager=storage)
    reg.register(
        ConnectionDefinition(
            connection_id=ConnectionId("c1"),
            name="prod_mcp",
            provider_kind="mcp",
            transport="streamable_http",
            endpoint="https://api.example.com",
            created_at=datetime.now(timezone.utc),
            allow_remote=False,
            secret_ref="vault://key1",
            protocol_version="2026-07-28",
            extra={"api_key": "live_secret_12345", "timeout": 30},
        )
    )
    # Act
    masked_list = reg.list_masked()
    # Assert
    assert masked_list[0].secret_ref == "[REDACTED]"
    assert masked_list[0].extra["api_key"] == "[REDACTED]"
    assert masked_list[0].extra["timeout"] == 30
    assert "live_secret_12345" not in str(masked_list[0])
    assert "vault://key1" not in str(masked_list[0])


def test_connection_registry_masking_noop(tmp_path: Path) -> None:
    # Arrange
    storage = StorageManager(tmp_path)
    reg = ConnectionRegistry(storage_manager=storage)
    reg.register(_make_definition(name="plain", secret_ref=None))
    # Act
    masked_list = reg.list_masked()
    # Assert
    assert masked_list[0].secret_ref is None
    assert masked_list[0].extra == {"custom_field": "val"}

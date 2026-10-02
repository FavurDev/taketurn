"""Persistent registry for MCP ConnectionDefinition records.

Owns durability beneath ``storage_root`` under ``connections/<connection_id>.json``
exclusively through StorageManager. Duplicate-name checks scan storage so fresh
facade instances in new processes observe prior registrations.
"""

# CHANGELOG:
# - Phase 2 Sprint 4 Task 1: Created ConnectionRegistry with storage-backed
#   duplicate-name enforcement and constructor-injected IdSource.

from __future__ import annotations

import uuid
from collections.abc import Callable

from taketurn.artifacts import StorageManager
from taketurn.errors import (
    ConnectionExistsError,
    ConnectionNotFoundError,
    StorageEntryNotFoundError,
)
from taketurn.models import CONNECTION_ID_PREFIX, ConnectionDefinition, ConnectionId

IdSource = Callable[[], str]

_MASKED_SENSITIVE_KEYS: frozenset[str] = frozenset(
    {"secret", "token", "password", "api_key", "credential", "auth"}
)


def _default_id_source() -> str:
    """Generate a default connection ID per ADR-202.

    Returns:
        Prefixed uuid4-hex connection ID string.
    """
    return f"{CONNECTION_ID_PREFIX}{uuid.uuid4().hex}"


class ConnectionRegistry:
    """Persistent registry managing ConnectionDefinition records."""

    def __init__(
        self,
        storage_manager: StorageManager,
        id_source: IdSource | None = None,
    ) -> None:
        """Initialise with a storage boundary and optional ID source.

        Args:
            storage_manager: Storage boundary for record persistence.
            id_source: Generator for connection IDs. Defaults to ADR-202.
        """
        self._storage_manager: StorageManager = storage_manager
        if id_source is None:
            self._id_source: IdSource = _default_id_source
        else:
            self._id_source = id_source

    def register(
        self,
        definition: ConnectionDefinition,
        replace: bool = False,
    ) -> ConnectionId:
        """Validate, enforce duplicate-name rules, and persist the definition.

        Args:
            definition: Connection definition to persist.
            replace: When True, overwrite an existing same-name record.

        Returns:
            Target connection ID.

        Raises:
            ValueError: If name is empty or transport is unknown.
            ConnectionExistsError: If a same-name record exists and replace is False.
        """
        if not isinstance(definition.name, str) or not definition.name.strip():
            raise ValueError("name must be a non-empty string")
        if definition.transport not in ("streamable_http", "stdio"):
            raise ValueError("transport must be 'streamable_http' or 'stdio'")
        existing_paths = self._storage_manager.list_json("connections")
        for file_path in existing_paths:
            record = self._storage_manager.read_json(file_path)
            existing_def = ConnectionDefinition.from_dict(record)
            if existing_def.name == definition.name:
                if not replace:
                    raise ConnectionExistsError(
                        name=definition.name,
                        existing_id=str(existing_def.connection_id),
                    )
                self._storage_manager.delete(file_path)
        raw_id = definition.connection_id
        if isinstance(raw_id, str) and raw_id.strip():
            target_id = ConnectionId(raw_id)
        else:
            target_id = ConnectionId(self._id_source())
        if definition.connection_id == target_id:
            persisted_def = definition
        else:
            persisted_def = ConnectionDefinition(
                connection_id=target_id,
                name=definition.name,
                provider_kind=definition.provider_kind,
                transport=definition.transport,
                endpoint=definition.endpoint,
                created_at=definition.created_at,
                schema_version=definition.schema_version,
                allow_remote=definition.allow_remote,
                secret_ref=definition.secret_ref,
                protocol_version=definition.protocol_version,
                extra=dict(definition.extra),
            )
        payload = persisted_def.to_dict()
        self._storage_manager.write_json(f"connections/{target_id}.json", payload)
        return target_id

    def get(self, connection_id: ConnectionId | str) -> ConnectionDefinition:
        """Retrieve a connection definition by ID.

        Args:
            connection_id: Connection identifier to look up.

        Returns:
            The stored ConnectionDefinition.

        Raises:
            ConnectionNotFoundError: If the ID is empty or unknown.
        """
        if not isinstance(connection_id, str) or not connection_id.strip():
            raise ConnectionNotFoundError(connection_id=str(connection_id))
        relative_path = f"connections/{connection_id}.json"
        try:
            payload = self._storage_manager.read_json(relative_path)
        except StorageEntryNotFoundError:
            raise ConnectionNotFoundError(connection_id=str(connection_id)) from None
        return ConnectionDefinition.from_dict(payload)

    def get_by_name(self, name: str) -> ConnectionDefinition:
        """Retrieve a connection definition by unique name.

        Args:
            name: Unique connection name to look up.

        Returns:
            The stored ConnectionDefinition with the given name.

        Raises:
            ValueError: If name is empty or not a string.
            ConnectionNotFoundError: If no definition carries the name.
        """
        if not isinstance(name, str) or not name.strip():
            raise ValueError("name must be a non-empty string")
        for definition in self.list():
            if definition.name == name:
                return definition
        raise ConnectionNotFoundError(connection_id=name)

    def list_masked(self) -> list[ConnectionDefinition]:
        """Return all connection definitions with secret credentials masked.

        Returns:
            List of stored ConnectionDefinition records where secret_ref is
            replaced with "[REDACTED]" (when set) and sensitive extra keys
            are replaced with "[REDACTED]"; all other fields are preserved.
        """
        masked: list[ConnectionDefinition] = []
        for definition in self.list():
            masked_extra = {
                key: ("[REDACTED]" if key in _MASKED_SENSITIVE_KEYS else value)
                for key, value in definition.extra.items()
            }
            masked.append(
                ConnectionDefinition(
                    connection_id=definition.connection_id,
                    name=definition.name,
                    provider_kind=definition.provider_kind,
                    transport=definition.transport,
                    endpoint=definition.endpoint,
                    created_at=definition.created_at,
                    schema_version=definition.schema_version,
                    allow_remote=definition.allow_remote,
                    secret_ref=("[REDACTED]" if definition.secret_ref is not None else None),
                    protocol_version=definition.protocol_version,
                    extra=masked_extra,
                )
            )
        return masked

    def list(self) -> list[ConnectionDefinition]:
        """Return all stored connection definitions.

        Returns:
            List of stored ConnectionDefinition records; [] when empty.
        """
        file_paths = self._storage_manager.list_json("connections")
        definitions: list[ConnectionDefinition] = []
        for file_path in file_paths:
            try:
                payload = self._storage_manager.read_json(file_path)
                definitions.append(ConnectionDefinition.from_dict(payload))
            except StorageEntryNotFoundError:
                continue
        return definitions

    def remove(self, connection_id: ConnectionId | str) -> bool:
        """Delete a connection definition by ID.

        Args:
            connection_id: Connection identifier to delete.

        Returns:
            True if deleted, False when absent.
        """
        if not isinstance(connection_id, str) or not connection_id.strip():
            return False
        return self._storage_manager.delete(f"connections/{connection_id}.json")

"""Containment-checked JSON storage boundary owning the on-disk layout contract.

Owns persistence beneath ``storage_root``: subdirectories ``connections/``,
``sessions/``, ``runs/`` plus ``layout.json`` carrying ``{"layout_version": 1}``.
All paths are containment-checked after symlink resolution; writes are atomic
via a same-directory temp file plus ``os.replace``.
"""

# CHANGELOG:
# - Phase 2 Sprint 1: Created StorageManager with post-symlink containment, atomic writes,
#   and the frozen connections/sessions/runs/layout.json directory contract.

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import ClassVar, cast

from taketurn.config import RuntimeConfig
from taketurn.errors import (
    SchemaVersionError,
    StorageContainmentError,
    StorageEntryNotFoundError,
)


class StorageManager:
    """Single containment-checked write boundary owning persistence beneath storage_root."""

    LAYOUT_VERSION: ClassVar[int] = 1

    def __init__(
        self,
        config: RuntimeConfig | Path | str | None = None,
        *,
        storage_root: Path | str | None = None,
    ) -> None:
        """Initialize StorageManager, creating directory contract idempotently.

        Args:
            config: Validated RuntimeConfig, or a Path/str storage root used to
                build one.
            storage_root: Optional storage root keyword; mutually exclusive
                with config.

        Raises:
            SchemaVersionError: If an existing layout.json carries a
                non-integer or newer layout_version.
            ValueError: If neither config nor storage_root is provided, or both are.
        """
        if config is not None and storage_root is not None:
            raise ValueError("Pass either config or storage_root, not both.")
        if storage_root is not None:
            config = Path(storage_root)
        if config is None:
            raise ValueError("StorageManager requires config or storage_root.")
        if isinstance(config, RuntimeConfig):
            self._config = config
        else:
            self._config = RuntimeConfig(storage_root=Path(config))
        self._storage_root = self._config.storage_root
        for name in ("connections", "sessions", "runs"):
            self._ensure_dir(self._storage_root / name)
        layout_file = self._storage_root / "layout.json"
        if not layout_file.exists():
            self.write_json("layout.json", {"layout_version": self.LAYOUT_VERSION})
        else:
            existing = self.read_json("layout.json")
            existing_version = existing.get("layout_version")
            if not isinstance(existing_version, int) or isinstance(existing_version, bool):
                raise SchemaVersionError(existing_version, self.LAYOUT_VERSION)  # type: ignore[arg-type]
            if existing_version > self.LAYOUT_VERSION:
                raise SchemaVersionError(existing_version, self.LAYOUT_VERSION)

    def _ensure_dir(self, path: Path) -> None:
        """Create a directory with owner-only permissions on POSIX hosts.

        Args:
            path: Directory to create idempotently with parents.
        """
        # IMPLEMENTATION DECISION: explicit os.chmod after mkdir, guarded by
        # os.name == "posix". Rationale: mkdir mode is masked by the process
        # umask, so chmod is required to guarantee 0o700; the posix guard
        # keeps Windows NTFS hosts exception-free. Alternatives: mkdir alone
        # (umask-dependent, fails the 0700 guarantee), os.makedirs (same).
        if os.name == "posix":
            path.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.chmod(path, 0o700)
        else:
            path.mkdir(parents=True, exist_ok=True)

    @property
    def config(self) -> RuntimeConfig:
        """Return the underlying immutable RuntimeConfig."""
        return self._config

    @property
    def storage_root(self) -> Path:
        """Return the canonical absolute storage root directory."""
        return self._storage_root

    def resolve(self, relative_path: Path | str) -> Path:
        """Resolve a candidate relative path and verify containment within storage_root.

        Args:
            relative_path: Candidate path, relative or absolute.

        Returns:
            Fully resolved absolute path contained within storage_root.

        Raises:
            StorageContainmentError: If the resolved path escapes storage_root.
        """
        if not isinstance(relative_path, (str, Path)):
            raise StorageContainmentError(cast("str", relative_path), self._storage_root)
        # Treat backslashes as path separators on all platforms so Windows-style
        # traversal sequences (e.g. "..\\escape.json") cannot bypass containment on POSIX.
        cand_path = Path(str(relative_path).replace("\\", "/"))
        if cand_path.is_absolute():
            target_path = cand_path
        else:
            target_path = self._storage_root / cand_path
        resolved_path = target_path.resolve(strict=False)
        canonical_root = self._storage_root.resolve(strict=False)
        if not resolved_path.is_relative_to(canonical_root):
            raise StorageContainmentError(relative_path, self._storage_root)
        return resolved_path

    def write_json(self, relative_path: Path | str, payload: Mapping[str, object]) -> Path:
        """Atomically write a JSON payload to a containment-checked path.

        Args:
            relative_path: Destination path under storage_root.
            payload: JSON-object payload to persist.

        Returns:
            Resolved absolute path of the written file.

        Raises:
            ValueError: If payload is not a Mapping.
            StorageContainmentError: If the resolved path escapes storage_root.
            OSError: If the atomic temp write or replace fails.
        """
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a Mapping")
        target_file = self.resolve(relative_path)
        parent_dir = target_file.parent
        self._ensure_dir(parent_dir)
        temp_file = parent_dir / (".tmp." + uuid.uuid4().hex + ".json")
        json_text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False)
        try:
            with open(temp_file, "w", encoding="utf-8") as handle:
                handle.write(json_text)
                handle.flush()
                try:
                    os.fsync(handle.fileno())
                except OSError:
                    pass
            os.replace(temp_file, target_file)
            if os.name == "posix":
                os.chmod(target_file, 0o600)
        except Exception:
            try:
                if temp_file.exists():
                    temp_file.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        return target_file

    def read_json(self, relative_path: Path | str) -> dict[str, object]:
        """Read and parse a JSON file at a containment-checked path.

        Args:
            relative_path: Source path under storage_root.

        Returns:
            Parsed JSON object payload.

        Raises:
            StorageEntryNotFoundError: If the entry is missing or is a directory.
            SchemaVersionError: If schema_version exceeds the supported version.
            ValueError: If the payload is malformed or not a JSON object.
        """
        target_file = self.resolve(relative_path)
        if not target_file.exists() or target_file.is_dir():
            raise StorageEntryNotFoundError(relative_path)
        try:
            with open(target_file, encoding="utf-8") as handle:
                parsed_data: object = json.load(handle)
        except json.JSONDecodeError as exc:
            raise ValueError("Invalid JSON in storage entry: " + str(exc)) from exc
        if not isinstance(parsed_data, dict):
            raise ValueError("Storage entry payload must be a JSON object")
        if "schema_version" in parsed_data:
            ver = parsed_data["schema_version"]
            if not isinstance(ver, int) or isinstance(ver, bool):
                raise ValueError("schema_version must be an integer")
            if ver > 1:
                raise SchemaVersionError(payload_version=ver, supported_version=1)
        return parsed_data

    def list_json(self, prefix: Path | str = "") -> list[str]:
        """List relative paths of all JSON files under a directory prefix.

        Args:
            prefix: Directory prefix under storage_root.

        Returns:
            Sorted relative posix paths; [] for missing/non-directory targets.
        """
        target_dir = self.resolve(prefix)
        if not target_dir.exists():
            return []
        if not target_dir.is_dir():
            return []
        results: list[str] = []
        for entry in target_dir.iterdir():
            if (
                entry.is_file()
                and entry.name.endswith(".json")
                and not entry.name.startswith(".tmp.")
            ):
                results.append(entry.relative_to(self._storage_root).as_posix())
        results.sort()
        return results

    def delete(self, relative_path: Path | str) -> bool:
        """Delete a file at a containment-checked path if it exists.

        Args:
            relative_path: Target path under storage_root.

        Returns:
            True if deleted, False when absent.
        """
        target_file = self.resolve(relative_path)
        if not target_file.exists():
            return False
        if target_file.is_dir():
            return False
        try:
            target_file.unlink()
            return True
        except FileNotFoundError:
            return False

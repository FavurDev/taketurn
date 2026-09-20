"""Unit tests for RuntimeConfig (Sprint 1 Task 4).

Green-phase suite covering construction defaults, storage-root
validation, field contracts, immutability, and the no-ambient-env rule.
"""

from __future__ import annotations

import ast
import dataclasses
from pathlib import Path
from unittest import mock

import pytest


def test_config_construction_defaults(tmp_path: Path) -> None:
    # Arrange
    from taketurn.config import RuntimeConfig
    from taketurn.models import OperationTiming

    target_path = tmp_path / "valid_root"
    # Act
    config = RuntimeConfig(storage_root=target_path)
    # Assert
    assert config.storage_root == target_path.resolve()
    assert config.storage_root.is_absolute() is True
    assert config.storage_root.is_dir() is True
    assert config.evidence_retention == "on_failure"
    assert isinstance(config.default_timing, OperationTiming) is True
    assert config.default_timing.before_ms == 0
    assert config.default_timing.after_ms == 0
    assert config.default_timing.timeout_ms is None
    assert config.close_timeout_ms == 5000
    assert config.create_storage_root is True


def test_config_custom_values(tmp_path: Path) -> None:
    # Arrange
    from taketurn.config import RuntimeConfig
    from taketurn.models import OperationTiming

    target_path = tmp_path / "custom_root"
    timing = OperationTiming(before_ms=50, after_ms=100, timeout_ms=2000)
    # Act
    config = RuntimeConfig(
        storage_root=str(target_path),
        evidence_retention="always",
        default_timing=timing,
        close_timeout_ms=10000,
        create_storage_root=True,
    )
    # Assert
    assert config.storage_root == target_path.resolve()
    assert config.evidence_retention == "always"
    assert config.default_timing == timing
    assert config.close_timeout_ms == 10000
    assert config.create_storage_root is True


def test_storage_root_existing_file_error(tmp_path: Path) -> None:
    # Arrange
    from taketurn.config import RuntimeConfig
    from taketurn.errors import StorageRootError

    file_path = tmp_path / "already_exists.txt"
    file_path.write_text("dummy")
    # Act & Assert
    with pytest.raises(StorageRootError) as exc_info:
        RuntimeConfig(storage_root=file_path)
    assert exc_info.value.code == "TT-070"
    assert exc_info.value.resolved_path == file_path.resolve()
    assert "not a directory" in exc_info.value.reason


def test_storage_root_nonexistent_no_create_error(tmp_path: Path) -> None:
    # Arrange
    from taketurn.config import RuntimeConfig
    from taketurn.errors import StorageRootError

    missing_path = tmp_path / "missing_subdir"
    # Act & Assert
    with pytest.raises(StorageRootError) as exc_info:
        RuntimeConfig(storage_root=missing_path, create_storage_root=False)
    assert exc_info.value.code == "TT-070"
    assert exc_info.value.resolved_path == missing_path.resolve()
    assert "create_storage_root is False" in exc_info.value.reason
    assert missing_path.exists() is False


def test_storage_root_uncreatable_error(tmp_path: Path) -> None:
    # Arrange
    from taketurn.config import RuntimeConfig
    from taketurn.errors import StorageRootError

    uncreatable_path = tmp_path / "uncreatable" / "sub"
    # Act & Assert
    with mock.patch.object(Path, "mkdir", side_effect=PermissionError("Access denied")):
        with pytest.raises(StorageRootError) as exc_info:
            RuntimeConfig(storage_root=uncreatable_path, create_storage_root=True)
    assert exc_info.value.code == "TT-070"
    assert exc_info.value.resolved_path == uncreatable_path.resolve()
    assert "failed to create storage root" in exc_info.value.reason


def test_storage_root_unwritable_error(tmp_path: Path) -> None:
    # Arrange
    from taketurn.config import RuntimeConfig
    from taketurn.errors import StorageRootError

    target_dir = tmp_path / "unwritable_dir"
    target_dir.mkdir()
    # Act & Assert
    with mock.patch(
        "builtins.open", side_effect=PermissionError("Read-only file system")
    ):
        with pytest.raises(StorageRootError) as exc_info:
            RuntimeConfig(storage_root=target_dir)
    assert exc_info.value.code == "TT-070"
    assert exc_info.value.resolved_path == target_dir.resolve()
    assert "not writable" in exc_info.value.reason


def test_evidence_retention_invalid_value(tmp_path: Path) -> None:
    # Arrange
    from taketurn.config import RuntimeConfig

    target_path = tmp_path / "root"
    # Act & Assert
    with pytest.raises(ValueError, match="evidence_retention"):
        RuntimeConfig(storage_root=target_path, evidence_retention="invalid_option")  # type: ignore[arg-type]


def test_runtime_config_immutability(tmp_path: Path) -> None:
    # Arrange
    from taketurn.config import RuntimeConfig

    config = RuntimeConfig(storage_root=tmp_path / "root")
    # Act & Assert
    with pytest.raises(dataclasses.FrozenInstanceError):
        config.close_timeout_ms = 9999  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        config.storage_root = Path("/other")  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        config.evidence_retention = "off"  # type: ignore[misc]


def test_close_timeout_invalid_value(tmp_path: Path) -> None:
    # Arrange
    from taketurn.config import RuntimeConfig

    target_path = tmp_path / "root"
    # Act & Assert
    with pytest.raises(ValueError, match="close_timeout_ms"):
        RuntimeConfig(storage_root=target_path, close_timeout_ms=-1)
    with pytest.raises(ValueError, match="close_timeout_ms"):
        RuntimeConfig(storage_root=target_path, close_timeout_ms=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="close_timeout_ms"):
        RuntimeConfig(storage_root=target_path, close_timeout_ms="5000")  # type: ignore[arg-type]


_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_no_ambient_env_reads() -> None:
    # Arrange
    source = (_REPO_ROOT / "src" / "taketurn" / "config.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act
    hits = [
        node
        for node in ast.walk(tree)
        if (isinstance(node, ast.Attribute) and node.attr in ("environ", "getenv"))
        or (isinstance(node, ast.Name) and node.id in ("environ", "getenv"))
        or (
            isinstance(node, (ast.Import, ast.ImportFrom))
            and any(
                "dotenv"
                in (a.name if isinstance(node, ast.Import) else (node.module or ""))
                for a in node.names
            )
        )
    ]
    text = source.lower()
    # Assert
    assert len(hits) == 0
    assert "os.environ" not in text
    assert "os.getenv" not in text
    assert "dotenv" not in text


def test_storage_root_resolution_repeatable(tmp_path: Path) -> None:
    # Arrange
    from taketurn.config import RuntimeConfig

    raw_path = tmp_path / "test_dir"
    # Act
    config1 = RuntimeConfig(storage_root=raw_path)
    config2 = RuntimeConfig(storage_root=str(raw_path))
    # Assert
    assert config1.storage_root == config2.storage_root
    assert config1.storage_root == raw_path.resolve()

"""Red-phase TDD suite for the TakeTurn facade shell (Sprint 1 Task 7).

The facade does not exist yet (src/taketurn/__init__.py is empty), so all
tests are expected to FAIL until the facade is implemented.
"""

from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
from pathlib import Path

import pytest


def test_facade_constructs_and_creates_directory_contract(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn

    tmp_root = tmp_path
    # Act
    facade = TakeTurn(storage_root=tmp_root)
    # Assert
    assert (tmp_root / "connections").is_dir() is True
    assert (tmp_root / "sessions").is_dir() is True
    assert (tmp_root / "runs").is_dir() is True
    assert (tmp_root / "layout.json").is_file() is True
    layout_data = json.loads((tmp_root / "layout.json").read_text(encoding="utf-8"))
    assert layout_data == {"layout_version": 1}
    assert facade is not None


def test_facade_invalid_storage_root_file_raises_storage_root_error(
    tmp_path: Path,
) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.errors import StorageRootError

    file_path = tmp_path / "collision_file.txt"
    file_path.write_text("not a directory", encoding="utf-8")
    # Act & Assert
    with pytest.raises(StorageRootError) as exc_info:
        TakeTurn(storage_root=file_path)
    assert exc_info.value.code == "TT-070"
    assert exc_info.value.resolved_path == file_path.resolve()
    assert "path exists and is not a directory" in str(exc_info.value)


def test_facade_absent_namespaces_raise_attribute_error(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn

    facade = TakeTurn(storage_root=tmp_path)
    # Note: 'capabilities' is deliberately excluded from absent_namespaces because
    # docs/phase-2-architecture.md (TakeTurnFacade) sanctions .sessions, .connections,
    # .capabilities, and .config, and Task 5 wired the capabilities property.
    # Note: 'window' and 'observe' are excluded because Phase 3 Sprint 4 Task 3
    # landed them as sanctioned namespaces (WindowFacade/ObserveFacade).
    absent_namespaces = [
        "sessions",
        "instrument",
        "runs",
        "regression",
    ]
    # Act & Assert
    for attr_name in absent_namespaces:
        with pytest.raises(AttributeError):
            getattr(facade, attr_name)
    from taketurn.capabilities import CapabilityGate

    assert isinstance(getattr(facade, "capabilities"), CapabilityGate) is True


def test_facade_all_export_consistency() -> None:
    # Arrange
    import taketurn

    expected_exports = {
        "TakeTurn",
        "WindowFacade",
        "ObserveFacade",
        "__version__",
        "RuntimeConfig",
        "StorageManager",
        "TakeTurnError",
        "StorageRootError",
        "StorageContainmentError",
        "StorageEntryNotFoundError",
        "SchemaVersionError",
        "SessionId",
        "ConnectionId",
        "SecretToken",
        "SessionStatus",
        "OperationTiming",
        "ConnectionDefinition",
        "SessionRecord",
        "SessionSummary",
        "CloseReport",
        "CleanupWarning",
        "ResourceKind",
        "SessionTarget",
        "ConnectionRegistry",
        "ConnectionNotFoundError",
        "ConnectionExistsError",
    }
    # Act
    actual_exports = set(taketurn.__all__)
    # Assert
    assert actual_exports == expected_exports
    for name in taketurn.__all__:
        assert hasattr(taketurn, name) is True
        assert getattr(taketurn, name) is not None


def test_facade_config_property_is_frozen_and_resolved(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.config import RuntimeConfig

    facade = TakeTurn(storage_root=tmp_path)
    # Act
    cfg = facade.config
    # Assert
    assert isinstance(cfg, RuntimeConfig) is True
    assert cfg.storage_root == tmp_path.resolve()
    assert cfg.evidence_retention == "on_failure"
    assert cfg.close_timeout_ms == 5000
    with pytest.raises(dataclasses.FrozenInstanceError):
        cfg.close_timeout_ms = 1000  # type: ignore[misc]


def test_facade_version_exposed() -> None:
    # Arrange
    import importlib.metadata

    import taketurn

    from unittest import mock

    # Act
    ver = taketurn.__version__
    # Assert
    assert isinstance(ver, str) is True
    assert len(ver) > 0
    with mock.patch.object(
        importlib.metadata,
        "version",
        side_effect=importlib.metadata.PackageNotFoundError("taketurn"),
    ):
        import importlib

        importlib.reload(taketurn)
        assert taketurn.__version__ == "0.1.0"


def test_facade_explicit_config_injection(tmp_path: Path) -> None:
    # Arrange
    from taketurn import TakeTurn
    from taketurn.config import RuntimeConfig

    custom_cfg = RuntimeConfig(
        storage_root=tmp_path,
        close_timeout_ms=12345,
        evidence_retention="always",
    )
    # Act
    facade = TakeTurn(storage_root=tmp_path, config=custom_cfg)
    # Assert
    assert facade.config is custom_cfg
    assert facade.config.close_timeout_ms == 12345
    assert facade.config.evidence_retention == "always"
    assert (tmp_path / "layout.json").is_file() is True


def test_facade_import_surface_cleanliness() -> None:
    # Arrange
    cmd = [
        sys.executable,
        "-c",
        "import sys, taketurn; print([m for m in ('websockets', 'jsonschema') if m in sys.modules])",
    ]
    # Act
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    # Assert
    assert proc.stdout.strip() == "[]"
    assert proc.returncode == 0

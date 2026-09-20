"""Red-phase unit tests for the TakeTurn error taxonomy (TEST-ERR-01..09)."""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

import taketurn.errors as errors_module
from taketurn.errors import (
    SchemaVersionError,
    StorageContainmentError,
    StorageEntryNotFoundError,
    StorageRootError,
    TakeTurnError,
)


def test_take_turn_error_base_attributes() -> None:
    # Arrange
    message = "base failure occurred"
    # Act
    err = TakeTurnError(message)
    # Assert
    assert err.code == "TT-001"
    assert err.message == "base failure occurred"
    assert "TT-001" in str(err)
    assert "base failure occurred" in str(err)
    assert isinstance(err, Exception) is True


def test_storage_root_error_diagnostic_fields() -> None:
    # Arrange
    sample_path = Path("/tmp/invalid/root")
    reason = "Path is a file"
    # Act
    err = StorageRootError(sample_path, reason=reason)
    # Assert
    assert isinstance(err, TakeTurnError) is True
    assert err.code == "TT-070"
    assert err.resolved_path is sample_path
    assert isinstance(err.resolved_path, Path) is True
    assert err.reason == "Path is a file"
    assert "[TT-070]" in str(err)
    assert str(sample_path) in str(err)


def test_storage_root_error_default_reason() -> None:
    # Arrange
    sample_path = Path("/tmp/unwritable/root")
    # Act
    err = StorageRootError(sample_path)
    # Assert
    assert err.resolved_path == sample_path
    assert err.reason == ""
    assert "[TT-070]" in str(err)
    assert "Invalid storage root" in str(err)


def test_storage_containment_error_diagnostic_fields() -> None:
    # Arrange
    rel_path = Path("../escaped/file.json")
    root = Path("/app/storage")
    # Act
    err = StorageContainmentError(relative_path=rel_path, storage_root=root)
    # Assert
    assert isinstance(err, TakeTurnError) is True
    assert err.code == "TT-071"
    assert err.relative_path == rel_path
    assert err.storage_root == root
    assert "[TT-071]" in str(err)
    assert str(rel_path) in str(err)
    assert str(root) in str(err)


def test_storage_containment_error_str_relative_path() -> None:
    # Arrange
    rel_str = "../escaped/file.json"
    root = Path("/app/storage")
    # Act
    err = StorageContainmentError(relative_path=rel_str, storage_root=root)
    # Assert
    assert err.relative_path == rel_str
    assert err.storage_root == root


def test_storage_entry_not_found_error_diagnostic_fields() -> None:
    # Arrange
    target_entry = "sessions/ses_12345.json"
    # Act
    err = StorageEntryNotFoundError(relative_path=target_entry)
    # Assert
    assert isinstance(err, TakeTurnError) is True
    assert err.code == "TT-072"
    assert err.relative_path == target_entry
    assert "[TT-072]" in str(err)
    assert "sessions/ses_12345.json" in str(err)


def test_schema_version_error_diagnostic_fields() -> None:
    # Arrange
    payload_ver = 2
    supported_ver = 1
    # Act
    err = SchemaVersionError(
        payload_version=payload_ver, supported_version=supported_ver
    )
    # Assert
    assert isinstance(err, TakeTurnError) is True
    assert err.code == "TT-073"
    assert err.payload_version == 2
    assert type(err.payload_version) is int
    assert err.supported_version == 1
    assert type(err.supported_version) is int
    assert "[TT-073]" in str(err)
    assert "2" in str(err)
    assert "1" in str(err)


def test_m1_error_reachability_exhaustiveness() -> None:
    # Arrange
    members = inspect.getmembers(errors_module, inspect.isclass)
    # Act
    names = {
        name
        for name, cls in members
        if issubclass(cls, TakeTurnError)
        and cls is not TakeTurnError
        and cls.__module__ == errors_module.__name__
    }
    # Assert
    assert names == {
        "StorageRootError",
        "StorageContainmentError",
        "StorageEntryNotFoundError",
        "SchemaVersionError",
        "SessionTargetError",
        "SessionNotFoundError",
        "SessionClosedError",
        "TargetOperationError",
        "CapabilityUnavailableError",
        "RuntimeConflictError",
        "RuntimeShutdownError",
    }
    for unreachable in (
        "ConnectionNotFoundError",
        "ConnectionExistsError",
        "TakeTurnTimeoutError",
    ):
        assert unreachable not in names


_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_errors_module_is_leaf_no_taketurn_imports() -> None:
    # Arrange
    source = (_REPO_ROOT / "src" / "taketurn" / "errors.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act
    imports = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
    ]
    # Assert
    assert len(imports) > 0
    for node in imports:
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name != "taketurn"
                assert not alias.name.startswith("taketurn.")
        else:
            assert node.level == 0, "relative imports are forbidden in leaf module"
            assert node.module is not None
            assert node.module != "taketurn"
            assert not node.module.startswith("taketurn.")


if __name__ == "__main__":
    pytest.main([__file__])

"""Red-phase ErrorPathSuite: public-facade error drivers (Phase 10 Sprint 1 Task 5)."""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

import taketurn.errors as errors_module
from taketurn.errors import (
    ConnectionExistsError,
    ConnectionNotFoundError,
    ObservationError,
    RunNotFoundError,
    RunPackageCorruptError,
    RuntimeShutdownError,
    SecretTokenEmptyError,
    SessionClosedError,
    SessionNotFoundError,
    StorageContainmentError,
    StorageEntryNotFoundError,
    StorageRootError,
    TakeTurnError,
    WindowNotFoundError,
)

COVERAGE_GAPS: dict[str, dict[str, str]] = {
    "TT-013": {
        "class_name": "InputRejectedError",
        "band": "Window",
        "reason": "Requires OS-level platform input fault that cannot be simulated headlessly without patching private ctypes bindings.",
        "required_harness": "Fault-injecting OS-level input mock harness or corrupted platform desktop fixture.",
    },
    "TT-111": {
        "class_name": "RuntimeShutdownError",
        "band": "Runtime",
        "reason": "Internal concurrency invariant raised when a sync callback fires from an unmanaged OS thread; public facades always route through the managed AsyncRuntime loop thread.",
        "required_harness": "Low-level multi-threaded race condition stress test harness.",
    },
}

_TARGET_FILES = (
    Path(__file__).resolve().parent / "test_errors.py",
    Path(__file__).resolve(),
)


def _error_class_names() -> set[str]:
    names: set[str] = set()
    for name, cls in inspect.getmembers(errors_module, inspect.isclass):
        if issubclass(cls, TakeTurnError) and cls.__module__ == errors_module.__name__:
            names.add(name)
    return names


def _iter_test_functions(tree: ast.Module):  # type: ignore[type-arg]
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            yield node


# --- Storage band (TT-070..TT-072) ---


def test_storage_root_via_runtime_config_raises_tt070(tmp_path: Path) -> None:
    # Arrange
    from taketurn.config import RuntimeConfig

    marker = tmp_path / "existing_file.txt"
    marker.write_text("x", encoding="utf-8")
    # Act
    with pytest.raises(StorageRootError) as exc_info:
        RuntimeConfig(storage_root=marker)
    # Assert
    assert exc_info.value.code == "TT-070"
    assert "Invalid storage root" in str(exc_info.value)


def test_storage_containment_via_manager_raises_tt071(tmp_path: Path) -> None:
    # Arrange
    from taketurn.artifacts import StorageManager

    storage = StorageManager(tmp_path)
    # Act
    with pytest.raises(StorageContainmentError) as exc_info:
        storage.read_json("../escaped/file.json")
    # Assert
    assert exc_info.value.code == "TT-071"
    assert "escapes storage root" in str(exc_info.value)


def test_storage_missing_entry_via_manager_raises_tt072(tmp_path: Path) -> None:
    # Arrange
    from taketurn.artifacts import StorageManager

    storage = StorageManager(tmp_path)
    # Act
    with pytest.raises(StorageEntryNotFoundError) as exc_info:
        storage.read_json("missing_relative_file.json")
    # Assert
    assert exc_info.value.code == "TT-072"
    assert "not found" in str(exc_info.value).lower()


# --- Session band (TT-080..TT-081) ---


def test_session_not_found_via_registry_raises_tt080(tmp_path: Path) -> None:
    # Arrange
    from taketurn.session_registry import SessionRegistry

    registry = SessionRegistry()
    # Act
    with pytest.raises(SessionNotFoundError) as exc_info:
        registry.get("00000000-0000-0000-0000-000000000000")
    # Assert
    assert exc_info.value.code == "TT-080"
    assert "not found" in str(exc_info.value).lower()


def test_session_closed_via_registry_raises_tt081(tmp_path: Path) -> None:
    # Arrange
    from taketurn.session_registry import SessionRegistry
    from tests.fixtures.fake_target import FakeTarget

    registry = SessionRegistry()
    session_id = registry.create(target=FakeTarget())
    registry.close(session_id)
    # Act
    with pytest.raises(SessionClosedError) as exc_info:
        registry.execute(session_id, "noop", {})
    # Assert
    assert exc_info.value.code == "TT-081"
    assert session_id in str(exc_info.value)


# --- Window band (TT-010, TT-014) ---


def test_window_not_found_via_registry_raises_tt010(tmp_path: Path) -> None:
    # Arrange
    from taketurn.window.adapters.fake import FakeWindowAdapter
    from taketurn.window.models import WindowSelector
    from taketurn.window.registry import WindowRegistry

    registry = WindowRegistry(adapter=FakeWindowAdapter())
    # Act
    with pytest.raises(WindowNotFoundError) as exc_info:
        registry.bind(
            "ses_00000000000000000000000000000001",
            WindowSelector(title_contains="No Such Window Ever"),
        )
    # Assert
    assert exc_info.value.code == "TT-010"
    assert "TT-010" in str(exc_info.value)


def test_observation_error_via_public_capture_api() -> None:
    # Arrange
    import asyncio
    from unittest.mock import AsyncMock, MagicMock

    from taketurn.window.observer import WindowObserver

    adapter = MagicMock()
    adapter.capture_client_area.side_effect = RuntimeError("no such window: invalid_handle_000")
    adapter.spawn_error_type.return_value = RuntimeError
    management = MagicMock()
    management.assert_renderable = AsyncMock(return_value=None)
    registry = MagicMock()
    registry.resolve.return_value = MagicMock(handle="invalid_handle_000")
    observer = WindowObserver(
        registry=registry, management=management, adapter=adapter, storage_manager=MagicMock()
    )
    # Act
    with pytest.raises(ObservationError) as exc_info:
        asyncio.run(observer.capture(session_id="ses_00000000000000000000000000000001"))
    # Assert
    assert exc_info.value.code == "TT-014"
    assert (
        "invalid_handle_000" in str(exc_info.value)
        or "no such window" in str(exc_info.value).lower()
    )


# --- Connection band (TT-100..TT-101) ---


def test_connection_not_found_via_registry_raises_tt100(tmp_path: Path) -> None:
    # Arrange
    from taketurn.artifacts import StorageManager
    from taketurn.connections import ConnectionRegistry

    registry = ConnectionRegistry(storage_manager=StorageManager(tmp_path))
    # Act
    with pytest.raises(ConnectionNotFoundError) as exc_info:
        registry.get("unregistered_conn_xyz")
    # Assert
    assert exc_info.value.code == "TT-100"
    assert "not found" in str(exc_info.value).lower()


def test_connection_duplicate_via_registry_raises_tt101(tmp_path: Path) -> None:
    # Arrange
    from datetime import datetime, timezone

    from taketurn.artifacts import StorageManager
    from taketurn.connections import ConnectionRegistry
    from taketurn.models import ConnectionDefinition, ConnectionId

    registry = ConnectionRegistry(storage_manager=StorageManager(tmp_path))
    definition = ConnectionDefinition(
        connection_id=ConnectionId("con_dup_1"),
        name="duplicate_conn",
        provider_kind="mcp",
        transport="streamable_http",
        endpoint="http://127.0.0.1:9",
        created_at=datetime.now(timezone.utc),
        allow_remote=False,
        secret_ref=None,
        protocol_version="2026-07-28",
        extra={},
    )
    registry.register(definition)
    duplicate = ConnectionDefinition(
        connection_id=ConnectionId("con_dup_2"),
        name="duplicate_conn",
        provider_kind="mcp",
        transport="streamable_http",
        endpoint="http://127.0.0.1:9",
        created_at=datetime.now(timezone.utc),
        allow_remote=False,
        secret_ref=None,
        protocol_version="2026-07-28",
        extra={},
    )
    # Act
    with pytest.raises(ConnectionExistsError) as exc_info:
        registry.register(duplicate)
    # Assert
    assert exc_info.value.code == "TT-101"
    assert "already exists" in str(exc_info.value)


# --- Runtime band (TT-111) ---


def test_runtime_shutdown_via_async_runtime_raises_tt111() -> None:
    # Arrange
    import asyncio

    from taketurn.runtime import AsyncRuntime

    runtime = AsyncRuntime()
    runtime.shutdown()
    # Act
    with pytest.raises(RuntimeShutdownError) as exc_info:
        runtime.run(asyncio.sleep(0))
    # Assert
    assert exc_info.value.code == "TT-111"
    assert "shut down" in str(exc_info.value).lower()


# --- Replay band (TT-144..TT-146) ---


def test_run_catalog_load_corrupt_and_missing_raise_typed_errors(tmp_path: Path) -> None:
    # Arrange
    from taketurn.artifacts import StorageManager
    from taketurn.sequence.catalog import RunCatalog

    storage = StorageManager(tmp_path)
    catalog = RunCatalog(storage=storage)
    run_dir = tmp_path / "runs" / "run_0123456789ab"
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text("{ invalid json", encoding="utf-8")
    # Act + Assert
    with pytest.raises(RunPackageCorruptError) as exc_info:
        catalog.load("run_0123456789ab")
    assert exc_info.value.code == "TT-144"
    with pytest.raises(RunNotFoundError) as exc_info2:
        catalog.load("run_fffffffffffe")
    assert exc_info2.value.code == "TT-145"


def test_secret_token_empty_and_whitespace_raise_tt146() -> None:
    # Arrange
    from taketurn.models import SecretToken

    # Act + Assert
    with pytest.raises(SecretTokenEmptyError) as exc_info:
        SecretToken("")
    assert exc_info.value.code == "TT-146"
    with pytest.raises(SecretTokenEmptyError):
        SecretToken("   ")


# --- AST scan regression tests (TD-GP8-4 / TD-GP9-3) ---


def test_ast_scan_no_direct_error_instantiation() -> None:
    # Arrange
    error_names = _error_class_names()
    violations: list[str] = []
    # Act
    for target in _TARGET_FILES:
        tree = ast.parse(target.read_text(encoding="utf-8"))
        for func in _iter_test_functions(tree):
            for node in ast.walk(func):
                if isinstance(node, ast.Call):
                    called = node.func
                    if isinstance(called, ast.Name) and called.id in error_names:
                        violations.append(f"{target.name}:{func.name}:{node.lineno}:{called.id}")
                    elif isinstance(called, ast.Attribute) and called.attr in error_names:
                        violations.append(f"{target.name}:{func.name}:{node.lineno}:{called.attr}")
    # Assert
    assert violations == [], f"Direct error instantiation found: {violations}"


def test_ast_scan_no_private_error_attribute_access() -> None:
    # Arrange
    violations: list[str] = []
    # Act
    for target in _TARGET_FILES:
        tree = ast.parse(target.read_text(encoding="utf-8"))
        for func in _iter_test_functions(tree):
            for node in ast.walk(func):
                if (
                    isinstance(node, ast.Attribute)
                    and node.attr.startswith("_")
                    and not (node.attr.startswith("__") and node.attr.endswith("__"))
                ):
                    violations.append(f"{target.name}:{func.name}:{node.lineno}:{node.attr}")
    # Assert
    assert violations == [], f"Private attribute access found: {violations}"


def test_coverage_gaps_registry_structure() -> None:
    # Arrange
    gap_entries = COVERAGE_GAPS
    # Act
    codes = list(gap_entries.keys())
    # Assert
    assert set(codes) == {"TT-013", "TT-111"}
    for code, gap_info in gap_entries.items():
        assert code.startswith("TT-")
        assert hasattr(errors_module, gap_info["class_name"])
        assert len(gap_info["reason"]) > 20
        assert len(gap_info["required_harness"]) > 10

"""Red-phase unit tests for the TakeTurn error taxonomy (TEST-ERR-01..09, TT-014)."""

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
    err = SchemaVersionError(payload_version=payload_ver, supported_version=supported_ver)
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
    # Phase 5 Sprint 1 Task 4 additive band extension: TT-130..TT-139 classes added to expected set.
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
        "ConnectionNotFoundError",
        "ConnectionExistsError",
        "WindowNotFoundError",
        "WindowOwnershipError",
        "InputRejectedError",
        "ObservationError",
        "WindowFocusError",
        "InstrumentationError",
        "InstrumentUnavailableError",
        "EndpointPolicyError",
        "ProtocolVersionUnsupportedError",
        "SchemaInvalidError",
        "TticAuthRejectedError",
        "ProtocolViolationError",
        "PayloadTooLargeError",
        "InstrumentTimeoutError",
        "ToolCallFailedError",
        "CapabilityNotAdvertisedError",
    }
    for unreachable in ("TakeTurnTimeoutError",):
        assert unreachable not in names


_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_errors_module_is_leaf_no_taketurn_imports() -> None:
    # Arrange
    source = (_REPO_ROOT / "src" / "taketurn" / "errors.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act
    imports = [node for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))]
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


def test_window_not_found_error_diagnostic_fields() -> None:
    # Arrange
    window_not_found_cls: type[TakeTurnError] = getattr(errors_module, "WindowNotFoundError")

    selector = "title='Demo App'"
    # Act
    err = window_not_found_cls(
        selector=selector,
        candidate_count=0,
        pid=1024,
        last_known_title="Demo App",  # type: ignore[call-arg]
    )
    # Assert
    assert isinstance(err, TakeTurnError) is True
    assert err.code == "TT-010"
    assert getattr(err, "selector") == "title='Demo App'"
    assert getattr(err, "candidate_count") == 0
    assert getattr(err, "pid") == 1024
    assert getattr(err, "last_known_title") == "Demo App"
    assert "[TT-010]" in str(err)
    assert "No window found" in str(err)


def test_window_not_found_error_ambiguity_formatting() -> None:
    # Arrange
    window_not_found_cls: type[TakeTurnError] = getattr(errors_module, "WindowNotFoundError")

    # Act
    err = window_not_found_cls(selector="role='editor'", candidate_count=3)  # type: ignore[call-arg]
    # Assert
    assert getattr(err, "candidate_count") == 3
    assert "Ambiguous window selector matching 3 candidates" in str(err)


def test_window_ownership_error_diagnostic_fields() -> None:
    # Arrange
    window_ownership_cls: type[TakeTurnError] = getattr(errors_module, "WindowOwnershipError")

    # Act
    err = window_ownership_cls(requested_handle="0x1A2B", owned_handle="0x9F8E")  # type: ignore[call-arg]
    # Assert
    assert isinstance(err, TakeTurnError) is True
    assert err.code == "TT-011"
    assert getattr(err, "requested_handle") == "0x1A2B"
    assert getattr(err, "owned_handle") == "0x9F8E"
    assert "[TT-011]" in str(err)
    assert "0x1A2B" in str(err)
    assert "0x9F8E" in str(err)


def test_error_code_uniqueness_includes_tt010_tt011() -> None:
    # Arrange
    members = inspect.getmembers(errors_module, inspect.isclass)
    # Act
    codes = [
        cls.code
        for _, cls in members
        if issubclass(cls, TakeTurnError)
        and cls is not TakeTurnError
        and cls.__module__ == errors_module.__name__
    ]
    # Assert
    assert "TT-010" in codes
    assert "TT-011" in codes
    assert "TT-012" in codes
    assert "TT-013" in codes
    assert len(codes) == len(set(codes))


def test_window_focus_error_diagnostic_fields() -> None:
    # Arrange
    window_focus_cls: type[TakeTurnError] = getattr(errors_module, "WindowFocusError")
    attempts = 5
    interval_ms = 100
    handle = "0x00120ABC"
    # Act
    err = window_focus_cls(attempts=attempts, interval_ms=interval_ms, handle=handle)  # type: ignore[call-arg]
    # Assert
    assert isinstance(err, TakeTurnError) is True
    assert isinstance(err, Exception) is True
    assert err.code == "TT-012"
    assert getattr(err, "attempts") == 5
    assert getattr(err, "interval_ms") == 100
    assert getattr(err, "handle") == "0x00120ABC"
    assert "[TT-012]" in str(err)
    assert "5 attempts at 100 ms" in str(err)
    assert "0x00120ABC" in str(err)


def test_window_focus_error_default_handle() -> None:
    # Arrange
    window_focus_cls: type[TakeTurnError] = getattr(errors_module, "WindowFocusError")
    # Act
    err = window_focus_cls(attempts=3, interval_ms=50)  # type: ignore[call-arg]
    # Assert
    assert getattr(err, "handle") is None
    assert getattr(err, "attempts") == 3
    assert getattr(err, "interval_ms") == 50
    assert "[TT-012]" in str(err)
    assert "3 attempts at 50 ms" in str(err)
    assert "observed foreground handle" not in str(err)


def test_input_rejected_error_safe_client_bounds() -> None:
    # Arrange
    input_rejected_cls: type[TakeTurnError] = getattr(errors_module, "InputRejectedError")
    bounds = {"x": 0, "y": 0, "width": 800, "height": 600}
    key_repr = "Coordinate(x=900, y=100)"
    # Act
    err = input_rejected_cls(key_repr=key_repr, bounds=bounds)  # type: ignore[call-arg]
    # Assert
    assert isinstance(err, TakeTurnError) is True
    assert err.code == "TT-013"
    assert getattr(err, "bounds") is bounds
    assert getattr(err, "key_repr") == key_repr
    assert "[TT-013]" in str(err)
    assert "coordinate outside safe client bounds" in str(err)
    assert str(bounds) in str(err)


def test_input_rejected_error_backward_compatibility() -> None:
    # Arrange
    input_rejected_cls: type[TakeTurnError] = getattr(errors_module, "InputRejectedError")
    key_repr = "ctrl+alt+del"
    reason = "Dangerous hotkey restricted"
    # Act
    err = input_rejected_cls(key_repr=key_repr, reason=reason)  # type: ignore[call-arg]
    # Assert
    assert getattr(err, "bounds") is None
    assert getattr(err, "key_repr") == "ctrl+alt+del"
    assert getattr(err, "reason") == "Dangerous hotkey restricted"
    assert "[TT-013]" in str(err)
    assert "Input rejected for key 'ctrl+alt+del': Dangerous hotkey restricted" in str(err)


def test_input_rejected_error_bounds_with_custom_reason() -> None:
    # Arrange
    input_rejected_cls: type[TakeTurnError] = getattr(errors_module, "InputRejectedError")
    bounds = "Bounds(0, 0, 1024, 768)"
    key_repr = "click(1200, 500)"
    reason = "Target click outside viewport"
    # Act
    err = input_rejected_cls(key_repr=key_repr, reason=reason, bounds=bounds)  # type: ignore[call-arg]
    # Assert
    assert getattr(err, "bounds") == bounds
    assert getattr(err, "reason") == reason
    assert "Target click outside viewport" in str(err)
    assert "safe bounds: Bounds(0, 0, 1024, 768)" in str(err)


def test_new_errors_inherit_from_taketurn_error() -> None:
    # Arrange
    window_focus_cls: type[TakeTurnError] = getattr(errors_module, "WindowFocusError")
    input_rejected_cls: type[TakeTurnError] = getattr(errors_module, "InputRejectedError")
    e1 = window_focus_cls(attempts=1, interval_ms=10)  # type: ignore[call-arg]
    e2 = input_rejected_cls(reason="test")  # type: ignore[call-arg]
    # Act
    focus_sub = issubclass(window_focus_cls, TakeTurnError)
    rejected_sub = issubclass(input_rejected_cls, TakeTurnError)
    # Assert
    assert focus_sub is True
    assert rejected_sub is True
    assert isinstance(e1, TakeTurnError) is True
    assert isinstance(e2, TakeTurnError) is True
    assert isinstance(e1, Exception) is True
    assert isinstance(e2, Exception) is True


def test_error_code_uniqueness_includes_tt012_tt013() -> None:
    # Arrange
    members = inspect.getmembers(errors_module, inspect.isclass)
    # Act
    codes = [
        cls.code
        for _, cls in members
        if issubclass(cls, TakeTurnError)
        and cls is not TakeTurnError
        and cls.__module__ == errors_module.__name__
    ]
    # Assert
    assert "TT-012" in codes
    assert "TT-013" in codes
    assert "TT-010" in codes
    assert "TT-011" in codes
    assert len(codes) == len(set(codes))


if __name__ == "__main__":
    pytest.main([__file__])


def test_observation_error_diagnostic_fields_and_code() -> None:
    # Arrange
    observation_cls: type[TakeTurnError] = getattr(errors_module, "ObservationError")
    handle = "0x00010204"
    backend = "win32_gdi"
    reason = "Uniform black frame detected (all-black threshold 0.99 exceeded)"
    # Act
    err = observation_cls(handle=handle, backend=backend, reason=reason)  # type: ignore[call-arg]
    # Assert
    assert err.code == "TT-014"
    assert getattr(err, "handle") == handle
    assert getattr(err, "backend") == backend
    assert getattr(err, "reason") == reason
    assert "Observation failed on backend 'win32_gdi': Uniform black frame detected" in getattr(
        err, "message"
    )
    assert "[TT-014]" in str(err)
    assert "Observation failed on backend 'win32_gdi': Uniform black frame detected" in str(err)


def test_observation_error_default_kwargs() -> None:
    # Arrange
    observation_cls: type[TakeTurnError] = getattr(errors_module, "ObservationError")
    # Act
    err = observation_cls()  # type: ignore[call-arg]
    # Assert
    assert err.code == "TT-014"
    assert getattr(err, "handle") is None
    assert getattr(err, "backend") == ""
    assert getattr(err, "reason") == ""
    assert "Observation failed on backend '':" in getattr(err, "message")
    assert "[TT-014]" in str(err)


def test_observation_error_inheritance_hierarchy() -> None:
    # Arrange
    observation_cls: type[TakeTurnError] = getattr(errors_module, "ObservationError")
    err = observation_cls(backend="fake", reason="test failure")  # type: ignore[call-arg]
    # Act
    is_subclass_taketurn = issubclass(observation_cls, TakeTurnError)
    is_subclass_exception = issubclass(observation_cls, Exception)
    is_instance_taketurn = isinstance(err, TakeTurnError)
    is_instance_exception = isinstance(err, Exception)
    # Assert
    assert is_subclass_taketurn is True
    assert is_subclass_exception is True
    assert is_instance_taketurn is True
    assert is_instance_exception is True


def test_observation_error_code_uniqueness_explicit() -> None:
    # Arrange
    members = inspect.getmembers(errors_module, inspect.isclass)
    # Act
    codes = [
        cls.code
        for _, cls in members
        if issubclass(cls, TakeTurnError)
        and cls is not TakeTurnError
        and cls.__module__ == errors_module.__name__
    ]
    # Assert
    assert "TT-014" in codes
    assert codes.count("TT-014") == 1
    assert len(codes) == len(set(codes))


def test_observation_error_str_formatting_with_none_handle() -> None:
    # Arrange
    observation_cls: type[TakeTurnError] = getattr(errors_module, "ObservationError")
    backend = "x11"
    reason = "Unrenderable window"
    # Act
    err = observation_cls(backend=backend, reason=reason, handle=None)  # type: ignore[call-arg]
    # Assert
    assert getattr(err, "handle") is None
    assert getattr(err, "backend") == "x11"
    assert getattr(err, "reason") == "Unrenderable window"
    assert str(err) == "[TT-014] Observation failed on backend 'x11': Unrenderable window"


def test_observation_error_empty_string_fields() -> None:
    # Arrange
    observation_cls: type[TakeTurnError] = getattr(errors_module, "ObservationError")
    # Act
    err = observation_cls(backend="", reason="", handle=None)  # type: ignore[call-arg]
    # Assert
    assert getattr(err, "backend") == ""
    assert getattr(err, "reason") == ""
    assert getattr(err, "handle") is None
    assert str(err) == "[TT-014] Observation failed on backend '': "


def test_observation_error_custom_reason_and_backend() -> None:
    # Arrange
    observation_cls: type[TakeTurnError] = getattr(errors_module, "ObservationError")
    backend = "backend_with_special_chars-123/gdi"
    reason = "Stale frame: content_hash 'abc-123' identical to prior frame at timestamp 1789960000"
    handle = "HWND:0x00099"
    # Act
    err = observation_cls(backend=backend, reason=reason, handle=handle)  # type: ignore[call-arg]
    # Assert
    assert getattr(err, "backend") == backend
    assert getattr(err, "reason") == reason
    assert getattr(err, "handle") == handle
    assert backend in str(err)
    assert reason in str(err)


def test_observation_error_catchable_as_taketurn_error() -> None:
    # Arrange
    observation_cls: type[TakeTurnError] = getattr(errors_module, "ObservationError")
    caught = False
    caught_handle: object = None
    # Act
    try:
        raise observation_cls(backend="fake", reason="raised for catch test", handle="0x42")  # type: ignore[call-arg]
    except TakeTurnError as ex:
        caught = True
        caught_handle = getattr(ex, "handle", None)
    # Assert
    assert caught is True
    assert caught_handle == "0x42"

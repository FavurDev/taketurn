"""Red-phase unit tests for the TakeTurn error taxonomy (TEST-ERR-01..09, TT-014, TT-140..TT-145 replay band)."""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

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
    # Gauntlet cdf49e37: SecretTokenEmptyError TT-146 added to the taxonomy.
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
        "SequenceError",
        "QueueWaitTimeoutError",
        "StepLimitExceededError",
        "NestedCaptureError",
        "RuntimeLimitExceededError",
        "InvalidOperationError",
        "SequenceStepError",
        "EvidenceWriteError",
        "StaleFrameRefusalError",
        "ReplayError",
        "SequenceVersionError",
        "InstrumentationSchemaDriftError",
        "ReplayBindingError",
        "RunPackageCorruptError",
        "RunNotFoundError",
        "SecretTokenEmptyError",
        "RegressionGenerationError",
        "RunNotEligibleError",
        "ExpectationStepMissingError",
        "UnsupportedOperationError",
        "OutputPathRefusedError",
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
        and "code" in cls.__dict__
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
        and "code" in cls.__dict__
    ]
    # Assert
    assert "TT-012" in codes
    assert "TT-013" in codes
    assert "TT-010" in codes
    assert "TT-011" in codes
    assert len(codes) == len(set(codes))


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
        and "code" in cls.__dict__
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


def test_sequence_error_band_uniqueness_and_reservation() -> None:
    # Arrange
    members = inspect.getmembers(errors_module, inspect.isclass)
    # Act
    codes = [
        cls.code
        for _, cls in members
        if issubclass(cls, TakeTurnError)
        and cls is not TakeTurnError
        and cls.__module__ == errors_module.__name__
        and "code" in cls.__dict__
    ]
    # Assert
    for code in (
        "TT-120",
        "TT-121",
        "TT-122",
        "TT-123",
        "TT-124",
        "TT-125",
        "TT-126",
        "TT-127",
        "TT-140",
        "TT-141",
        "TT-142",
        "TT-143",
        "TT-144",
        "TT-145",
    ):
        assert codes.count(code) == 1
    for reserved in ("TT-128", "TT-129"):
        assert reserved not in codes
    assert len(codes) == len(set(codes))


def test_sequence_error_code_to_class_mapping() -> None:
    # Arrange
    mapping = {
        "TT-120": "QueueWaitTimeoutError",
        "TT-121": "StepLimitExceededError",
        "TT-122": "NestedCaptureError",
        "TT-123": "RuntimeLimitExceededError",
        "TT-124": "InvalidOperationError",
        "TT-125": "SequenceStepError",
        "TT-126": "EvidenceWriteError",
    }
    sequence_base: type = getattr(errors_module, "SequenceError")
    # Act + Assert
    for code, cls_name in mapping.items():
        cls: type = getattr(errors_module, cls_name)
        assert cls.code == code
        assert issubclass(cls, sequence_base) is True
        assert issubclass(cls, TakeTurnError) is True


def test_sequence_errors_catchability() -> None:
    # Arrange
    sequence_base: type = getattr(errors_module, "SequenceError")
    assert issubclass(sequence_base, TakeTurnError) is True
    cases: list[tuple[str, dict[str, object]]] = [
        ("SequenceError", {"message": "boom"}),
        ("QueueWaitTimeoutError", {"waited_ms": 1.0, "limit_ms": 1, "target_key": "k"}),
        ("StepLimitExceededError", {"count": 2, "max_steps": 1}),
        ("NestedCaptureError", {"session_id": "ses_1"}),
        (
            "RuntimeLimitExceededError",
            {"operation_id": "op_1", "index": 0, "elapsed_ms": 2, "limit_ms": 1},
        ),
        ("InvalidOperationError", {"message": "bad"}),
        ("SequenceStepError", {"operation_id": "op_1", "index": 0, "cause_code": "TT-013"}),
        ("EvidenceWriteError", {"reason": "disk full"}),
    ]
    # Act + Assert
    for cls_name, kwargs in cases:
        cls: type = getattr(errors_module, cls_name)
        for caught_as in (sequence_base, TakeTurnError, Exception):
            try:
                raise cls(**kwargs)  # type: ignore[call-arg]
            except caught_as:
                pass
            else:
                raise AssertionError(f"{cls_name} not catchable as {caught_as}")


def test_sequence_error_base_defaults() -> None:
    # Arrange
    sequence_base: type = getattr(errors_module, "SequenceError")
    msg = "Custom sequence issue"
    # Act
    err = sequence_base(msg)  # type: ignore[call-arg]
    default_err = sequence_base()  # type: ignore[call-arg]
    # Assert
    assert err.code == "TT-001"
    assert err.message == "Custom sequence issue"
    assert "[TT-001] Custom sequence issue" in str(err)
    assert "[TT-001] Sequence error occurred" in str(default_err)


def test_tt120_queue_wait_timeout_error_fields() -> None:
    # Arrange
    cls: type = getattr(errors_module, "QueueWaitTimeoutError")
    waited_ms = 1250.5
    limit_ms = 1000
    target_key = "window:0x1234"
    result = {"partial": True}
    # Act
    err = cls(waited_ms=waited_ms, limit_ms=limit_ms, target_key=target_key, result=result)  # type: ignore[call-arg]
    # Assert
    assert isinstance(err, getattr(errors_module, "SequenceError")) is True
    assert err.code == "TT-120"
    assert err.waited_ms == 1250.5
    assert err.limit_ms == 1000
    assert err.target_key == "window:0x1234"
    assert err.result == {"partial": True}
    assert "[TT-120]" in str(err)
    assert "Queue wait timed out after 1250.5 ms" in str(err)
    assert "window:0x1234" in str(err)


def test_tt121_step_limit_exceeded_error_fields() -> None:
    # Arrange
    cls: type = getattr(errors_module, "StepLimitExceededError")
    # Act
    err = cls(count=257, max_steps=256)  # type: ignore[call-arg]
    # Assert
    assert isinstance(err, getattr(errors_module, "SequenceError")) is True
    assert err.code == "TT-121"
    assert err.count == 257
    assert err.max_steps == 256
    assert "[TT-121]" in str(err)
    assert "Interaction step count 257 exceeds maximum allowed steps 256" in str(err)


def test_tt122_nested_capture_error_fields() -> None:
    # Arrange
    cls: type = getattr(errors_module, "NestedCaptureError")
    # Act
    err = cls(session_id="ses_capture_active_1")  # type: ignore[call-arg]
    # Assert
    assert isinstance(err, getattr(errors_module, "SequenceError")) is True
    assert err.code == "TT-122"
    assert err.session_id == "ses_capture_active_1"
    assert "[TT-122]" in str(err)
    assert "session 'ses_capture_active_1' already has an active interaction builder open" in str(
        err
    )


def test_tt123_runtime_limit_exceeded_error_fields() -> None:
    # Arrange
    cls: type = getattr(errors_module, "RuntimeLimitExceededError")
    result = {"status": "partial"}
    # Act
    err = cls(operation_id="op_0012", index=11, elapsed_ms=60050.2, limit_ms=60000, result=result)  # type: ignore[call-arg]
    # Assert
    assert isinstance(err, getattr(errors_module, "SequenceError")) is True
    assert err.code == "TT-123"
    assert err.operation_id == "op_0012"
    assert err.index == 11
    assert err.elapsed_ms == 60050.2
    assert err.limit_ms == 60000
    assert err.result == {"status": "partial"}
    assert "[TT-123]" in str(err)
    assert "operation 'op_0012'" in str(err)
    assert "index 11" in str(err)


def test_tt124_invalid_operation_error_fields() -> None:
    # Arrange
    cls: type = getattr(errors_module, "InvalidOperationError")
    # Act
    err = cls(
        message="Unknown family 'custom'",
        operation_id="op_0001",
        family="custom",
        verb="run",
        details={"raw": True},
    )  # type: ignore[call-arg]
    # Assert
    assert isinstance(err, getattr(errors_module, "SequenceError")) is True
    assert err.code == "TT-124"
    assert err.operation_id == "op_0001"
    assert err.family == "custom"
    assert err.verb == "run"
    assert err.details == {"raw": True}
    assert "[TT-124]" in str(err)
    assert "Invalid operation 'op_0001' (run): Unknown family 'custom'" in str(err)


def test_tt125_sequence_step_error_fields() -> None:
    # Arrange
    cls: type = getattr(errors_module, "SequenceStepError")
    result = {"steps": ["op_0001", "op_0002"]}
    cleanup_issues = [{"stage": "release_hold", "code": "TT-013"}]
    # Act
    err = cls(
        operation_id="op_0004",
        index=3,
        cause_code="TT-013",
        message="Input coordinate rejected",
        result=result,
        cleanup_issues=cleanup_issues,
    )  # type: ignore[call-arg]
    # Assert
    assert isinstance(err, getattr(errors_module, "SequenceError")) is True
    assert err.code == "TT-125"
    assert err.operation_id == "op_0004"
    assert err.index == 3
    assert err.cause_code == "TT-013"
    assert err.result == {"steps": ["op_0001", "op_0002"]}
    assert isinstance(err.cleanup_issues, tuple) is True
    assert len(err.cleanup_issues) == 1
    assert "[TT-125]" in str(err)
    assert "operation 'op_0004' (index 3) with code TT-013: Input coordinate rejected" in str(err)


def test_tt126_evidence_write_error_fields() -> None:
    # Arrange
    cls: type = getattr(errors_module, "EvidenceWriteError")
    # Act
    err = cls(
        reason="Read-only file system",
        run_id="run_20260924T120000Z_abcdef",
        path=Path("/var/log/run/manifest.json"),
    )  # type: ignore[call-arg]
    # Assert
    assert isinstance(err, getattr(errors_module, "SequenceError")) is True
    assert err.code == "TT-126"
    assert err.reason == "Read-only file system"
    assert err.run_id == "run_20260924T120000Z_abcdef"
    assert err.path == Path("/var/log/run/manifest.json")
    assert "[TT-126]" in str(err)
    assert "run 'run_20260924T120000Z_abcdef'" in str(err)
    assert "Read-only file system" in str(err)


def test_tt140_sequence_version_error_fields() -> None:
    # Arrange
    cls: type = getattr(errors_module, "SequenceVersionError")
    # Act
    err = cls(found=2, supported=(1,))  # type: ignore[call-arg]
    # Assert
    assert isinstance(err, getattr(errors_module, "ReplayError")) is True
    assert isinstance(err, getattr(errors_module, "SequenceError")) is True
    assert err.code == "TT-140"
    assert err.found == 2
    assert err.supported == (1,)
    assert "[TT-140]" in str(err)
    assert "unsupported run package version 2; supported: 1" in str(err)


def test_tt141_replay_error_base() -> None:
    # Arrange
    cls: type = getattr(errors_module, "ReplayError")
    msg = "Replay pre-flight check failed"
    # Act
    err = cls(msg)  # type: ignore[call-arg]
    default_err = cls()  # type: ignore[call-arg]
    # Assert
    assert err.code == "TT-141"
    assert isinstance(err, getattr(errors_module, "SequenceError")) is True
    assert "[TT-141]" in str(err)
    assert "Replay pre-flight check failed" in str(err)
    assert "Sequence error occurred" in str(default_err)


def test_tt142_schema_drift_error_fields() -> None:
    # Arrange
    cls: type = getattr(errors_module, "InstrumentationSchemaDriftError")

    class DummyDriftItem:
        def __init__(
            self,
            provider_type: str,
            subject_kind: str,
            subject_name: str,
            expected: str,
            actual: str,
        ) -> None:
            self.provider_type = provider_type
            self.subject_kind = subject_kind
            self.subject_name = subject_name
            self.expected = expected
            self.actual = actual

    item1 = DummyDriftItem("mcp", "tool", "fetch", "sha256:1111", "sha256:2222")
    item2 = DummyDriftItem("mcp", "tool", "calculate", "sha256:aaaa", "<absent>")
    # Act
    err = cls(drift_items=[item1, item2])  # type: ignore[call-arg]
    # Assert
    assert err.code == "TT-142"
    assert isinstance(err, getattr(errors_module, "ReplayError")) is True
    names = [item.subject_name for item in err.drift_items]
    assert names == ["calculate", "fetch"]
    assert "[TT-142]" in str(err)
    assert "instrumentation schema drift:" in str(err)
    assert "sha256:1111" in str(err)
    assert "sha256:2222" in str(err)
    assert "<absent>" in str(err)


def test_tt143_replay_binding_error_fields() -> None:
    # Arrange
    cls: type = getattr(errors_module, "ReplayBindingError")
    # Act
    err_binding = cls(kind="instrument_binding", name="mcp:calc")  # type: ignore[call-arg]
    err_target = cls(kind="window_target")  # type: ignore[call-arg]
    # Assert
    assert err_binding.code == "TT-143"
    assert isinstance(err_binding, getattr(errors_module, "ReplayError")) is True
    assert "[TT-143]" in str(err_binding)
    assert "Replay requires instrument binding 'mcp:calc'" in str(err_binding)
    assert err_target.code == "TT-143"
    assert "[TT-143]" in str(err_target)
    assert "Replay requires window target" in str(err_target)


def test_tt144_run_package_corrupt_error_fields() -> None:
    # Arrange
    cls: type = getattr(errors_module, "RunPackageCorruptError")
    run_id = "run_0123456789ab"
    # Act
    err = cls(run_id=run_id, part="manifest.json", reason="manifest_missing")  # type: ignore[call-arg]
    # Assert
    assert err.code == "TT-144"
    assert isinstance(err, getattr(errors_module, "SequenceError")) is True
    assert isinstance(err, getattr(errors_module, "ReplayError")) is False
    assert err.run_id == run_id
    assert err.part == "manifest.json"
    assert err.reason == "manifest_missing"
    assert "[TT-144]" in str(err)
    assert (
        "Run package 'run_0123456789ab' part 'manifest.json' is corrupt: manifest_missing"
        in str(err)
    )


def test_tt145_run_not_found_error_fields() -> None:
    # Arrange
    cls: type = getattr(errors_module, "RunNotFoundError")
    run_id = "run_nonexistent_123"
    # Act
    err = cls(run_id=run_id)  # type: ignore[call-arg]
    # Assert
    assert err.code == "TT-145"
    assert isinstance(err, getattr(errors_module, "SequenceError")) is True
    assert isinstance(err, getattr(errors_module, "ReplayError")) is False
    assert err.run_id == run_id
    assert "[TT-145]" in str(err)
    assert "Run package 'run_nonexistent_123' not found" in str(err)


def test_replay_error_band_catchability() -> None:
    # Arrange
    replay_base: type = getattr(errors_module, "ReplayError")
    sequence_base: type = getattr(errors_module, "SequenceError")
    # Act + Assert
    for cls_name, kwargs in [
        ("SequenceVersionError", {"found": 2, "supported": (1,)}),
        ("InstrumentationSchemaDriftError", {"drift_items": []}),
        ("ReplayBindingError", {"kind": "instrument_binding", "name": "mcp:calc"}),
    ]:
        cls: type = getattr(errors_module, cls_name)
        for caught_as in (replay_base, sequence_base):
            try:
                raise cls(**kwargs)  # type: ignore[call-arg]
            except caught_as:
                pass
            else:
                raise AssertionError(f"{cls_name} not catchable as {caught_as}")
    for cls_name, kwargs in [
        (
            "RunPackageCorruptError",
            {"run_id": "run_0123456789ab", "part": "manifest.json", "reason": "x"},
        ),
        ("RunNotFoundError", {"run_id": "run_nonexistent_123"}),
    ]:
        cls2: type = getattr(errors_module, cls_name)
        try:
            raise cls2(**kwargs)  # type: ignore[call-arg]
        except sequence_base:
            pass
        else:
            raise AssertionError(f"{cls_name} not catchable as SequenceError")
        caught = False
        try:
            raise cls2(**kwargs)  # type: ignore[call-arg]
        except replay_base:
            caught = True
        except sequence_base:
            caught = False
        assert caught is False


def test_tt144_tt145_normative_docstrings() -> None:
    # Arrange
    corrupt_cls: type = getattr(errors_module, "RunPackageCorruptError")
    not_found_cls: type = getattr(errors_module, "RunNotFoundError")
    # Act
    corrupt_doc = corrupt_cls.__doc__ or ""
    not_found_doc = not_found_cls.__doc__ or ""
    # Assert
    assert "manifest.json is missing" in corrupt_doc
    assert "present on disk" in corrupt_doc
    assert "manifest_missing" in corrupt_doc
    assert "directory 'runs/<run_id>/' does not exist" in not_found_doc
    assert "regex pattern" in not_found_doc


def test_secret_token_empty_error_envelope() -> None:
    # Arrange
    cls: type = getattr(errors_module, "SecretTokenEmptyError")
    # Act
    err = cls()  # type: ignore[call-arg]
    # Assert
    assert issubclass(cls, TakeTurnError) is True
    assert issubclass(cls, ValueError) is True
    assert err.code == "TT-146"
    assert err.envelope() == {"code": "TT-146", "message": "value must be a non-empty string"}
    assert isinstance(err, TakeTurnError) is True
    assert isinstance(err, ValueError) is True
    assert "[TT-146]" in str(err)


def test_tt151_run_not_eligible_not_found_hint() -> None:
    # Arrange
    cls: type = getattr(errors_module, "RunNotEligibleError")
    base: type = getattr(errors_module, "RegressionGenerationError")
    reason = "not_found"
    run_id = "run_0123456789ab"
    # Act
    err = cls(reason=reason, run_id=run_id)  # type: ignore[call-arg]
    # Assert
    assert err.code == "TT-151"
    assert err.reason == "not_found"
    assert err.run_id == "run_0123456789ab"
    assert isinstance(err, base) is True
    assert isinstance(err, TakeTurnError) is True
    assert str(err).startswith("[TT-151]") is True
    assert "not_found" in str(err)
    lines = str(err).splitlines()
    assert lines[-1].startswith("hint: ") is True
    assert lines[-1] == "hint: verify the run exists in the catalog or record a new run"


def test_tt150_band_hierarchy_and_codes() -> None:
    # Arrange
    base: type = getattr(errors_module, "RegressionGenerationError")
    cases: list[tuple[str, str, dict[str, object]]] = [
        ("RegressionGenerationError", "TT-150", {"reason": "compile_error"}),
        ("RunNotEligibleError", "TT-151", {"reason": "status"}),
        ("ExpectationStepMissingError", "TT-152", {"reason": "step_out_of_range", "step": 5}),
        (
            "UnsupportedOperationError",
            "TT-153",
            {"reason": "unknown_verb", "position": 1, "verb": "reboot"},
        ),
        (
            "OutputPathRefusedError",
            "TT-154",
            {"reason": "inside_runs_root", "path": Path("/storage/runs/test.py")},
        ),
    ]
    # Act + Assert
    for cls_name, expected_code, kwargs in cases:
        cls: type = getattr(errors_module, cls_name)
        err = cls(**kwargs)  # type: ignore[call-arg]
        assert err.code == expected_code
        assert issubclass(cls, base) is True
        assert issubclass(cls, TakeTurnError) is True
        assert hasattr(err, "reason") is True
        assert err.reason == kwargs["reason"]
        assert str(err).splitlines()[-1].startswith("hint: ") is True


def test_tt150_band_catchability() -> None:
    # Arrange
    base: type = getattr(errors_module, "RegressionGenerationError")
    names = (
        "RunNotEligibleError",
        "ExpectationStepMissingError",
        "UnsupportedOperationError",
        "OutputPathRefusedError",
    )
    kwargs_map: dict[str, dict[str, object]] = {
        "RunNotEligibleError": {"reason": "status"},
        "ExpectationStepMissingError": {"reason": "step_out_of_range", "step": 1},
        "UnsupportedOperationError": {"reason": "unknown_verb", "verb": "reboot"},
        "OutputPathRefusedError": {"reason": "missing_parent"},
    }
    # Act + Assert
    for cls_name in names:
        cls: type = getattr(errors_module, cls_name)
        err = cls(**kwargs_map[cls_name])  # type: ignore[call-arg]
        try:
            raise err
        except base:
            pass
        else:
            raise AssertionError("Failed to catch as RegressionGenerationError")
        try:
            raise err
        except TakeTurnError:
            pass
        else:
            raise AssertionError("Failed to catch as TakeTurnError")


def test_tt140_sequence_version_hint() -> None:
    # Arrange
    cls: type = getattr(errors_module, "SequenceVersionError")
    # Act
    err = cls(found=2, supported=(1,))  # type: ignore[call-arg]
    # Assert
    assert err.code == "TT-140"
    assert err.found == 2
    assert err.supported == (1,)
    assert "[TT-140]" in str(err)
    assert "unsupported run package version 2; supported: 1" in str(err)
    lines = str(err).splitlines()
    assert (
        lines[-1]
        == "hint: re-record the run with the current TakeTurn version or load it with the matching package schema"
    )


def test_tt142_schema_drift_hint() -> None:
    # Arrange
    from taketurn.sequence.compat import DriftItem

    cls: type = getattr(errors_module, "InstrumentationSchemaDriftError")
    item = DriftItem(
        provider_type="mcp",
        subject_kind="tool",
        subject_name="echo",
        expected="sha256:1",
        actual="sha256:2",
    )
    # Act
    err = cls(drift_items=[item])  # type: ignore[call-arg]
    # Assert
    assert err.code == "TT-142"
    assert "[TT-142]" in str(err)
    assert "instrumentation schema drift:" in str(err)
    lines = str(err).splitlines()
    assert (
        lines[-1]
        == "hint: the bound instrument's tool/resource schema changed since recording \u2014 re-bind the expected provider version or re-record the run"
    )


def test_tt143_replay_binding_hint() -> None:
    # Arrange
    cls: type = getattr(errors_module, "ReplayBindingError")
    # Act
    err_a = cls(kind="window_target", name="calc_window", client_size=(1024, 768))  # type: ignore[call-arg]
    err_b = cls(kind="window_target")  # type: ignore[call-arg]
    err_c = cls(kind="instrument_binding", name="mcp:calc")  # type: ignore[call-arg]
    # Assert
    assert err_a.code == "TT-143"
    assert "[TT-143]" in str(err_a)
    assert "Replay requires window target 'calc_window'" in str(err_a)
    assert (
        str(err_a).splitlines()[-1]
        == "hint: resize the target window to the recorded client size 1024x768 or re-record at the current size"
    )
    assert (
        str(err_b).splitlines()[-1]
        == "hint: resize the target window to the recorded client size or re-record at the current size"
    )
    assert str(err_c).splitlines()[-1].startswith("hint: ") is True


def test_render_drift_hint_line() -> None:
    # Arrange
    from taketurn.sequence.compat import DriftItem, render_drift

    item = DriftItem(
        provider_type="mcp",
        subject_kind="tool",
        subject_name="echo",
        expected="sha256:1",
        actual="sha256:2",
    )
    # Act
    report = render_drift([item])
    # Assert
    assert report.startswith("TT-142 instrumentation schema drift:") is True
    lines = report.splitlines()
    assert (
        lines[-1]
        == "hint: the bound instrument's tool/resource schema changed since recording \u2014 re-bind the expected provider version or re-record the run"
    )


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
    observer = WindowObserver(
        registry=MagicMock(), management=management, adapter=adapter, storage_manager=MagicMock()
    )
    observer._registry.resolve.return_value = MagicMock(handle="invalid_handle_000")
    # Act + Assert
    with __import__("pytest").raises(getattr(errors_module, "ObservationError")) as exc_info:
        asyncio.run(observer.capture(session_id="ses_00000000000000000000000000000001"))
    assert exc_info.value.code == "TT-014"
    assert (
        "invalid_handle_000" in str(exc_info.value)
        or "no such window" in str(exc_info.value).lower()
    )


def test_run_catalog_load_corrupt_and_missing_raise_typed_errors(tmp_path) -> None:
    # Arrange
    from taketurn.artifacts import StorageManager
    from taketurn.sequence.catalog import RunCatalog

    storage = StorageManager(tmp_path)
    catalog = RunCatalog(storage=storage)
    run_dir = tmp_path / "runs" / "run_0123456789ab"
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text("{ invalid json", encoding="utf-8")
    # Act + Assert
    with __import__("pytest").raises(getattr(errors_module, "RunPackageCorruptError")) as exc_info:
        catalog.load("run_0123456789ab")
    assert exc_info.value.code == "TT-144"
    with __import__("pytest").raises(getattr(errors_module, "RunNotFoundError")) as exc_info2:
        catalog.load("run_fffffffffffe")
    assert exc_info2.value.code == "TT-145"


def test_secret_token_empty_and_whitespace_raise_tt146() -> None:
    # Arrange
    from taketurn.models import SecretToken

    # Act + Assert
    with __import__("pytest").raises(getattr(errors_module, "SecretTokenEmptyError")) as exc_info:
        SecretToken("")
    assert exc_info.value.code == "TT-146"
    with __import__("pytest").raises(getattr(errors_module, "SecretTokenEmptyError")):
        SecretToken("   ")

"""Structural taxonomy audits for the TakeTurn error taxonomy (Phase 10 Sprint 1 Task 5).

Retired: all direct-construction diagnostic-field tests (TD-GP8-4/TD-GP9-3).
Public-facade drivers live in tests/unit/test_error_path_suite.py.
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import taketurn.errors as errors_module
from taketurn.errors import TakeTurnError


def test_errors_module_is_leaf_no_taketurn_imports() -> None:
    # Arrange
    source = (Path(__file__).resolve().parents[2] / "src" / "taketurn" / "errors.py").read_text(
        encoding="utf-8"
    )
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


def test_error_code_uniqueness() -> None:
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
    assert len(codes) > 0
    assert len(codes) == len(set(codes))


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
        "ConnectionNotFoundError",
        "ConnectionExistsError",
        "WindowNotFoundError",
        "WindowOwnershipError",
        "InputRejectedError",
        "ObservationError",
        "WindowFocusError",
        "InputDeliveryUncertainError",
        "SeatBusyError",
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
        "AnimationExportError",
        "MediaDependencyMissingError",
        "AnimationInputError",
        "AnimationSizeBudgetError",
        "AnimationOutputError",
    }
    for unreachable in ("TakeTurnTimeoutError",):
        assert unreachable not in names


def test_new_errors_inherit_from_taketurn_error() -> None:
    # Arrange
    members = inspect.getmembers(errors_module, inspect.isclass)
    classes = [
        cls
        for _, cls in members
        if issubclass(cls, TakeTurnError)
        and cls is not TakeTurnError
        and cls.__module__ == errors_module.__name__
    ]
    # Act
    results = [(cls.__name__, issubclass(cls, Exception)) for cls in classes]
    # Assert
    assert len(classes) > 0
    for name, is_exc in results:
        assert is_exc is True, name


def test_animation_error_band_codes() -> None:
    # Arrange
    expected = {
        "AnimationExportError": "TT-160",
        "MediaDependencyMissingError": "TT-161",
        "AnimationInputError": "TT-162",
        "AnimationSizeBudgetError": "TT-163",
        "AnimationOutputError": "TT-164",
    }
    # Act / Assert
    base_cls = getattr(errors_module, "AnimationExportError")
    for name, code in expected.items():
        cls = getattr(errors_module, name)
        assert cls.code == code
        if name != "AnimationExportError":
            assert issubclass(cls, base_cls)
    missing_cls = getattr(errors_module, "MediaDependencyMissingError")
    missing_err = missing_cls()
    assert missing_err.code == "TT-161"
    assert 'pip install "taketurn[media]"' in str(missing_err)
    assert errors_module.RegressionGenerationError.code == "TT-150"
    assert errors_module.RunNotEligibleError.code == "TT-151"
    assert errors_module.ExpectationStepMissingError.code == "TT-152"
    assert errors_module.UnsupportedOperationError.code == "TT-153"
    assert errors_module.OutputPathRefusedError.code == "TT-154"


def test_errors_module_docstring_names_animation_band() -> None:
    """AC-6: src/taketurn/errors.py module docstring names TT-160..TT-164."""
    # Arrange
    docstring = errors_module.__doc__ or ""
    expected_pairs = (
        ("AnimationExportError", "TT-160"),
        ("MediaDependencyMissingError", "TT-161"),
        ("AnimationInputError", "TT-162"),
        ("AnimationSizeBudgetError", "TT-163"),
        ("AnimationOutputError", "TT-164"),
    )
    codes = [code for _, code in expected_pairs]

    # Act
    present = [code for code in codes if code in docstring]

    # Assert
    assert present == codes, (
        f"errors.py module docstring missing animation band codes: "
        f"{[c for c in codes if c not in present]}"
    )
    for cls_name, expected_code in expected_pairs:
        cls = getattr(errors_module, cls_name)
        assert (
            cls.code == expected_code
        ), f"{cls_name}.code expected {expected_code}, got {cls.code}"

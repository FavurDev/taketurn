"""Regression package facade composition root (Phase 8 Sprint 2 Task 4).

Exposes generate_regression, run_regression, and failure_evidence plus
public expectation/target types and resolve_pointer under a minimal
14-symbol __all__.
"""

# CHANGELOG:
# - Phase 8 Sprint 1 Task 2: Created regression package marker re-exporting emitter, expectations, and generator.
# - Phase 8 Sprint 2 Task 2: Added failure_evidence context manager with FailureSummary/FailureEvidenceRecorder re-exports.
# - Phase 8 Sprint 2 Task 4: Added generate_regression, run_regression, and RegressionFacade; pruned __all__ to 14 symbols.

from __future__ import annotations

import importlib.util
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, Literal, cast

from taketurn._logging import REDACTION_MASK, get_logger
from taketurn.artifacts import StorageManager
from taketurn.regression.emitter import FactoryTarget, InstrumentTarget, TargetSpec, WindowTarget
from taketurn.regression.expectations import (
    Expectation,
    ExpectationSet,
    ObservationExpectation,
    StepStatusExpectation,
    StructuredFieldExpectation,
    resolve_pointer,
)
from taketurn.regression.generator import GenerationResult, RegressionGenerator
from taketurn.sequence.catalog import RunCatalog
from taketurn.sequence.package import RunPackage
from taketurn.sequence.results import SequenceResult

if TYPE_CHECKING:
    from taketurn import TakeTurn
    from taketurn.regression.failures import FailureEvidenceRecorder, FailureSummary

# General secret shape the shared redactor does not cover: a credential
# value following the word "password" in free text (e.g. exception messages).
_PASSWORD_VALUE_PATTERN = re.compile(r"(?i)\bpassword\s*[:=]?\s*\S+")


def _validate_session_id(session_id: str | None) -> None:
    """Validate an optional session identifier, rejecting empty/whitespace."""
    if session_id is not None and (not isinstance(session_id, str) or not session_id.strip()):
        raise ValueError("session_id must be a non-empty string")


@contextmanager
def failure_evidence(
    session_id: str,
    *,
    source_run_id: str = "",
    run_id: str = "",
    storage: StorageManager | None = None,
    destination_path: Path | str | None = None,
) -> Iterator[FailureEvidenceRecorder]:
    """Manage a FailureEvidenceRecorder lifecycle for an execution session.

    Args:
        session_id: Explicit TakeTurn session identifier.
        source_run_id: Provenance run identifier.
        run_id: Execution run identifier.
        storage: Optional storage manager for default destination resolution.
        destination_path: Explicit artifact destination; resolved by default when None.

    Yields:
        Attached FailureEvidenceRecorder for the session.

    Raises:
        ValueError: If session_id is empty or whitespace.
        BaseException: Re-raises the original with-body exception unmodified.
    """
    from taketurn.regression.failures import FailureEvidenceRecorder, FailureSummary

    recorder = FailureEvidenceRecorder(storage)
    recorder.attach(session_id=session_id, source_run_id=source_run_id, run_id=run_id)
    try:
        yield recorder
    except BaseException as original_exc:
        diag_context: dict[str, Any] = {
            "session_id": session_id,
            "run_id": run_id,
            "source_run_id": source_run_id,
        }
        raw_message = str(original_exc)
        sanitized_message = _PASSWORD_VALUE_PATTERN.sub("password " + REDACTION_MASK, raw_message)
        failure_summary = FailureSummary(
            session_id=session_id,
            message=sanitized_message,
            context=diag_context,
            source_run_id=source_run_id,
            run_id=run_id,
        )
        if destination_path is not None:
            resolved_dest = Path(destination_path)
        elif storage is not None:
            name = run_id or session_id
            resolved_dest = storage.resolve("regression/failures/" + name + ".json")
        else:
            resolved_dest = Path("failure_evidence_" + session_id + ".json")
        try:
            recorder.write_evidence(resolved_dest, failure_summary)
        except Exception as write_err:  # noqa: BLE001 - write failure must never mask the original
            get_logger().warning("writing failure evidence failed: %s", write_err)
        raise
    finally:
        recorder.detach()


def generate_regression(
    run: str | RunPackage,
    *,
    expectations: ExpectationSet,
    targets: tuple[TargetSpec, ...] = (),
    output_path: Path | str,
    session_mode: Literal["create", "attach"] = "create",
    session_id: str | None = None,
    catalog: RunCatalog | None = None,
    storage: StorageManager | None = None,
    generator: RegressionGenerator | None = None,
) -> GenerationResult:
    """Generate a readable, deterministic pytest regression test module.

    Args:
        run: Persisted run ID or in-memory RunPackage.
        expectations: Caller-selected assertions validated against the package.
        targets: Target specifications mapping recorded bindings.
        output_path: Destination path for the generated module (.py).
        session_mode: Session lifecycle mode ('create' or 'attach').
        session_id: Optional explicit session ID to validate and thread into the generation.
        catalog: Optional RunCatalog instance for resolving run packages.
        storage: Optional StorageManager for path containment checks.
        generator: Optional pre-configured RegressionGenerator instance.

    Returns:
        GenerationResult containing the written path, run ID, and source.

    Raises:
        ValueError: If session_id is empty or whitespace.
        RunNotEligibleError: If the run is not completed or cannot be used (TT-151).
        ExpectationStepMissingError: If expectations or bindings do not match (TT-152).
        UnsupportedOperationError: If an operation verb cannot be emitted (TT-153).
        OutputPathRefusedError: If the output path is invalid or disallowed (TT-154).
        RegressionGenerationError: If compilation or atomic write fails (TT-150).
    """
    _validate_session_id(session_id)
    if generator is None:
        if catalog is None:
            if storage is None:
                raise ValueError("storage or catalog is required when generator is not provided")
            resolved_catalog = RunCatalog(storage)
        else:
            resolved_catalog = catalog
        active_generator = RegressionGenerator(catalog=resolved_catalog, storage=storage)
    else:
        active_generator = generator
    return active_generator.generate(
        run=run,
        expectations=expectations,
        targets=targets,
        output_path=output_path,
        session_mode=session_mode,
    )


def _load_module_from_path(target_path: Path) -> ModuleType:
    """Load a Python module in-process from a filesystem path."""
    unique_name = "tt_regression_" + re.sub(r"[^0-9A-Za-z]", "_", target_path.stem)
    module_spec = importlib.util.spec_from_file_location(unique_name, target_path)
    if module_spec is None or module_spec.loader is None:
        raise ImportError("Failed to load module spec from path")
    loaded_module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(loaded_module)
    return loaded_module


def run_regression(
    module: Path | str | ModuleType,
    *,
    session_id: str | None = None,
    tt: TakeTurn | None = None,
    check: bool = True,
) -> SequenceResult | None:
    """Directly execute a generated regression module in-process without pytest.

    Args:
        module: Path to the generated .py file, or already loaded ModuleType.
        session_id: Optional explicit session ID to thread into execution.
        tt: Optional TakeTurn runtime instance. If None, a temporary instance is managed.
        check: Whether to verify expectations after interaction execution (default True).

    Returns:
        SequenceResult from the executed interaction, or None if executing via test function.

    Raises:
        ValueError: If session_id is empty/whitespace or module path is invalid.
        FileNotFoundError: If module path does not exist on disk.
        AttributeError: If module does not export run_regression or test functions.
    """
    _validate_session_id(session_id)
    if isinstance(module, (str, Path)):
        target_path = Path(module)
        if not target_path.exists():
            raise FileNotFoundError("Regression module path does not exist")
        if target_path.suffix != ".py":
            raise ValueError("Regression module must be a Python source file (.py)")
        loaded_module = _load_module_from_path(target_path)
    elif isinstance(module, ModuleType):
        loaded_module = module
    else:
        raise TypeError("module must be a Path, str, or ModuleType")

    if session_id is not None and tt is not None:
        run_fn = getattr(loaded_module, "run_regression", None)
        if not callable(run_fn):
            raise AttributeError("Module does not export run_regression function")
        exec_result = cast("SequenceResult | None", run_fn(tt, session_id))
        if check:
            check_fn = getattr(loaded_module, "check_expectations", None)
            if callable(check_fn):
                source_run_id = str(getattr(loaded_module, "SOURCE_RUN_ID", "") or "")
                with failure_evidence(session_id=session_id, source_run_id=source_run_id):
                    check_fn(exec_result)
        return exec_result

    if session_id is not None and tt is None:
        run_fn = getattr(loaded_module, "run_regression", None)
        if not callable(run_fn):
            raise AttributeError("Module does not export run_regression function")
        import tempfile

        from taketurn import TakeTurn as _TakeTurn

        local_tt = _TakeTurn(storage_root=tempfile.mkdtemp(prefix="tt-regression-"))
        try:
            exec_result = cast("SequenceResult | None", run_fn(local_tt, session_id))
            if check:
                check_fn = getattr(loaded_module, "check_expectations", None)
                if callable(check_fn):
                    source_run_id = str(getattr(loaded_module, "SOURCE_RUN_ID", "") or "")
                    with failure_evidence(session_id=session_id, source_run_id=source_run_id):
                        check_fn(exec_result)
            return exec_result
        finally:
            local_tt.shutdown()

    for attr_name in dir(loaded_module):
        if attr_name.startswith(("test_regression_", "test_")):
            candidate = getattr(loaded_module, attr_name)
            if callable(candidate):
                candidate()
                return None
    raise AttributeError("Module contains no runnable regression or test entry point")


class RegressionFacade:
    """Public regression composition root fronting generation, execution, and diagnostics."""

    def __init__(
        self,
        generator: RegressionGenerator | None = None,
        storage: StorageManager | None = None,
        catalog: RunCatalog | None = None,
    ) -> None:
        """Bind facade to injected or default dependencies.

        Args:
            generator: Optional pre-configured RegressionGenerator.
            storage: Optional StorageManager for generation defaults.
            catalog: Optional RunCatalog for generation defaults.
        """
        self._generator = generator
        self._storage = storage
        self._catalog = catalog

    def generate(
        self,
        run: str | RunPackage,
        *,
        expectations: ExpectationSet,
        targets: tuple[TargetSpec, ...] = (),
        output_path: Path | str,
        session_mode: Literal["create", "attach"] = "create",
        session_id: str | None = None,
    ) -> GenerationResult:
        """Delegate to generate_regression.

        Args:
            run: Persisted run ID or in-memory RunPackage.
            expectations: Caller-selected assertions validated against the package.
            targets: Target specifications mapping recorded bindings.
            output_path: Destination path for the generated module (.py).
            session_mode: Session lifecycle mode ('create' or 'attach').
            session_id: Optional explicit session ID to validate and thread.

        Returns:
            GenerationResult containing the written path, run ID, and source.
        """
        return generate_regression(
            run,
            expectations=expectations,
            targets=targets,
            output_path=output_path,
            session_mode=session_mode,
            session_id=session_id,
            generator=self._generator,
            storage=self._storage,
            catalog=self._catalog,
        )

    def run(
        self,
        module: Path | str | ModuleType,
        *,
        session_id: str | None = None,
        tt: TakeTurn | None = None,
        check: bool = True,
    ) -> SequenceResult | None:
        """Delegate to run_regression.

        Args:
            module: Path to the generated .py file, or already loaded ModuleType.
            session_id: Optional explicit session ID to thread into execution.
            tt: Optional TakeTurn runtime instance.
            check: Whether to verify expectations after interaction execution.

        Returns:
            SequenceResult from the executed interaction, or None if via test function.
        """
        return run_regression(module, session_id=session_id, tt=tt, check=check)

    @property
    def failure_evidence(self) -> Any:
        """Return the failure_evidence context manager function.

        Returns:
            The module-level failure_evidence context manager.
        """
        return failure_evidence


__all__ = [
    "Expectation",
    "ExpectationSet",
    "FactoryTarget",
    "GenerationResult",
    "InstrumentTarget",
    "ObservationExpectation",
    "StepStatusExpectation",
    "StructuredFieldExpectation",
    "TargetSpec",
    "WindowTarget",
    "failure_evidence",
    "generate_regression",
    "resolve_pointer",
    "run_regression",
]

"""RegressionFacade wrapping RegressionGenerator and failure evidence."""

from __future__ import annotations

import importlib.util
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from taketurn.regression.generator import GenerationResult, RegressionGenerator


@dataclass(frozen=True, slots=True)
class RegressionRunResult:
    """Outcome of executing a generated regression test module."""

    test_path: Path
    passed: bool
    returncode: int
    tests_run: int
    failures: tuple[str, ...] = ()


def _default_module_runner(test_path: Path) -> RegressionRunResult:
    """Import and execute all top-level ``test_*`` callables in ``test_path`` in-process."""
    resolved = Path(test_path)
    if not resolved.is_file():
        return RegressionRunResult(
            test_path=resolved,
            passed=False,
            returncode=1,
            tests_run=0,
            failures=(f"Test file not found: {resolved}",),
        )
    spec = importlib.util.spec_from_file_location("_taketurn_regression_run", resolved)
    if spec is None or spec.loader is None:
        return RegressionRunResult(
            test_path=resolved,
            passed=False,
            returncode=1,
            tests_run=0,
            failures=(f"Could not load module spec from {resolved}",),
        )
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        return RegressionRunResult(
            test_path=resolved,
            passed=False,
            returncode=1,
            tests_run=0,
            failures=(f"Import failed: {type(exc).__name__}: {exc}",),
        )
    test_names = sorted(
        name for name, obj in vars(module).items() if name.startswith("test_") and callable(obj)
    )
    failures: list[str] = []
    for name in test_names:
        fn = getattr(module, name)
        try:
            fn()
        except Exception as exc:
            failures.append(f"{name}: {type(exc).__name__}: {exc}")
    passed = len(failures) == 0 and len(test_names) > 0
    return RegressionRunResult(
        test_path=resolved,
        passed=passed,
        returncode=0 if passed else 1,
        tests_run=len(test_names),
        failures=tuple(failures),
    )


class RegressionFacade:
    """Regression namespace: generate, run_regression, failure_evidence."""

    def __init__(
        self,
        generator: RegressionGenerator | Any = None,
        recorder: Any = None,
        runner: Callable[[Path], RegressionRunResult] | None = None,
    ) -> None:
        """Bind the facade to a generator, failure-evidence recorder, and optional test runner.

        Args:
            generator: RegressionGenerator instance (constructed by TakeTurn).
            recorder: FailureEvidenceRecorder instance (constructed by TakeTurn).
            runner: Optional injectable test runner taking a test module Path.
        """
        if generator is None:
            raise TypeError("generator is required")
        self._tt = None
        self._generator = generator
        self._recorder = recorder
        self._runner: Callable[[Path], RegressionRunResult] = (
            runner if runner is not None else _default_module_runner
        )

    def generate(self, *args: Any, **kwargs: Any) -> GenerationResult:
        """Generate a regression test module via the wrapped generator."""
        return self._generator.generate(*args, **kwargs)

    def run_regression(
        self,
        test_path: Path | str,
        *,
        runner: Callable[[Path], RegressionRunResult] | None = None,
    ) -> RegressionRunResult:
        """Execute a generated regression test module and return its outcome.

        Args:
            test_path: Path to the generated regression test file.
            runner: Optional per-call test runner overriding the default runner.

        Returns:
            RegressionRunResult reporting pass/fail status, returncode, and failures.
        """
        active_runner = runner if runner is not None else self._runner
        return active_runner(Path(test_path))

    @contextmanager
    def failure_evidence(self, *args: Any, **kwargs: Any) -> Iterator[Path]:
        """Yield a failure-evidence directory for a regression result."""
        recorder = getattr(self, "_recorder", None)
        if recorder is not None and hasattr(recorder, "evidence_context"):
            with recorder.evidence_context(*args, **kwargs) as evidence_dir:
                yield evidence_dir
            return
        import tempfile

        with tempfile.TemporaryDirectory(prefix="regression-evidence-") as tmp:
            yield Path(tmp)

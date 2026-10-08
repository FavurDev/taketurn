"""RegressionFacade wrapping RegressionGenerator and failure evidence."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from taketurn.regression.generator import GenerationResult, RegressionGenerator


class RegressionFacade:
    """Regression namespace: generate, run_regression, failure_evidence."""

    def __init__(self, generator: RegressionGenerator | Any = None, recorder: Any = None) -> None:
        """Bind the facade to a generator and failure-evidence recorder.

        Args:
            generator: RegressionGenerator instance (constructed by TakeTurn).
            recorder: FailureEvidenceRecorder instance (constructed by TakeTurn).
        """
        if generator is None:
            raise TypeError("generator is required")
        self._tt = None
        self._generator = generator
        self._recorder = recorder

    def generate(self, *args: Any, **kwargs: Any) -> GenerationResult:
        """Generate a regression test module via the wrapped generator."""
        return self._generator.generate(*args, **kwargs)

    def run_regression(self, *args: Any, **kwargs: Any) -> GenerationResult:
        """Generate (and record) a regression run; returns generation result."""
        return self._generator.generate(*args, **kwargs)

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

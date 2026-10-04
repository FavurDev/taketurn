"""Regression package marker (Phase 8 Sprint 1)."""

# CHANGELOG:
# - Phase 8 Sprint 1 Task 2: Created regression package marker re-exporting emitter, expectations, and generator.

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

__all__ = [
    "Expectation",
    "ExpectationSet",
    "FactoryTarget",
    "GenerationResult",
    "InstrumentTarget",
    "ObservationExpectation",
    "RegressionGenerator",
    "StepStatusExpectation",
    "StructuredFieldExpectation",
    "TargetSpec",
    "WindowTarget",
    "resolve_pointer",
]

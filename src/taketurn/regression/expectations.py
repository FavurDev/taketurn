"""Frozen regression expectation models and RFC 6901 pointer resolution."""

# CHANGELOG:
# - Phase 8 Sprint 1 Task 2: Created frozen ExpectationSet with validate() raising TT-151/TT-152.

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Union, cast

from taketurn.errors import ExpectationStepMissingError, RunNotEligibleError
from taketurn.sequence.model import JsonValue
from taketurn.sequence.package import RunPackage

StepStatusLiteral = Literal["ok", "failed", "not_executed"]

Expectation = Union["StepStatusExpectation", "StructuredFieldExpectation", "ObservationExpectation"]


def resolve_pointer(value: object, pointer: str) -> JsonValue:
    """Resolve an RFC 6901 JSON pointer against a JSON-compatible value.

    Args:
        value: Root JSON-compatible value to traverse.
        pointer: RFC 6901 pointer string ("" addresses the whole document).

    Returns:
        The targeted JSON value.

    Raises:
        ValueError: If pointer is not a string.
        KeyError: If the pointer cannot be resolved; carries the pointer text.
    """
    if not isinstance(pointer, str):
        raise ValueError("pointer must be a string")
    if pointer == "":
        return cast("JsonValue", value)
    if not pointer.startswith("/"):
        raise KeyError(pointer)
    current: object = value
    for raw_token in pointer.split("/")[1:]:
        token = raw_token.replace("~1", "/").replace("~0", "~")
        if isinstance(current, Mapping):
            if token in current:
                current = current[token]
            else:
                raise KeyError(pointer)
        elif isinstance(current, Sequence) and not isinstance(current, (str, bytes, bytearray)):
            if token.isdigit() and (token == "0" or not token.startswith("0")):
                index = int(token)
                if 0 <= index < len(current):
                    current = current[index]
                else:
                    raise KeyError(pointer)
            else:
                raise KeyError(pointer)
        else:
            raise KeyError(pointer)
    return cast("JsonValue", current)


@dataclass(frozen=True, slots=True)
class StepStatusExpectation:
    """Assertion on a step's execution status."""

    step: int
    status: StepStatusLiteral = "ok"

    def __post_init__(self) -> None:
        """Validate step index and status literal at construction time."""
        if isinstance(self.step, bool) or not isinstance(self.step, int) or self.step < 1:
            raise ValueError("step must be an integer >= 1")
        if self.status not in ("ok", "failed", "not_executed"):
            raise ValueError("status must be one of 'ok', 'failed', 'not_executed'")

    def describe(self) -> str:
        """Return a human-readable diagnostic description.

        Returns:
            Description string naming the step and expected status.
        """
        return f"step {self.step} status == '{self.status}'"


@dataclass(frozen=True, slots=True)
class StructuredFieldExpectation:
    """Assertion on an RFC 6901 pointer within an instrument step payload."""

    step: int
    pointer: str
    equals: JsonValue | None = None
    contains: str | None = None

    def __post_init__(self) -> None:
        """Validate step, pointer, and exactly-one-of equals/contains."""
        if isinstance(self.step, bool) or not isinstance(self.step, int) or self.step < 1:
            raise ValueError("step must be an integer >= 1")
        if not isinstance(self.pointer, str):
            raise ValueError("pointer must be a string")
        if self.pointer != "" and not self.pointer.startswith("/"):
            raise ValueError("pointer must start with '/' or be empty")
        has_equals = self.equals is not None
        has_contains = self.contains is not None
        if (has_equals and has_contains) or (not has_equals and not has_contains):
            raise ValueError("exactly one of equals or contains must be set")
        if has_contains and not isinstance(self.contains, str):
            raise ValueError("contains must be a string")

    def describe(self) -> str:
        """Return a human-readable diagnostic description.

        Returns:
            Description string naming the step, pointer, and matcher.
        """
        if self.equals is not None:
            return f"step {self.step} field '{self.pointer}' == {self.equals!r}"
        return f"step {self.step} field '{self.pointer}' contains {self.contains!r}"


@dataclass(frozen=True, slots=True)
class ObservationExpectation:
    """Assertion on an observe step's presence and dimensions."""

    step: int
    present: bool = True
    width: int | None = None
    height: int | None = None

    def __post_init__(self) -> None:
        """Validate step, presence flag, and optional dimensions."""
        if isinstance(self.step, bool) or not isinstance(self.step, int) or self.step < 1:
            raise ValueError("step must be an integer >= 1")
        if not isinstance(self.present, bool):
            raise ValueError("present must be a boolean")
        if self.width is not None and (
            isinstance(self.width, bool) or not isinstance(self.width, int) or self.width <= 0
        ):
            raise ValueError("width must be a positive integer or None")
        if self.height is not None and (
            isinstance(self.height, bool) or not isinstance(self.height, int) or self.height <= 0
        ):
            raise ValueError("height must be a positive integer or None")

    def describe(self) -> str:
        """Return a human-readable diagnostic description.

        Returns:
            Description string naming the step, presence, and size.
        """
        descriptions: list[str] = []
        descriptions.append("present" if self.present else "absent")
        if self.width is not None and self.height is not None:
            descriptions.append(f"size {self.width}x{self.height}")
        elif self.width is not None:
            descriptions.append(f"width {self.width}")
        elif self.height is not None:
            descriptions.append(f"height {self.height}")
        return f"step {self.step} observation {', '.join(descriptions)}"


@dataclass(frozen=True, slots=True)
class ExpectationSet:
    """Ordered collection of expectations validated against a RunPackage."""

    items: tuple[Expectation, ...] = ()

    def __post_init__(self) -> None:
        """Normalize items to a tuple and verify element types."""
        if isinstance(self.items, list):
            object.__setattr__(self, "items", tuple(self.items))
        for item in self.items:
            if not isinstance(
                item, (StepStatusExpectation, StructuredFieldExpectation, ObservationExpectation)
            ):
                raise TypeError("items must contain Expectation instances")

    def validate(self, pkg: RunPackage) -> None:
        """Validate expectations against a recorded run package in caller order.

        Args:
            pkg: Recorded run package to validate against.

        Raises:
            RunNotEligibleError: If the set holds no expectations (TT-151).
            ExpectationStepMissingError: On the first violation (TT-152).
        """
        if len(self.items) == 0:
            raise RunNotEligibleError(
                reason="empty_selection",
                hint="specify at least one expectation in the ExpectationSet",
            )
        total = len(pkg.steps)
        for expectation in self.items:
            if expectation.step < 1 or expectation.step > total:
                raise ExpectationStepMissingError(
                    reason="step_out_of_range",
                    step=expectation.step,
                    hint="verify expectation step index matches recorded run package",
                )
            target_step = pkg.steps[expectation.step - 1]
            if isinstance(expectation, StepStatusExpectation):
                continue
            if isinstance(expectation, StructuredFieldExpectation):
                if target_step.family != "instrument":
                    raise ExpectationStepMissingError(
                        reason="family_mismatch",
                        step=expectation.step,
                        hint="structured-field expectations can only target instrument operations",
                    )
                if target_step.value is None:
                    raise ExpectationStepMissingError(
                        reason="missing_result_payload",
                        step=expectation.step,
                        pointer=expectation.pointer,
                        hint="instrument step has no structured result payload recorded",
                    )
                try:
                    resolve_pointer(target_step.value, expectation.pointer)
                except KeyError:
                    raise ExpectationStepMissingError(
                        reason="pointer_unresolved",
                        step=expectation.step,
                        pointer=expectation.pointer,
                        hint="pointer could not be resolved in the recorded instrument result",
                    ) from None
                continue
            if isinstance(expectation, ObservationExpectation):
                if target_step.family != "observe":
                    raise ExpectationStepMissingError(
                        reason="family_mismatch",
                        step=expectation.step,
                        hint="observation expectations can only target observe operations",
                    )
                continue

"""Lifecycle value models for the data-driven contract matrix.

Frozen dataclasses (LifecycleRow, StepVerdict, LifecycleOutcome) plus the
canonical STEP_NAMES sequence and PASS/FAIL/ENVIRONMENT_LIMITED status
constants consumed by the run_lifecycle engine (ADR-901/902).
"""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 2: Created frozen LifecycleRow/StepVerdict/LifecycleOutcome models.

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

STATUS_PASS: str = "PASS"
STATUS_FAIL: str = "FAIL"
STATUS_ENVIRONMENT_LIMITED: str = "ENVIRONMENT_LIMITED"

STEP_NAMES: tuple[str, ...] = (
    "connect",
    "auth_reject",
    "list",
    "call_ok",
    "call_error",
    "disconnect",
    "reap",
)


@dataclass(frozen=True, slots=True)
class LifecycleRow:
    """Per-language lifecycle specification row.

    Attributes:
        language: Language identifier (e.g. 'python').
        fixture_dir: Workspace-relative directory holding the fixture.
        launch: Subprocess command tuple; must be non-empty.
        toolchain: Toolchain binary name checked via the probe.
        tools_expected: Expected tool names; must hold at least 2 entries.
        valid_call: Tuple of (tool name, args, expected result).
        invalid_call: Tuple of (tool name, invalid args).
        expected_error_code: Expected JSON-RPC error code for invalid_call.
        connect_timeout_s: Handshake timeout in seconds; must be positive.
        call_timeout_s: Tool-call timeout in seconds; must be positive.
        reap_timeout_s: Process-reap timeout in seconds; must be positive.
    """

    language: str
    fixture_dir: Path
    launch: tuple[str, ...]
    toolchain: str
    tools_expected: frozenset[str]
    valid_call: tuple[str, dict[str, Any], Any]
    invalid_call: tuple[str, dict[str, Any]]
    expected_error_code: int
    connect_timeout_s: float = 10.0
    call_timeout_s: float = 5.0
    reap_timeout_s: float = 5.0

    def __post_init__(self) -> None:
        """Validate domain invariants at construction time.

        Raises:
            ValueError: If launch is empty, tools_expected holds fewer
                than 2 tools, or any timeout is not positive.
        """
        if len(self.launch) == 0:
            raise ValueError("launch tuple must not be empty")
        if len(self.tools_expected) < 2:
            raise ValueError("tools_expected must contain at least 2 tools")
        if self.connect_timeout_s <= 0 or self.call_timeout_s <= 0 or self.reap_timeout_s <= 0:
            raise ValueError("timeouts must be positive numbers")


@dataclass(frozen=True, slots=True)
class StepVerdict:
    """Single lifecycle step outcome record.

    Attributes:
        name: Step name; must be a member of STEP_NAMES.
        ok: Whether the step succeeded.
        detail: Human-readable evidence or failure message.
        elapsed_s: Step wall-clock duration in seconds.
    """

    name: str
    ok: bool
    detail: str = ""
    elapsed_s: float = 0.0

    def __post_init__(self) -> None:
        """Validate the step name against the canonical sequence.

        Raises:
            ValueError: If name is not a member of STEP_NAMES.
        """
        if self.name not in STEP_NAMES:
            raise ValueError(f"unknown step name: {self.name!r}")

    def to_dict(self) -> dict[str, Any]:
        """Return a primitive dictionary representation.

        Returns:
            Dictionary with name, ok, detail, and elapsed_s keys.
        """
        return {
            "name": self.name,
            "ok": self.ok,
            "detail": self.detail,
            "elapsed_s": self.elapsed_s,
        }

    @staticmethod
    def from_dict(data: dict[str, Any]) -> StepVerdict:
        """Rebuild a StepVerdict from its dictionary representation.

        Args:
            data: Dictionary with name and ok keys; detail and elapsed_s
                default to "" and 0.0 when absent.

        Returns:
            Rebuilt StepVerdict instance.
        """
        return StepVerdict(
            name=data["name"],
            ok=data["ok"],
            detail=data.get("detail", ""),
            elapsed_s=data.get("elapsed_s", 0.0),
        )


@dataclass(frozen=True, slots=True)
class LifecycleOutcome:
    """Overall multi-step lifecycle outcome record.

    Attributes:
        language: Language under test.
        status: One of STATUS_PASS, STATUS_FAIL, STATUS_ENVIRONMENT_LIMITED.
        steps: Step verdicts; exactly 7 all-ok for PASS, empty for
            ENVIRONMENT_LIMITED. A list passed here is explicitly coerced
            to a tuple for frozen-dataclass ergonomics.
        reason: Diagnostic string explaining a non-PASS outcome.
    """

    language: str
    status: str
    steps: tuple[StepVerdict, ...] = ()
    reason: str = ""

    def __post_init__(self) -> None:
        """Enforce the PASS and ENVIRONMENT_LIMITED invariants.

        Raises:
            ValueError: If status is unknown, PASS lacks exactly 7 ok
                steps, or ENVIRONMENT_LIMITED carries any steps.
        """
        if self.status not in (STATUS_PASS, STATUS_FAIL, STATUS_ENVIRONMENT_LIMITED):
            raise ValueError(f"unknown status: {self.status!r}")
        if isinstance(self.steps, list):
            object.__setattr__(self, "steps", tuple(self.steps))
        if self.status == STATUS_PASS:
            if len(self.steps) != 7:
                raise ValueError("PASS requires exactly 7 step verdicts")
            for step in self.steps:
                if not step.ok:
                    raise ValueError("PASS requires all step verdicts to have ok=True")
        if self.status == STATUS_ENVIRONMENT_LIMITED and len(self.steps) > 0:
            raise ValueError("ENVIRONMENT_LIMITED must have zero step verdicts")

    def to_dict(self) -> dict[str, Any]:
        """Return a primitive dictionary representation.

        Returns:
            Dictionary with language, status, steps, and reason keys.
        """
        return {
            "language": self.language,
            "status": self.status,
            "steps": [step.to_dict() for step in self.steps],
            "reason": self.reason,
        }

    @staticmethod
    def from_dict(data: dict[str, Any]) -> LifecycleOutcome:
        """Rebuild a LifecycleOutcome from its dictionary representation.

        Args:
            data: Dictionary with language and status keys; steps defaults
                to [] and reason defaults to "" when absent.

        Returns:
            Rebuilt LifecycleOutcome instance.
        """
        raw_steps = data.get("steps", [])
        steps = tuple(StepVerdict.from_dict(entry) for entry in raw_steps)
        return LifecycleOutcome(
            language=data["language"],
            status=data["status"],
            steps=steps,
            reason=data.get("reason", ""),
        )

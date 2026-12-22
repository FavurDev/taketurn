"""Headless TDD unit and AST-scan tests for ``harness.package_recorder`` (Phase 8 Sprint 1 Task 3)."""

from __future__ import annotations

import ast
import contextlib
import io
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from harness.errors import HarnessError

DEMO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_RECORDER_PATH = DEMO_ROOT / "harness" / "package_recorder.py"


class _FakeTTError(Exception):
    """Fake TakeTurn error carrying a ``code`` attribute without importing ``taketurn``."""

    def __init__(self, message: str, *, code: str = "TT-145") -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class _FakeResult:
    """Minimal fake ``SequenceResult`` returned by ``_RecordingTurn.execute``."""

    run_id: str = "run_fake_0001"
    status: str = "completed"


@dataclass(frozen=True)
class _FakePackage:
    """Minimal fake ``RunPackage`` returned by ``_RecordingRuns.load``."""

    run_id: str = "run_fake_0001"
    status: str = "completed"
    package_path: str = ""


class _RecordingObserve:
    """Recording fake ``builder.observe`` namespace."""

    def __init__(self, turn: _RecordingTurn) -> None:
        self._turn = turn

    def screenshot(self, *, label: str | None = None) -> None:
        """Record a screenshot call with its label."""
        self._turn.call_log.append(("screenshot", label))


class _RecordingBuilder:
    """Recording fake ``InteractionBuilder``."""

    def __init__(self, turn: _RecordingTurn) -> None:
        self._turn = turn
        self.observe = _RecordingObserve(turn)

    def run(self) -> dict[str, str]:
        """Record ``builder.run()`` and return a dummy interaction token."""
        self._turn.call_log.append(("builder.run",))
        return {"interaction": "fake"}


class _RecordingRuns:
    """Recording fake ``turn.runs`` namespace."""

    def __init__(self, turn: _RecordingTurn) -> None:
        self._turn = turn

    def load(self, run_id: str) -> _FakePackage:
        """Record ``runs.load(run_id)`` and return the configured package or raise."""
        self._turn.call_log.append(("runs.load", run_id))
        if self._turn.load_error is not None:
            raise self._turn.load_error
        return self._turn.package


class _RecordingTurn:
    """Recording fake of the public TakeTurn facade with no ``taketurn`` import."""

    def __init__(
        self,
        *,
        result: _FakeResult | None = None,
        package: _FakePackage | None = None,
        config: Any = None,
    ) -> None:
        self.call_log: list[tuple[Any, ...]] = []
        self.execute_error: Exception | None = None
        self.load_error: Exception | None = None
        self.result = result or _FakeResult()
        self.package = package or _FakePackage()
        self.config = config
        self.runs = _RecordingRuns(self)

    def interact(self, session_id: str, **kwargs: Any) -> _RecordingBuilder:
        """Record ``turn.interact`` and return a recording builder."""
        self.call_log.append(("interact", session_id, sorted(kwargs.keys())))
        return _RecordingBuilder(self)

    def execute(self, interaction: Any) -> _FakeResult:
        """Record ``turn.execute`` and return the configured result or raise."""
        _ = interaction
        self.call_log.append(("execute",))
        if self.execute_error is not None:
            raise self.execute_error
        return self.result


def test_three_labels_record_one_interaction_and_resolve_run_id() -> None:
    """T1: Three labels record one interact, three screenshots in order, one execute, and one runs.load."""
    # Arrange
    from harness.package_recorder import record_observation_package

    turn = _RecordingTurn()
    labels = ["launched", "input-sent", "before-cleanup"]

    # Act
    recorded = record_observation_package(turn, "sid-1", labels)

    # Assert
    assert turn.call_log == [
        ("interact", "sid-1", []),
        ("screenshot", "launched"),
        ("screenshot", "input-sent"),
        ("screenshot", "before-cleanup"),
        ("builder.run",),
        ("execute",),
        ("runs.load", "run_fake_0001"),
    ]
    assert recorded.run_id == "run_fake_0001"
    assert recorded.labels == ("launched", "input-sent", "before-cleanup")
    assert recorded.status == "completed"


def test_empty_labels_raise_invalid_label() -> None:
    """T2: An empty label sequence raises HarnessError(reason='invalid_label') with no facade calls."""
    # Arrange
    from harness.package_recorder import record_observation_package

    turn = _RecordingTurn()

    # Act / Assert
    with pytest.raises(HarnessError) as exc_info:
        record_observation_package(turn, "sid-1", [])

    assert exc_info.value.reason == "invalid_label"
    assert turn.call_log == []


def test_blank_label_raises_invalid_label() -> None:
    """T3: A whitespace-only label raises HarnessError(reason='invalid_label') with no facade calls."""
    # Arrange
    from harness.package_recorder import record_observation_package

    turn = _RecordingTurn()

    # Act / Assert
    with pytest.raises(HarnessError) as exc_info:
        record_observation_package(turn, "sid-1", ["ok", "   "])

    assert exc_info.value.reason == "invalid_label"
    assert turn.call_log == []


def test_tt_error_from_execute_is_wrapped() -> None:
    """T4: A TT error from execute raises HarnessError(reason='package_record_failed') with tt_code and no retry."""
    # Arrange
    from harness.package_recorder import record_observation_package

    turn = _RecordingTurn()
    turn.execute_error = _FakeTTError("boom", code="TT-145")

    # Act / Assert
    with pytest.raises(HarnessError) as exc_info:
        record_observation_package(turn, "sid-1", ["launched", "final"])

    assert exc_info.value.reason == "package_record_failed"
    assert exc_info.value.tt_code == "TT-145"
    assert turn.call_log.count(("execute",)) == 1
    assert not any(entry[0] == "runs.load" for entry in turn.call_log)


def test_tt_error_from_load_is_wrapped() -> None:
    """T5: A TT error from runs.load raises HarnessError(reason='package_record_failed') with tt_code."""
    # Arrange
    from harness.package_recorder import record_observation_package

    turn = _RecordingTurn()
    turn.load_error = _FakeTTError("missing", code="TT-145")

    # Act / Assert
    with pytest.raises(HarnessError) as exc_info:
        record_observation_package(turn, "sid-1", ["launched"])

    assert exc_info.value.reason == "package_record_failed"
    assert exc_info.value.tt_code == "TT-145"
    assert turn.call_log.count(("execute",)) == 1


def test_package_recorded_line() -> None:
    """T6: Emits exactly one ``PACKAGE_RECORDED RUN_ID=<id> LABELS=<k>`` line to stdout."""
    # Arrange
    from harness.package_recorder import record_observation_package

    turn = _RecordingTurn()
    buf = io.StringIO()

    # Act
    with contextlib.redirect_stdout(buf):
        record_observation_package(turn, "sid-1", ["a", "b", "c"])

    # Assert
    lines = [line.strip() for line in buf.getvalue().splitlines() if line.strip()]
    assert lines == ["PACKAGE_RECORDED RUN_ID=run_fake_0001 LABELS=3"]


def test_between_hook_interleaves() -> None:
    """T7: ``between`` callbacks interleave in order after each preceding screenshot."""
    # Arrange
    from harness.package_recorder import record_observation_package

    turn = _RecordingTurn()
    between = [
        lambda _b: turn.call_log.append(("between", 0)),
        lambda _b: turn.call_log.append(("between", 1)),
    ]

    # Act
    record_observation_package(turn, "sid-1", ["a", "b", "c"], between=between)

    # Assert
    assert turn.call_log == [
        ("interact", "sid-1", []),
        ("screenshot", "a"),
        ("between", 0),
        ("screenshot", "b"),
        ("between", 1),
        ("screenshot", "c"),
        ("builder.run",),
        ("execute",),
        ("runs.load", "run_fake_0001"),
    ]


def test_between_length_mismatch_raises_invalid_arguments() -> None:
    """T8: ``between`` with wrong length raises HarnessError(reason='invalid_arguments') with no facade calls."""
    # Arrange
    from harness.package_recorder import record_observation_package

    turn = _RecordingTurn()

    # Act / Assert
    with pytest.raises(HarnessError) as exc_info:
        record_observation_package(turn, "sid-1", ["a", "b", "c"], between=[lambda _b: None])

    assert exc_info.value.reason == "invalid_arguments"
    assert turn.call_log == []


def test_package_recorder_imports_are_public_only() -> None:
    """T9: AST import scan verifies package_recorder.py imports only stdlib or harness modules."""
    # Arrange
    assert PACKAGE_RECORDER_PATH.is_file(), f"Missing {PACKAGE_RECORDER_PATH}"
    source = PACKAGE_RECORDER_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(PACKAGE_RECORDER_PATH))

    # Act
    imported_modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_modules.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            imported_modules.append(node.module or "")

    # Assert
    allowed_roots = sys.stdlib_module_names | {"__future__", "harness"}
    for mod in imported_modules:
        assert mod != "taketurn" and not mod.startswith(
            "taketurn."
        ), f"Forbidden taketurn import: {mod}"
        assert mod != "scripts" and not mod.startswith(
            "scripts."
        ), f"Forbidden scripts import: {mod}"
        assert mod != "tests" and not mod.startswith("tests."), f"Forbidden tests import: {mod}"
        top_level = mod.split(".", 1)[0]
        assert top_level in allowed_roots, f"Unexpected non-stdlib/non-harness import: {mod}"


def test_harness_error_tt_code_default() -> None:
    """T10: HarnessError supports optional tt_code defaulting to None."""
    # Arrange / Act
    default_err = HarnessError("m", reason="r")
    coded_err = HarnessError("m", reason="r", tt_code="TT-145")

    # Assert
    assert default_err.reason == "r"
    assert default_err.tt_code is None
    assert coded_err.reason == "r"
    assert coded_err.tt_code == "TT-145"

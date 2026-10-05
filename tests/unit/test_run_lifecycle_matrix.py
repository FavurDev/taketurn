"""Regression tests for the lifecycle-matrix demo runner (Task 10).

Green-phase suite covering stdout shape, verdict vocabulary, and exit-code
semantics with an injected fake matrix.
 Headless, deterministic, no fixtures, no subprocesses, no nested pytest.
"""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 10: Created lifecycle-matrix runner regression tests.
from __future__ import annotations

import io

import pytest

import tools.run_lifecycle_matrix as runner
from taketurn.regression.lifecycle_models import LifecycleOutcome, StepVerdict
from tools.run_lifecycle_matrix import (
    evaluate_matrix_verdicts,
    format_all_summaries,
    format_row_summary,
    main,
    probe_toolchain,
    run_lifecycle_matrix,
)

assert run_lifecycle_matrix is not None

LANGS = ["csharp", "cpp", "python", "typescript", "java", "go", "rust"]


def _ok_steps() -> tuple[StepVerdict, ...]:
    names = ["connect", "auth_reject", "list", "call_ok", "call_error", "disconnect", "reap"]
    return tuple(StepVerdict(name=n, ok=True, detail="ok") for n in names)


def _pass_outcome(lang: str) -> LifecycleOutcome:
    return LifecycleOutcome(language=lang, status="PASS", steps=_ok_steps(), reason="ok")


def test_probe_toolchain_recognizes_python_and_probes_path() -> None:
    # Arrange
    # Act
    result_python = probe_toolchain("python")
    result_missing = probe_toolchain("definitely_not_installed_bin_xyz")
    # Assert
    assert result_python is True
    assert result_missing is False


def test_format_row_summary_pass() -> None:
    # Arrange
    outcome = LifecycleOutcome(language="python", status="PASS", steps=_ok_steps(), reason="ok")
    # Act
    line = format_row_summary(outcome)
    # Assert
    assert line == "python: PASS - ok"


def test_format_row_summary_environment_limited() -> None:
    # Arrange
    outcome = LifecycleOutcome(
        language="rust", status="ENVIRONMENT_LIMITED", steps=(), reason="toolchain 'cargo' not found"
    )
    # Act
    line = format_row_summary(outcome)
    # Assert
    assert line == "rust: ENVIRONMENT_LIMITED - toolchain 'cargo' not found"


def test_format_row_summary_fail() -> None:
    # Arrange
    step_fail = StepVerdict(name="call_error", ok=False, detail="received 200 instead of -32602")
    outcome = LifecycleOutcome(
        language="csharp", status="FAIL", steps=(step_fail,), reason="lifecycle step call_error failed"
    )
    # Act
    line = format_row_summary(outcome)
    # Assert
    assert line == "csharp: FAIL - lifecycle step call_error failed"


def test_format_all_summaries_emits_seven_lines() -> None:
    # Arrange
    outcomes = [_pass_outcome(lang) for lang in LANGS]
    # Act
    lines = format_all_summaries(outcomes)
    # Assert
    assert len(lines) == 7
    for lang, line in zip(LANGS, lines):
        assert line.startswith(lang + ":")


def test_evaluate_matrix_verdicts_all_pass_gives_zero() -> None:
    # Arrange
    outcomes = [_pass_outcome(lang) for lang in LANGS]
    # Act
    exit_code, failure_messages = evaluate_matrix_verdicts(outcomes)
    # Assert
    assert exit_code == 0
    assert failure_messages == []


def test_evaluate_matrix_verdicts_environment_limited_is_honest_zero() -> None:
    # Arrange
    outcomes = [
        _pass_outcome("python"),
        _pass_outcome("csharp"),
        LifecycleOutcome(language="cpp", status="ENVIRONMENT_LIMITED", steps=(), reason="absent"),
        LifecycleOutcome(language="typescript", status="ENVIRONMENT_LIMITED", steps=(), reason="absent"),
        LifecycleOutcome(language="java", status="ENVIRONMENT_LIMITED", steps=(), reason="absent"),
        LifecycleOutcome(language="go", status="ENVIRONMENT_LIMITED", steps=(), reason="absent"),
        LifecycleOutcome(language="rust", status="ENVIRONMENT_LIMITED", steps=(), reason="absent"),
    ]
    # Act
    exit_code, failure_messages = evaluate_matrix_verdicts(outcomes)
    # Assert
    assert exit_code == 0
    assert failure_messages == []


def test_evaluate_matrix_verdicts_injected_fail_gives_nonzero() -> None:
    # Arrange
    outcomes = [_pass_outcome(lang) for lang in LANGS[:6]]
    fail_step = StepVerdict(name="connect", ok=False, detail="refused")
    outcomes.append(LifecycleOutcome(language="go", status="FAIL", steps=(fail_step,), reason="boom"))
    # Act
    exit_code, failure_messages = evaluate_matrix_verdicts(outcomes)
    # Assert
    assert exit_code == 1
    assert len(failure_messages) == 1
    assert "Row 'go' failed" in failure_messages[0]


def test_main_cli_success_stdout_and_exit_code(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    mock_outcomes = [_pass_outcome(lang) for lang in LANGS]
    monkeypatch.setattr(runner, "run_lifecycle_matrix", lambda **kw: mock_outcomes)
    stdout_capture = io.StringIO()
    stderr_capture = io.StringIO()
    # Act
    exit_code = main(argv=[], stdout=stdout_capture, stderr=stderr_capture)
    # Assert
    assert exit_code == 0
    assert len(stdout_capture.getvalue().strip().splitlines()) == 7
    assert stderr_capture.getvalue() == ""


def test_main_cli_injected_fail_names_failed_row_on_stderr(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    mock_outcomes = [_pass_outcome(lang) for lang in LANGS[:6]]
    fail_step = StepVerdict(name="connect", ok=False, detail="refused")
    mock_outcomes.append(LifecycleOutcome(language="rust", status="FAIL", steps=(fail_step,), reason="boom"))
    monkeypatch.setattr(runner, "run_lifecycle_matrix", lambda **kw: mock_outcomes)
    stdout_capture = io.StringIO()
    stderr_capture = io.StringIO()
    # Act
    exit_code = main(argv=[], stdout=stdout_capture, stderr=stderr_capture)
    # Assert
    assert exit_code == 1
    stdout_lines = stdout_capture.getvalue().strip().splitlines()
    assert len(stdout_lines) == 7
    assert "rust: FAIL" in stdout_lines[6]
    assert "rust" in stderr_capture.getvalue()
    assert "FAIL:" in stderr_capture.getvalue()


def test_verdict_vocabulary_enforcement() -> None:
    # Arrange
    outcomes = [
        _pass_outcome("python"),
        LifecycleOutcome(language="rust", status="ENVIRONMENT_LIMITED", steps=(), reason="absent"),
        LifecycleOutcome(
            language="go",
            status="FAIL",
            steps=(StepVerdict(name="connect", ok=False, detail="x"),),
            reason="boom",
        ),
    ]
    # Act
    summaries = [format_row_summary(o) for o in outcomes]
    # Assert
    assert any(": PASS -" in s for s in summaries)
    assert any(": ENVIRONMENT_LIMITED -" in s for s in summaries)
    assert any(": FAIL -" in s for s in summaries)

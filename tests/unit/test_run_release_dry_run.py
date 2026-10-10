"""Red-phase unit suite for the release dry-run Demo Carrier (Phase 10 Sprint 3 Task 8).

Covers pseudocode TEST 1..9: verdict-line formatting, exit-code evaluation,
stage orchestration order, prerequisite abort, CLI stdout verdicts, and the
honest ENVIRONMENT_LIMITED publish invariant — all via dependency-injected
fakes with zero child processes.
"""

# CHANGELOG:
# - Phase 10 Sprint 3 remediation cycle 1 (commit 6755879): ruff-format only, no behavior change.

from __future__ import annotations

import io
from collections.abc import Callable
from pathlib import Path

from taketurn.release_integrity import CheckStatus
from tools.run_release_dry_run import (
    StageOutcome,
    evaluate_dry_run_verdicts,
    format_stage_summary,
    main,
    run_release_dry_run,
    run_stage_publish,
)


def test_format_stage_summary_pass() -> None:
    # Arrange
    outcome = StageOutcome(
        name="build", status=CheckStatus.PASS, detail="built 1 wheel and 1 sdist", evidence={}
    )
    # Act
    line = format_stage_summary(outcome)
    # Assert
    assert line == "build: PASS - built 1 wheel and 1 sdist"


def test_format_stage_summary_environment_limited() -> None:
    # Arrange
    outcome = StageOutcome(
        name="publish",
        status=CheckStatus.ENVIRONMENT_LIMITED,
        detail="operator-blocked per C-3",
        evidence={},
    )
    # Act
    line = format_stage_summary(outcome)
    # Assert
    assert line == "publish: ENVIRONMENT_LIMITED - operator-blocked per C-3"


def test_format_stage_summary_fail() -> None:
    # Arrange
    outcome = StageOutcome(
        name="integrity-check", status=CheckStatus.FAIL, detail="version mismatch", evidence={}
    )
    # Act
    line = format_stage_summary(outcome)
    # Assert
    assert line == "integrity-check: FAIL - version mismatch"


def test_evaluate_dry_run_verdicts_all_pass_gives_zero() -> None:
    # Arrange
    outcomes = [
        StageOutcome(name="build", status=CheckStatus.PASS, detail="ok", evidence={}),
        StageOutcome(name="integrity-check", status=CheckStatus.PASS, detail="ok", evidence={}),
        StageOutcome(name="twine-check", status=CheckStatus.PASS, detail="ok", evidence={}),
        StageOutcome(name="clean-venv-install", status=CheckStatus.PASS, detail="ok", evidence={}),
        StageOutcome(
            name="publish", status=CheckStatus.ENVIRONMENT_LIMITED, detail="blocked", evidence={}
        ),
    ]
    # Act
    exit_code, failures = evaluate_dry_run_verdicts(outcomes)
    # Assert
    assert exit_code == 0
    assert failures == []


def test_evaluate_dry_run_verdicts_any_fail_gives_nonzero() -> None:
    # Arrange
    outcomes = [
        StageOutcome(name="build", status=CheckStatus.PASS, detail="ok", evidence={}),
        StageOutcome(
            name="integrity-check", status=CheckStatus.FAIL, detail="version drift", evidence={}
        ),
        StageOutcome(
            name="publish", status=CheckStatus.ENVIRONMENT_LIMITED, detail="blocked", evidence={}
        ),
    ]
    # Act
    exit_code, failures = evaluate_dry_run_verdicts(outcomes)
    # Assert
    assert exit_code == 1
    assert len(failures) == 1
    assert "integrity-check" in failures[0]


def test_run_release_dry_run_orchestrates_all_stages_in_order() -> None:
    # Arrange
    execution_order: list[str] = []

    def _record(name: str, status: CheckStatus, detail: str) -> StageOutcome:
        execution_order.append(name)
        return StageOutcome(name, status, detail, {})

    fake_runners: dict[str, Callable[[], StageOutcome]] = {
        "build": lambda: _record("build", CheckStatus.PASS, "ok"),
        "integrity-check": lambda: _record("integrity-check", CheckStatus.PASS, "ok"),
        "twine-check": lambda: _record("twine-check", CheckStatus.PASS, "ok"),
        "clean-venv-install": lambda: _record("clean-venv-install", CheckStatus.PASS, "ok"),
        "publish": lambda: _record("publish", CheckStatus.ENVIRONMENT_LIMITED, "blocked"),
    }
    # Act
    outcomes = run_release_dry_run(
        repo_root=Path("."),
        tag="v0.0.1",
        chain=["build", "integrity-check", "tag", "dry-run-publish"],
        stage_runners=fake_runners,
    )
    # Assert
    assert execution_order == [
        "build",
        "integrity-check",
        "twine-check",
        "clean-venv-install",
        "publish",
    ]
    assert len(outcomes) == 5
    assert [o.name for o in outcomes] == execution_order


def test_run_release_dry_run_aborts_on_prerequisite_fail() -> None:
    # Arrange
    execution_order: list[str] = []

    def _record(name: str, status: CheckStatus, detail: str) -> StageOutcome:
        execution_order.append(name)
        return StageOutcome(name, status, detail, {})

    fake_runners: dict[str, Callable[[], StageOutcome]] = {
        "build": lambda: _record("build", CheckStatus.FAIL, "build failed"),
        "integrity-check": lambda: _record("integrity-check", CheckStatus.PASS, "ok"),
        "twine-check": lambda: _record("twine-check", CheckStatus.PASS, "ok"),
        "clean-venv-install": lambda: _record("clean-venv-install", CheckStatus.PASS, "ok"),
        "publish": lambda: _record("publish", CheckStatus.ENVIRONMENT_LIMITED, "blocked"),
    }
    # Act
    outcomes = run_release_dry_run(
        repo_root=Path("."), tag="v0.0.1", chain=[], stage_runners=fake_runners
    )
    # Assert
    assert execution_order == ["build"]
    assert len(outcomes) == 1
    assert outcomes[0].status == CheckStatus.FAIL


def test_main_cli_stdout_verdict_lines_and_exit_code() -> None:
    # Arrange
    stdout_buffer = io.StringIO()
    stderr_buffer = io.StringIO()
    fake_runners = {
        "build": lambda: StageOutcome("build", CheckStatus.PASS, "built 1 wheel and 1 sdist", {}),
        "integrity-check": lambda: StageOutcome(
            "integrity-check", CheckStatus.PASS, "versions agree", {}
        ),
        "twine-check": lambda: StageOutcome(
            "twine-check", CheckStatus.PASS, "twine check passed", {}
        ),
        "clean-venv-install": lambda: StageOutcome(
            "clean-venv-install", CheckStatus.PASS, "wheel imported", {}
        ),
        "publish": lambda: StageOutcome(
            "publish", CheckStatus.ENVIRONMENT_LIMITED, "operator-blocked per C-3", {}
        ),
    }
    # Act
    exit_code = main(
        argv=["--tag", "v0.0.1"],
        stdout=stdout_buffer,
        stderr=stderr_buffer,
        stage_runners=fake_runners,
    )
    # Assert
    assert exit_code == 0
    assert stderr_buffer.getvalue() == ""
    stdout_lines = stdout_buffer.getvalue().strip().splitlines()
    assert len(stdout_lines) == 5
    assert stdout_lines[0] == "build: PASS - built 1 wheel and 1 sdist"
    assert stdout_lines[1] == "integrity-check: PASS - versions agree"
    assert stdout_lines[2] == "twine-check: PASS - twine check passed"
    assert stdout_lines[3] == "clean-venv-install: PASS - wheel imported"
    assert stdout_lines[4] == "publish: ENVIRONMENT_LIMITED - operator-blocked per C-3"


def test_publish_stage_honestly_reports_environment_limited() -> None:
    # Arrange
    publish_runner = run_stage_publish
    # Act
    outcome = publish_runner()
    # Assert
    assert outcome.status == CheckStatus.ENVIRONMENT_LIMITED
    assert outcome.evidence["constraint"] == "C-3"
    assert outcome.evidence["concern_ref"] == "642e03f9"
    assert "operator-blocked" in outcome.detail


def test_yank_dry_run_flag_outputs_rollback() -> None:
    # Arrange
    stdout_buffer = io.StringIO()
    stderr_buffer = io.StringIO()
    # Act
    exit_code = main(
        argv=["--yank-dry-run", "--tag", "v0.0.1"],
        stdout=stdout_buffer,
        stderr=stderr_buffer,
    )
    # Assert
    assert exit_code == 0
    out = stdout_buffer.getvalue()
    assert "yank" in out.lower()
    assert "pip install taketurn==" in out

"""Regression tests for the lifecycle-matrix demo runner (Task 10).

Green-phase suite covering stdout shape, verdict vocabulary, and exit-code
semantics with an injected fake matrix.
 Headless, deterministic, no fixtures, no subprocesses, no nested pytest.
"""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 10: Created lifecycle-matrix runner regression tests.
from __future__ import annotations

import io
import subprocess
import sys
from pathlib import Path

import pytest

# mypy: disable-error-code="attr-defined,call-arg"
# Green-phase: runner symbols (CheckOutcome, format_check_summary,
# run_guidance_docs_check, evaluate_all_verdicts, injectable main kwargs)
# exist; suite asserts stdout shape, exit codes, and verdict vocabulary.

import tools.run_lifecycle_matrix as runner
from taketurn.instrument.models import ToolResult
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

RUNNER_GATE_FILES = ("tools/run_lifecycle_matrix.py", "tests/contract/lifecycle_harness.py")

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
        language="rust",
        status="ENVIRONMENT_LIMITED",
        steps=(),
        reason="toolchain 'cargo' not found",
    )
    # Act
    line = format_row_summary(outcome)
    # Assert
    assert line == "rust: ENVIRONMENT_LIMITED - toolchain 'cargo' not found"


def test_format_row_summary_fail() -> None:
    # Arrange
    step_fail = StepVerdict(name="call_error", ok=False, detail="received 200 instead of -32602")
    outcome = LifecycleOutcome(
        language="csharp",
        status="FAIL",
        steps=(step_fail,),
        reason="lifecycle step call_error failed",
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
        LifecycleOutcome(
            language="typescript", status="ENVIRONMENT_LIMITED", steps=(), reason="absent"
        ),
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
    outcomes.append(
        LifecycleOutcome(language="go", status="FAIL", steps=(fail_step,), reason="boom")
    )
    # Act
    exit_code, failure_messages = evaluate_matrix_verdicts(outcomes)
    # Assert
    assert exit_code == 1
    assert len(failure_messages) == 1
    assert "Row 'go' failed" in failure_messages[0]


def test_main_cli_success_stdout_and_exit_code(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    from tools.run_lifecycle_matrix import CheckOutcome

    mock_outcomes = [_pass_outcome(lang) for lang in LANGS]
    monkeypatch.setattr(runner, "run_lifecycle_matrix", lambda **kw: mock_outcomes)
    monkeypatch.setattr(
        runner,
        "run_guidance_docs_check",
        lambda root=None: CheckOutcome(name="guidance_docs", status="PASS"),
    )
    monkeypatch.setattr(
        runner,
        "run_profile_optionality_check",
        lambda *a, **kw: CheckOutcome(name="profile_optionality", status="PASS"),
    )
    stdout_capture = io.StringIO()
    stderr_capture = io.StringIO()
    # Act
    exit_code = main(argv=[], stdout=stdout_capture, stderr=stderr_capture)
    # Assert
    assert exit_code == 0
    assert len(stdout_capture.getvalue().strip().splitlines()) == 9
    assert stderr_capture.getvalue() == ""


def test_main_cli_injected_fail_names_failed_row_on_stderr(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    mock_outcomes = [_pass_outcome(lang) for lang in LANGS[:6]]
    fail_step = StepVerdict(name="connect", ok=False, detail="refused")
    mock_outcomes.append(
        LifecycleOutcome(language="rust", status="FAIL", steps=(fail_step,), reason="boom")
    )
    from tools.run_lifecycle_matrix import CheckOutcome as _CO

    monkeypatch.setattr(runner, "run_lifecycle_matrix", lambda **kw: mock_outcomes)
    monkeypatch.setattr(
        runner,
        "run_guidance_docs_check",
        lambda root=None: _CO(name="guidance_docs", status="PASS"),
    )
    monkeypatch.setattr(
        runner,
        "run_profile_optionality_check",
        lambda *a, **kw: _CO(name="profile_optionality", status="PASS"),
    )
    stdout_capture = io.StringIO()
    stderr_capture = io.StringIO()
    # Act
    exit_code = main(argv=[], stdout=stdout_capture, stderr=stderr_capture)
    # Assert
    assert exit_code == 1
    stdout_lines = stdout_capture.getvalue().strip().splitlines()
    assert len(stdout_lines) == 9
    assert "rust: FAIL" in stdout_lines[6]
    assert "rust" in stderr_capture.getvalue()
    assert "FAIL:" in stderr_capture.getvalue()


def _seven_pass_outcomes() -> list[LifecycleOutcome]:
    """Build seven PASS lifecycle outcomes, one per language."""
    return [_pass_outcome(lang) for lang in LANGS]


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


def test_format_check_summary_all_statuses() -> None:
    # Arrange
    from tools.run_lifecycle_matrix import CheckOutcome, format_check_summary

    ok = CheckOutcome(name="guidance_docs", status="PASS", reason=None)
    skip = CheckOutcome(
        name="profile_optionality",
        status="SKIP",
        reason="Python fixture lacks requested capability (-32601 Tool not found)",
    )
    fail = CheckOutcome(name="guidance_docs", status="FAIL", reason="baseline-profile.md missing")
    # Act
    ok_line = format_check_summary(ok)
    skip_line = format_check_summary(skip)
    fail_line = format_check_summary(fail)
    # Assert
    assert ok_line == "guidance_docs=PASS"
    assert (
        skip_line
        == "profile_optionality=SKIP - Python fixture lacks requested capability (-32601 Tool not found)"
    )
    assert fail_line == "guidance_docs=FAIL - baseline-profile.md missing"


def test_run_guidance_docs_check_success() -> None:
    # Arrange
    from tools.run_lifecycle_matrix import run_guidance_docs_check

    repo_root = Path(__file__).resolve().parents[2]
    # Act
    outcome = run_guidance_docs_check(repo_root)
    # Assert
    assert outcome.name == "guidance_docs"
    assert outcome.status == "PASS"
    assert outcome.reason is None


def test_run_guidance_docs_check_failure(tmp_path: Path) -> None:
    # Arrange
    from tools.run_lifecycle_matrix import run_guidance_docs_check

    root = tmp_path
    # Act
    outcome = run_guidance_docs_check(root)
    # Assert
    assert outcome.name == "guidance_docs"
    assert outcome.status == "FAIL"
    assert outcome.reason is not None and "authoring-guide.md missing" in outcome.reason


def test_evaluate_all_verdicts_all_pass_gives_zero() -> None:
    # Arrange
    from tools.run_lifecycle_matrix import CheckOutcome, evaluate_all_verdicts

    matrix = _seven_pass_outcomes()
    checks = [
        CheckOutcome(name="guidance_docs", status="PASS", reason=None),
        CheckOutcome(name="profile_optionality", status="PASS", reason=None),
    ]
    # Act
    exit_code, failure_messages = evaluate_all_verdicts(matrix, checks)
    # Assert
    assert exit_code == 0
    assert failure_messages == []


def test_evaluate_all_verdicts_skip_gives_zero() -> None:
    # Arrange
    from tools.run_lifecycle_matrix import CheckOutcome, evaluate_all_verdicts

    matrix = _seven_pass_outcomes()
    checks = [
        CheckOutcome(name="guidance_docs", status="PASS", reason=None),
        CheckOutcome(
            name="profile_optionality",
            status="SKIP",
            reason="Python fixture lacks requested capability (-32601 Tool not found)",
        ),
    ]
    # Act
    exit_code, failure_messages = evaluate_all_verdicts(matrix, checks)
    # Assert
    assert exit_code == 0
    assert failure_messages == []


def test_evaluate_all_verdicts_guidance_fail_gives_nonzero() -> None:
    # Arrange
    from tools.run_lifecycle_matrix import CheckOutcome, evaluate_all_verdicts

    matrix = _seven_pass_outcomes()
    checks = [
        CheckOutcome(name="guidance_docs", status="FAIL", reason="unresolved citations"),
        CheckOutcome(name="profile_optionality", status="PASS", reason=None),
    ]
    # Act
    exit_code, failure_messages = evaluate_all_verdicts(matrix, checks)
    # Assert
    assert exit_code == 1
    assert len(failure_messages) == 1
    assert "guidance_docs" in failure_messages[0]


def test_evaluate_all_verdicts_optionality_fail_gives_nonzero() -> None:
    # Arrange
    from tools.run_lifecycle_matrix import CheckOutcome, evaluate_all_verdicts

    matrix = _seven_pass_outcomes()
    checks = [
        CheckOutcome(name="guidance_docs", status="PASS", reason=None),
        CheckOutcome(
            name="profile_optionality", status="FAIL", reason="unexpected tools: {'echo'}"
        ),
    ]
    # Act
    exit_code, failure_messages = evaluate_all_verdicts(matrix, checks)
    # Assert
    assert exit_code == 1
    assert len(failure_messages) == 1
    assert "profile_optionality" in failure_messages[0]


def test_main_cli_nine_line_stdout_shape() -> None:
    # Arrange
    from tools.run_lifecycle_matrix import CheckOutcome

    matrix = _seven_pass_outcomes()
    docs = CheckOutcome(name="guidance_docs", status="PASS", reason=None)
    opt = CheckOutcome(name="profile_optionality", status="PASS", reason=None)
    stdout_capture = io.StringIO()
    stderr_capture = io.StringIO()
    # Act
    exit_code = main(
        argv=[],
        stdout=stdout_capture,
        stderr=stderr_capture,
        matrix_runner=lambda **kw: matrix,
        guidance_checker=lambda root: docs,
        optionality_checker=lambda root: opt,
    )
    # Assert
    assert exit_code == 0
    assert stderr_capture.getvalue() == ""
    lines = stdout_capture.getvalue().strip().splitlines()
    assert len(lines) == 9
    assert lines[7] == "guidance_docs=PASS"
    assert lines[8] == "profile_optionality=PASS"


def test_main_cli_skip_path_exits_zero() -> None:
    # Arrange
    from tools.run_lifecycle_matrix import CheckOutcome

    matrix = _seven_pass_outcomes()
    docs = CheckOutcome(name="guidance_docs", status="PASS", reason=None)
    opt = CheckOutcome(
        name="profile_optionality",
        status="SKIP",
        reason="Python fixture lacks requested capability (-32601 Tool not found)",
    )
    stdout_capture = io.StringIO()
    stderr_capture = io.StringIO()
    # Act
    exit_code = main(
        argv=[],
        stdout=stdout_capture,
        stderr=stderr_capture,
        matrix_runner=lambda **kw: matrix,
        guidance_checker=lambda root: docs,
        optionality_checker=lambda root: opt,
    )
    # Assert
    assert exit_code == 0
    lines = stdout_capture.getvalue().strip().splitlines()
    assert len(lines) == 9
    assert lines[8].startswith("profile_optionality=SKIP - ")


def test_main_cli_injected_fail_names_check_on_stderr() -> None:
    # Arrange
    from tools.run_lifecycle_matrix import CheckOutcome

    matrix = _seven_pass_outcomes()
    docs = CheckOutcome(name="guidance_docs", status="FAIL", reason="broken doc")
    opt = CheckOutcome(name="profile_optionality", status="PASS", reason=None)
    stdout_capture = io.StringIO()
    stderr_capture = io.StringIO()
    # Act
    exit_code = main(
        argv=[],
        stdout=stdout_capture,
        stderr=stderr_capture,
        matrix_runner=lambda **kw: matrix,
        guidance_checker=lambda root: docs,
        optionality_checker=lambda root: opt,
    )
    # Assert
    assert exit_code == 1
    lines = stdout_capture.getvalue().strip().splitlines()
    assert len(lines) == 9
    assert lines[7] == "guidance_docs=FAIL - broken doc"
    assert (
        "FAIL: Verification runner reported errors in one or more checks:"
        in stderr_capture.getvalue()
    )
    assert "guidance_docs" in stderr_capture.getvalue()


def test_td_608_gate_scope_includes_harness(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    captured_commands: list[list[str]] = []

    def _fake_run(cmd: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert isinstance(cmd, list)
        captured_commands.append(list(cmd))
        _ = kwargs
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", _fake_run)
    # Act
    test_runner_lint_and_typing_cleanliness()
    # Assert
    assert len(captured_commands) == 2
    mypy_cmd = next(c for c in captured_commands if "mypy" in c)
    ruff_cmd = next(c for c in captured_commands if "ruff" in c)
    assert "tools/run_lifecycle_matrix.py" in mypy_cmd
    assert "tests/contract/lifecycle_harness.py" in mypy_cmd
    assert "tools/run_lifecycle_matrix.py" in ruff_cmd
    assert "tests/contract/lifecycle_harness.py" in ruff_cmd


def test_runner_lint_and_typing_cleanliness() -> None:
    # Arrange
    repo_root = Path(__file__).resolve().parents[2]
    # Act
    mypy = subprocess.run(
        [sys.executable, "-m", "mypy", "--strict", *RUNNER_GATE_FILES],
        capture_output=True,
        text=True,
        cwd=str(repo_root),
        check=False,
    )
    ruff = subprocess.run(
        [sys.executable, "-m", "ruff", "check", *RUNNER_GATE_FILES],
        capture_output=True,
        text=True,
        cwd=str(repo_root),
        check=False,
    )
    # Assert
    assert mypy.returncode == 0, mypy.stdout + mypy.stderr
    assert ruff.returncode == 0, ruff.stdout + ruff.stderr


class _CodeError(Exception):
    """Exception double carrying an integer JSON-RPC code attribute."""

    def __init__(self, message: str, code: int) -> None:
        super().__init__(message)
        self.code = code


class _FakeFuture:
    """Minimal future double exposing result(timeout)."""

    def __init__(self, value: object = None, error: BaseException | None = None) -> None:
        self._value = value
        self._error = error

    def result(self, timeout: float | None = None) -> object:
        _ = timeout
        if self._error is not None:
            raise self._error
        return self._value


class _FakeEndpoint:
    """Endpoint double exposing url and reveal_token."""

    def __init__(self) -> None:
        self.url = "ws://127.0.0.1:1/ttic/v1"

    def reveal_token(self) -> str:
        return "token"


class _FakeService:
    """Service double; behaviour driven by scripted futures."""

    def __init__(self, futures: list[_FakeFuture]) -> None:
        self._futures = futures

    def ttic_endpoint(self, session_id: str) -> _FakeEndpoint:
        _ = session_id
        return _FakeEndpoint()

    def __getattr__(self, name: str) -> object:
        # Runner builds coroutines (await_ttic/list_tools/call/detach) before
        # submitting them to run_coroutine_threadsafe; the fake submit ignores
        # its args and replays scripted futures, so any placeholder will do.
        _ = name

        def _placeholder(*args: object, **kwargs: object) -> object:
            _ = (args, kwargs)
            return object()

        return _placeholder


class _FakeEnv:
    """LiveTticEnvironment double yielding a fake service triple."""

    def __init__(self, service: _FakeService) -> None:
        self._service = service

    def __enter__(self) -> tuple[_FakeService, str, object]:
        return (self._service, "ws://127.0.0.1:1/ttic/v1", object())

    def __exit__(self, *args: object) -> None:
        _ = args


class _FakeThread:
    """Thread double that runs its target synchronously on start."""

    def __init__(self, target: object = None, args: object = (), daemon: object = None) -> None:
        assert callable(target)
        self._target = target

    def start(self) -> None:
        self._target()

    def join(self, timeout: float | None = None) -> None:
        _ = timeout


def _patch_optionality_harness(
    monkeypatch: pytest.MonkeyPatch,
    futures: list[_FakeFuture],
    returncode: int = 0,
) -> _FakeService:
    # Arrange helper (not a test): inject fake env, futures, launcher, thread.
    import tests.contract.launcher as launcher_module

    service = _FakeService(futures)
    monkeypatch.setattr(runner, "LiveTticEnvironment", lambda: _FakeEnv(service))
    script = list(futures)

    def _fake_submit(*args: object, **kwargs: object) -> _FakeFuture:
        _ = (args, kwargs)
        return script.pop(0)

    monkeypatch.setattr(runner.asyncio, "run_coroutine_threadsafe", _fake_submit)

    class _Completed:
        def __init__(self, code: int) -> None:
            self.returncode = code

    class _FakeLauncher:
        def __init__(self, *args: object, **kwargs: object) -> None:
            _ = (args, kwargs)

        def launch_and_reap(self, *args: object, **kwargs: object) -> _Completed:
            _ = (args, kwargs)
            return _Completed(returncode)

    monkeypatch.setattr(launcher_module, "FixtureLauncher", _FakeLauncher)
    monkeypatch.setattr(runner.threading, "Thread", _FakeThread)
    return service


def test_extract_error_code_from_code_attribute() -> None:
    # Arrange
    from tools.run_lifecycle_matrix import _extract_error_code

    exc = _CodeError("boom", -32601)
    # Act
    code = _extract_error_code(exc)
    # Assert
    assert code == -32601


def test_extract_error_code_from_bracket_pattern() -> None:
    # Arrange
    from tools.run_lifecycle_matrix import _extract_error_code

    exc = RuntimeError("call failed [-32602] invalid params")
    # Act
    code = _extract_error_code(exc)
    # Assert
    assert code == -32602


def test_extract_error_code_from_tool_not_found_substring() -> None:
    # Arrange
    from tools.run_lifecycle_matrix import _extract_error_code

    exc = RuntimeError("Tool not found: add")
    # Act
    code = _extract_error_code(exc)
    # Assert
    assert code == -32601


def test_extract_error_code_from_raw_code_substring() -> None:
    # Arrange
    from tools.run_lifecycle_matrix import _extract_error_code

    exc = RuntimeError("server replied -32601")
    # Act
    code = _extract_error_code(exc)
    # Assert
    assert code == -32601


def test_extract_error_code_none_for_generic_error() -> None:
    # Arrange
    from tools.run_lifecycle_matrix import _extract_error_code

    exc = RuntimeError("connection refused")
    # Act
    code = _extract_error_code(exc)
    # Assert
    assert code is None


def test_optionality_check_skip_on_32601_via_doubles(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange
    from tools.run_lifecycle_matrix import run_profile_optionality_check

    fixture_dir = tmp_path / "fixtures/ttic/python"
    fixture_dir.mkdir(parents=True)
    (fixture_dir / "app.py").write_text("x = 1\n", encoding="utf-8")
    futures = [_FakeFuture(error=_CodeError("Tool not found", -32601)), _FakeFuture(value=None)]
    _patch_optionality_harness(monkeypatch, futures)
    # Act
    outcome = run_profile_optionality_check(tmp_path)
    # Assert
    assert outcome.status == "SKIP"
    assert outcome.reason is not None and "-32601" in outcome.reason


def test_optionality_check_fail_on_generic_error_via_doubles(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange
    from tools.run_lifecycle_matrix import run_profile_optionality_check

    fixture_dir = tmp_path / "fixtures/ttic/python"
    fixture_dir.mkdir(parents=True)
    (fixture_dir / "app.py").write_text("x = 1\n", encoding="utf-8")
    futures = [_FakeFuture(error=RuntimeError("boom")), _FakeFuture(value=None)]
    _patch_optionality_harness(monkeypatch, futures)
    # Act
    outcome = run_profile_optionality_check(tmp_path)
    # Assert
    assert outcome.status == "FAIL"
    assert outcome.reason is not None and "boom" in outcome.reason


def test_optionality_check_fail_on_nonzero_fixture_returncode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange
    from tools.run_lifecycle_matrix import run_profile_optionality_check

    fixture_dir = tmp_path / "fixtures/ttic/python"
    fixture_dir.mkdir(parents=True)
    (fixture_dir / "app.py").write_text("x = 1\n", encoding="utf-8")

    class _Handshake:
        protocol_version = "ttic/1"

    class _Tool:
        name = "echo"

    class _Tool2:
        name = "add"

    add_result = ToolResult(content=(), structured={"sum": 5}, is_error=False)
    futures = [
        _FakeFuture(value=_Handshake()),
        _FakeFuture(value=[_Tool(), _Tool2()]),
        _FakeFuture(value=add_result),
        _FakeFuture(value=None),
    ]
    _patch_optionality_harness(monkeypatch, futures, returncode=3)
    # Act
    outcome = run_profile_optionality_check(tmp_path)
    # Assert
    assert outcome.status == "FAIL"
    assert outcome.reason is not None and "returncode 3" in outcome.reason

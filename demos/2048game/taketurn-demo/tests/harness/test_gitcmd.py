"""Headless unit tests and AST source-scan for harness.gitcmd (Phase 6 Sprint 1 Task 2)."""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path
from typing import Any

import pytest

from harness.errors import HarnessError

_DEMO_ROOT = Path(__file__).resolve().parents[2]
_SCAN_ROOTS = (_DEMO_ROOT / "harness", _DEMO_ROOT / "scripts")
_SUBPROCESS_CALL_NAMES = frozenset({"run", "Popen", "call", "check_call", "check_output"})


class _FakeProcess:
    """Minimal process double recording ``kill()`` calls."""

    def __init__(self) -> None:
        self.kill_calls = 0

    def kill(self) -> None:
        """Record a single kill invocation."""
        self.kill_calls += 1


def test_run_git_timeout_kills_child_and_raises_with_redacted_argv(tmp_path: Path) -> None:
    """T1 (AC-1): TimeoutExpired kills the child process and raises GitTimeoutError with redacted argv."""
    # Arrange
    from harness.gitcmd import GitTimeoutError, run_git

    fake_process = _FakeProcess()
    args = ["git", "-c", "http.extraheader=Authorization: Bearer abc123", "fetch"]

    def _fake_runner(*_args: Any, **_kwargs: Any) -> Any:
        exc = subprocess.TimeoutExpired(cmd=args, timeout=1.0)
        exc.process = fake_process  # type: ignore[attr-defined]
        raise exc

    # Act
    with pytest.raises(GitTimeoutError) as exc_info:
        run_git(args, cwd=tmp_path, timeout_s=1.0, runner=_fake_runner)

    # Assert
    assert exc_info.value.reason == "git_timeout"
    assert fake_process.kill_calls == 1
    assert exc_info.value.argv == ("git", "-c", "http.extraheader=***", "fetch")
    assert "abc123" not in str(exc_info.value)


def test_run_git_timeout_without_process_attribute_still_raises(tmp_path: Path) -> None:
    """T2 (AC-1): TimeoutExpired without a .process attribute still raises GitTimeoutError."""
    # Arrange
    from harness.gitcmd import GitTimeoutError, run_git

    args = ["git", "status"]

    def _fake_runner(*_args: Any, **_kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired(cmd=args, timeout=1.0)

    # Act
    with pytest.raises(GitTimeoutError) as exc_info:
        run_git(args, cwd=tmp_path, timeout_s=1.0, runner=_fake_runner)

    # Assert
    assert exc_info.value.reason == "git_timeout"
    assert exc_info.value.argv == ("git", "status")


def test_run_git_missing_git_raises_git_missing_error(tmp_path: Path) -> None:
    """T3: FileNotFoundError raises GitMissingError(reason='git_missing') as a HarnessError subtype."""
    # Arrange
    from harness.gitcmd import GitMissingError, run_git

    def _fake_runner(*_args: Any, **_kwargs: Any) -> Any:
        raise FileNotFoundError("git")

    # Act
    with pytest.raises(GitMissingError) as exc_info:
        run_git(["git", "status"], cwd=tmp_path, runner=_fake_runner)

    # Assert
    assert exc_info.value.reason == "git_missing"
    assert isinstance(exc_info.value, HarnessError)


def test_run_git_nonzero_exit_returned_not_raised(tmp_path: Path) -> None:
    """T4: Non-zero exit code from git is returned unchanged, not raised."""
    # Arrange
    from harness.gitcmd import run_git

    expected = subprocess.CompletedProcess(
        args=["git", "status"],
        returncode=128,
        stdout="",
        stderr="fatal: not a git repository",
    )

    def _fake_runner(*_args: Any, **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        return expected

    # Act
    result = run_git(["git", "status"], cwd=tmp_path, runner=_fake_runner)

    # Assert
    assert result.returncode == 128
    assert result.stderr == "fatal: not a git repository"


def _is_subprocess_call(
    node: ast.Call, subprocess_aliases: set[str], direct_names: set[str]
) -> bool:
    """Return True when ``node`` calls subprocess.run/Popen/call/check_call/check_output."""
    func = node.func
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return func.value.id in subprocess_aliases and func.attr in _SUBPROCESS_CALL_NAMES
    if isinstance(func, ast.Name):
        return func.id in direct_names
    return False


def _is_git_argv(arg: ast.expr) -> bool:
    """Return True when ``arg`` is a literal list/tuple starting with 'git' or a string starting with 'git '."""
    if isinstance(arg, (ast.List, ast.Tuple)) and arg.elts:
        first = arg.elts[0]
        return isinstance(first, ast.Constant) and first.value == "git"
    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
        return arg.value.startswith("git ")
    return False


def test_ast_scan_no_git_subprocess_outside_gitcmd() -> None:
    """T5 (AC-2): No git subprocess call exists in harness/ or scripts/ outside harness/gitcmd.py."""
    # Arrange
    py_files = sorted(
        path
        for root in _SCAN_ROOTS
        for path in root.rglob("*.py")
        if path.resolve() != (_DEMO_ROOT / "harness" / "gitcmd.py").resolve()
    )
    offenders: list[str] = []
    launch_non_git_calls: list[int] = []

    # Act
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        subprocess_aliases: set[str] = set()
        direct_names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "subprocess":
                        subprocess_aliases.add(alias.asname or "subprocess")
            elif isinstance(node, ast.ImportFrom) and node.module == "subprocess":
                for alias in node.names:
                    if alias.name in _SUBPROCESS_CALL_NAMES:
                        direct_names.add(alias.asname or alias.name)

        rel = path.relative_to(_DEMO_ROOT).as_posix()
        for node in ast.walk(tree):
            if (
                rel == "harness/launch.py"
                and isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id in subprocess_aliases
                and node.attr in _SUBPROCESS_CALL_NAMES
            ):
                launch_non_git_calls.append(node.lineno)
            if not isinstance(node, ast.Call):
                continue
            if not _is_subprocess_call(node, subprocess_aliases, direct_names):
                continue
            first_arg = node.args[0] if node.args else None
            if first_arg is not None and _is_git_argv(first_arg):
                offenders.append(f"{rel}:{node.lineno}")

    # Assert
    assert (
        launch_non_git_calls
    ), "Positive control failed: expected a non-git subprocess reference in harness/launch.py"
    assert (
        offenders == []
    ), f"Direct git subprocess calls found outside harness/gitcmd.py: {offenders}"

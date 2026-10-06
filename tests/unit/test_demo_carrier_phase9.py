"""Demo-carrier tests for workflow_9 TTIC reference (Phase 9 Sprint 3 Task 5).

Headless subprocess suite proving examples/workflow_9_ttic_reference.py
runs boundedly as a real child process, emits all documented stdout
success markers with a non-empty run_id, leaves no leaked processes,
uses no private-attribute access, and contains no nested-test launches.
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_PATH = ROOT / "examples" / "workflow_9_ttic_reference.py"

_TIMEOUT_SEC = 120.0


def _run_example_subprocess(
    extra_args: list[str] | None = None,
    timeout_sec: float = _TIMEOUT_SEC,
) -> tuple[int | None, str, str, float, bool]:
    """Launch the workflow 9 example as a subprocess with guaranteed reaping.

    Args:
        extra_args: Optional extra CLI args appended to the command line.
        timeout_sec: Bounded seconds for communicate before kill escalation.

    Returns:
        Tuple of (returncode, stdout text, stderr text, elapsed seconds,
        reaped flag).
    """
    root = Path(__file__).resolve().parents[2]
    example_path = root / "examples" / "workflow_9_ttic_reference.py"
    assert example_path.exists() and example_path.is_file()
    cmdline = [sys.executable, str(example_path)]
    if extra_args is not None:
        cmdline.extend(extra_args)

    proc: subprocess.Popen[str] | None = None
    out_text = ""
    err_text = ""
    start_time = time.monotonic()
    reaped = False
    returncode: int | None = None

    try:
        proc = subprocess.Popen(
            cmdline,
            cwd=str(root),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        try:
            out_text, err_text = proc.communicate(timeout=timeout_sec)
        except subprocess.TimeoutExpired:
            proc.kill()
            out_text, err_text = proc.communicate()
        elapsed = time.monotonic() - start_time
        returncode = proc.returncode
    except subprocess.TimeoutExpired:
        elapsed = time.monotonic() - start_time
        if proc is not None:
            proc.kill()
            out_text, err_text = proc.communicate()
            returncode = proc.returncode
    finally:
        if proc is not None:
            if proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=3.0)
                except subprocess.TimeoutExpired:
                    try:
                        proc.kill()
                        proc.wait(timeout=2.0)
                    except Exception:
                        pass
                except Exception:
                    pass
            reaped = proc.poll() is not None
            if returncode is None:
                returncode = proc.returncode

    return returncode, out_text, err_text, elapsed, reaped


def test_workflow9_subprocess_runs_bounded_and_exits_zero(tmp_path: Path) -> None:
    """Workflow 9 example completes boundedly with exit code 0."""
    # Arrange
    _ = tmp_path
    timeout_ceiling = _TIMEOUT_SEC
    # Act
    exit_code, stdout_str, stderr_str, elapsed_sec, is_reaped = _run_example_subprocess(
        timeout_sec=timeout_ceiling
    )
    _ = stderr_str
    # Assert
    assert exit_code == 0
    assert elapsed_sec < timeout_ceiling
    assert is_reaped is True
    assert stdout_str != ""


def test_workflow9_subprocess_stdout_success_markers(tmp_path: Path) -> None:
    """Workflow 9 subprocess stdout contains all documented success markers."""
    # Arrange
    _ = tmp_path
    required_markers = [
        "run_id=",
        "[WORKFLOW 9] Starting TTIC loopback listener...",
        "[WORKFLOW 9] Creating session target and session...",
        "[WORKFLOW 9] Issuing TTIC endpoint credentials...",
        "[WORKFLOW 9] Launching Python TTIC fixture process...",
        "[WORKFLOW 9] Awaiting TTIC handshake",
        "[WORKFLOW 9] Handshake established:",
        "[WORKFLOW 9] Querying registered tools...",
        "[WORKFLOW 9] TTIC tools:",
        "[WORKFLOW 9] Invoking baseline tools: echo and add...",
        "[WORKFLOW 9] echo result: workflow_9_online",
        "[WORKFLOW 9] add result:",
        "[WORKFLOW 9] Invoking Task 1 default tools: readiness, state, reset...",
        "[WORKFLOW 9] taketurn.readiness result:",
        "[WORKFLOW 9] taketurn.state result:",
        "[WORKFLOW 9] taketurn.reset result:",
        "[WORKFLOW 9] Recording interaction and executing sequence...",
        "[WORKFLOW 9] Verifying catalog persistence for run...",
        "[WORKFLOW 9] Reference workflow completed successfully.",
        "[WORKFLOW 9] Cleaning up fixture process and TakeTurn client...",
    ]
    # Act
    exit_code, stdout_str, stderr_str, elapsed_sec, is_reaped = _run_example_subprocess(
        timeout_sec=_TIMEOUT_SEC
    )
    _ = stderr_str
    _ = elapsed_sec
    _ = is_reaped
    # Assert
    assert exit_code == 0
    for marker in required_markers:
        assert marker in stdout_str, f"missing marker: {marker}"
    match = re.search(r"run_id=([^\r\n]+)", stdout_str)
    assert match is not None
    assert match.group(1).strip() != ""


def test_workflow9_subprocess_reap_guarantee(tmp_path: Path) -> None:
    """Workflow 9 child process is guaranteed reaped with returncode set."""
    # Arrange
    _ = tmp_path
    short_timeout = _TIMEOUT_SEC
    # Act
    exit_code, stdout_str, stderr_str, elapsed_sec, is_reaped = _run_example_subprocess(
        timeout_sec=short_timeout
    )
    _ = stdout_str
    _ = stderr_str
    _ = elapsed_sec
    # Assert
    assert is_reaped is True
    assert exit_code is not None
    assert isinstance(exit_code, int)


def test_workflow9_example_uses_no_private_attribute_access() -> None:
    """Workflow 9 example uses only public APIs (zero private accesses)."""
    # Arrange
    from tests.unit.test_examples_private_access import _collect_violations

    example_file = ROOT / "examples" / "workflow_9_ttic_reference.py"
    # Act
    violations = _collect_violations(example_file)
    # Assert
    assert violations == [], "Private attribute access in workflow_9:\n" + "\n".join(violations)


def test_new_phase9_test_files_have_zero_nested_pytest_violations() -> None:
    """New phase 9 files contain zero nested-test invocations."""
    # Arrange
    from tests.gate.nested_pytest_guard import scan_source_for_nested_pytest

    target_files = [
        ROOT / "tests" / "unit" / "test_demo_carrier_phase9.py",
        ROOT / "examples" / "workflow_9_ttic_reference.py",
    ]
    # Act
    all_violations: list[str] = []
    for path in target_files:
        source_text = path.read_text(encoding="utf-8")
        violations = scan_source_for_nested_pytest(source_text)
        for violation in violations:
            all_violations.append(str(path) + ": " + violation)
    # Assert
    assert all_violations == [], "Nested test violations:\n" + "\n".join(all_violations)

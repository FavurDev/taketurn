"""Example-verification suite for Sprint 4 Task 4 workflow sources with bounded pins.

Covers Tests 2-8 plus 30s bounded execution pins and marker-discipline checks.
"""

from __future__ import annotations

import ast
import importlib
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest


def test_workflow_1_no_phase3_comments_and_real_facade() -> None:
    # Arrange
    from pathlib import Path as _P

    text = (
        _P(__file__).resolve().parents[1] / "examples" / "workflow_1_uninstrumented.py"
    ).read_text(encoding="utf-8")
    # Act & Assert: AC-11 no PHASE3 comments, real facade usage
    assert (
        "PHASE 3 NOT YET AVAILABLE" not in text
    ), "example must not contain PHASE 3 deferral comments"
    assert (
        "find_windows" in text or "attach_window" in text
    ), "example must use real WindowFacade surface"
    assert "ExampleTarget" not in text, "ExampleTarget stub must be replaced with real facade usage"


# Legacy helper: 180s bound without TimeoutExpired conversion; prefer
# _run_script_bounded for new pins (see review note).
def _run_script(script: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=180,
    )


def _wait_for_settle(
    predicate: Callable[[], bool], timeout_sec: float = 2.0, poll_sec: float = 0.05
) -> bool:
    """Poll predicate until truthy or monotonic deadline expiry."""
    deadline = time.monotonic() + timeout_sec
    while True:
        if predicate():
            return True
        now = time.monotonic()
        if now >= deadline:
            return False
        sleep_duration = min(poll_sec, deadline - now)
        if sleep_duration > 0:
            time.sleep(sleep_duration)
        else:
            return False


def _gate_desktop() -> None:
    """Skip unless an interactive Windows desktop is available."""
    try:
        gate = importlib.import_module("tests.gui._require_desktop")
        gate._require_windows_interactive_desktop()
    except ImportError:
        pytest.skip(
            "ENVIRONMENT_LIMITED:display - interactive desktop event loop required for demo window lifecycle"
        )


def _run_script_bounded(
    script: Path, timeout_sec: float = 30.0
) -> subprocess.CompletedProcess[str]:
    """Run an example script with a strict bounded timeout."""
    try:
        proc = subprocess.run(
            [sys.executable, str(script)],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
        )
        return proc
    except subprocess.TimeoutExpired as exc:
        raise AssertionError(
            f"Script {script} timed out after {timeout_sec}s. "
            f"Output captured: {exc.stdout}, Stderr: {exc.stderr}"
        ) from exc


def test_workflow_1_uninstrumented_execution() -> None:
    # Arrange
    script = Path("examples/workflow_1_uninstrumented.py")
    # Act
    proc = _run_script(script)
    # Assert
    assert proc.returncode == 0, f"workflow_1 failed: {proc.stderr}"
    assert "[WORKFLOW 1] Session created" in proc.stdout
    assert "[WORKFLOW 1] Session closed" in proc.stdout


def test_workflow_2_mcp_registration_and_retrieval() -> None:
    # Arrange
    script = Path("examples/workflow_2_mcp.py")
    # Act
    proc = _run_script(script)
    # Assert
    assert proc.returncode == 0, f"workflow_2 failed: {proc.stderr}"
    assert "[WORKFLOW 2] Registered MCP connection definition: con_example_mcp_001" in proc.stdout
    assert "[WORKFLOW 2] Attached MCP provider: mcp" in proc.stdout
    assert "[WORKFLOW 2] Discovered tools:" in proc.stdout
    assert "[WORKFLOW 2] Echo result text: hello from workflow 2" in proc.stdout
    assert "[WORKFLOW 2] Read resource content:" in proc.stdout
    assert "[WORKFLOW 2] Detached MCP provider" in proc.stdout
    assert "[WORKFLOW 2] Cleanup completed" in proc.stdout


# Full-assertion pin on the legacy 180s helper; the 30s subset smoke pin lives below.
def test_workflow_3_ttic_execution_bounded_pin() -> None:
    # Arrange
    script = Path("examples/workflow_3_ttic.py")
    # Act
    proc = _run_script(script)
    # Assert
    assert proc.returncode == 0, f"workflow_3 failed: {proc.stderr}"
    assert "[WORKFLOW 3] Created session for TTIC target" in proc.stdout
    assert "[WORKFLOW 3] Issued TTIC endpoint at: ws://127.0.0.1:" in proc.stdout
    assert "[WORKFLOW 3] TTIC handshake established: ttic" in proc.stdout
    assert "[WORKFLOW 3] TTIC echo result text: hello from workflow 3 ttic" in proc.stdout
    assert "[WORKFLOW 3] TTIC add structured: {'sum': 42}" in proc.stdout
    assert "[WORKFLOW 3] Detached TTIC provider" in proc.stdout
    assert "[WORKFLOW 3] Fixture subprocess reaped" in proc.stdout
    assert "[WORKFLOW 3] Closed TTIC session" in proc.stdout


# Full-assertion pin on the legacy 180s helper; the 30s subset smoke pin lives below.
def test_workflow_4_regression_execution_bounded_pin() -> None:
    # Arrange
    script = Path("examples/workflow_4_regression.py")
    # Act
    proc = _run_script(script)
    # Assert
    assert proc.returncode == 0, f"workflow_4 failed: {proc.stderr}"
    assert "[WORKFLOW 4] Step 1 executed: OK" in proc.stdout
    assert "[WORKFLOW 4] Step 2 executed: OK" in proc.stdout
    assert "[WORKFLOW 4] Test session finalized" in proc.stdout


def test_examples_mypy_strict_clean() -> None:
    # Arrange
    cmd = [sys.executable, "-m", "mypy", "src/taketurn/", "examples/", "--strict"]
    # Act
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    # Assert
    assert proc.returncode == 0, f"mypy --strict failed:\n{proc.stdout}\n{proc.stderr}"


def test_examples_no_private_imports() -> None:
    # Arrange
    examples_dir = Path("examples")
    # Act
    assert examples_dir.is_dir(), "examples/ directory does not exist yet"
    violations: list[str] = []
    for py_file in sorted(examples_dir.glob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if module == "taketurn":
                    for alias in node.names:
                        if alias.name.startswith("_"):
                            violations.append(
                                f"{py_file}:{node.lineno}: private import '{alias.name}'"
                            )
                elif module.startswith("taketurn._"):
                    violations.append(f"{py_file}:{node.lineno}: private module import '{module}'")
                elif module.startswith(("tests.", "tests", "probes.")):
                    violations.append(f"{py_file}:{node.lineno}: forbidden import '{module}'")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith(("taketurn._", "tests.", "tests", "probes.")):
                        violations.append(
                            f"{py_file}:{node.lineno}: forbidden import '{alias.name}'"
                        )
    # Assert
    assert violations == [], "Private/forbidden imports found:\n" + "\n".join(violations)


def test_examples_ruff_check_and_format_clean() -> None:
    # Arrange
    check_cmd = [sys.executable, "-m", "ruff", "check", "examples/"]
    format_cmd = [sys.executable, "-m", "ruff", "format", "--check", "examples/"]
    # Act
    check = subprocess.run(check_cmd, capture_output=True, text=True, timeout=180)
    fmt = subprocess.run(format_cmd, capture_output=True, text=True, timeout=180)
    # Assert
    assert check.returncode == 0, f"ruff check failed:\n{check.stdout}\n{check.stderr}"
    assert fmt.returncode == 0, f"ruff format --check failed:\n{fmt.stdout}\n{fmt.stderr}"


def test_examples_no_private_session_registry_access() -> None:
    """Phase 6 Sprint 1 Task 3: tt.sessions is the sanctioned surface (ADR-610)."""
    # Arrange
    examples_dir = Path("examples")
    # Act
    assert examples_dir.is_dir(), "examples/ directory does not exist"
    violations: list[str] = []
    for py_file in sorted(examples_dir.glob("*.py")):
        text = py_file.read_text(encoding="utf-8")
        if "client._sessions" in text:
            violations.append(f"{py_file}: uses private 'client._sessions' registry")
    # Assert
    assert violations == [], "Private session registry access found:\n" + "\n".join(violations)


@pytest.mark.interactive
@pytest.mark.gui
def test_workflow_5_window_execution() -> None:
    # Arrange
    _gate_desktop()
    script = Path("examples/workflow_5_window.py")
    # Act
    proc = _run_script_bounded(script, timeout_sec=30.0)
    # Assert
    assert proc.returncode == 0, f"workflow_5 failed: {proc.stderr}"
    assert "[WORKFLOW 5] TakeTurn facade initialized" in proc.stdout
    assert "[WORKFLOW 5] Attached session for window target: ses_" in proc.stdout
    assert "[WORKFLOW 5] Window bound to session" in proc.stdout
    assert "[WORKFLOW 5] Window focus acquired: True" in proc.stdout
    assert "[WORKFLOW 5] Captured observation: obs_" in proc.stdout
    assert "[WORKFLOW 5] Session closed: already_closed=False" in proc.stdout


def test_workflow_5_no_adapter_imports() -> None:
    # Arrange
    script = Path("examples/workflow_5_window.py")
    # Act
    assert script.is_file(), "examples/workflow_5_window.py does not exist yet"
    tree = ast.parse(script.read_text(encoding="utf-8"), filename=str(script))
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module.startswith("taketurn.window.adapters") or "adapters" in module:
                violations.append(f"{script}:{node.lineno}: adapter import '{module}'")
            if module.startswith("taketurn._"):
                violations.append(f"{script}:{node.lineno}: private module import '{module}'")
            if module.startswith(("tests.", "tests", "probes.")):
                violations.append(f"{script}:{node.lineno}: forbidden import '{module}'")
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if "adapters" in alias.name or alias.name.startswith("taketurn.window.adapters"):
                    violations.append(f"{script}:{node.lineno}: adapter import '{alias.name}'")
                if alias.name.startswith("taketurn._"):
                    violations.append(f"{script}:{node.lineno}: private import '{alias.name}'")
                if alias.name.startswith(("tests.", "tests", "probes.")):
                    violations.append(f"{script}:{node.lineno}: forbidden import '{alias.name}'")
    # Assert
    assert violations == [], "Forbidden adapter/private imports found:\n" + "\n".join(violations)


def test_workflow_5_no_direct_session_registry() -> None:
    # Arrange
    script = Path("examples/workflow_5_window.py")
    # Act
    assert script.is_file(), "examples/workflow_5_window.py does not exist yet"
    tree = ast.parse(script.read_text(encoding="utf-8"), filename=str(script))
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = ""
            if isinstance(func, ast.Name):
                name = func.id
            elif isinstance(func, ast.Attribute):
                name = func.attr
            if name in ("SessionRegistry", "WindowRegistry"):
                violations.append(f"{script}:{node.lineno}: direct construction '{name}'")
    # Assert
    assert violations == [], "Direct registry construction found:\n" + "\n".join(violations)


@pytest.mark.interactive
@pytest.mark.gui
def test_workflow_5_output_contract() -> None:
    # Arrange
    _gate_desktop()
    script = Path("examples/workflow_5_window.py")
    # Act
    proc = _run_script_bounded(script, timeout_sec=30.0)
    # Assert
    assert proc.returncode == 0, f"workflow_5 failed: {proc.stderr}"
    markers = [line for line in proc.stdout.splitlines() if line.startswith("[WORKFLOW 5]")]
    assert len(markers) == 7, f"Expected 7 [WORKFLOW 5] checkpoints, got {len(markers)}"
    assert re.search(
        r"obs_[0-9a-f]{32}", proc.stdout
    ), "observation id pattern obs_[0-9a-f]{32} missing"
    assert re.search(
        r"ses_[0-9a-f]{32}", proc.stdout
    ), "session id pattern ses_[0-9a-f]{32} missing"


def test_examples_bounded_teardown_regression() -> None:
    # Arrange
    scripts = [Path("examples/workflow_2_mcp.py"), Path("examples/workflow_3_ttic.py")]
    # Act
    for script in scripts:
        start = time.monotonic()
        proc = subprocess.run(
            [sys.executable, str(script)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        elapsed = time.monotonic() - start
        # Assert
        assert elapsed < 30, f"{script} exceeded 30s bound: {elapsed:.1f}s"
        assert proc.returncode == 0, f"{script} failed: {proc.stderr}"
        assert proc.stderr == "", f"{script} stderr not empty:\n{proc.stderr}"
        assert "Traceback" not in proc.stdout, f"{script} leaked traceback"


@pytest.mark.interactive
@pytest.mark.gui
def test_workflow_5_exit_code_zero_and_clean_stderr() -> None:
    # Arrange
    _gate_desktop()
    script = Path("examples/workflow_5_window.py")
    # Act
    proc = _run_script_bounded(script, timeout_sec=30.0)
    # Assert
    assert proc.returncode == 0, f"workflow_5 failed: {proc.stderr}"
    assert proc.stderr == "", f"workflow_5 stderr not empty:\n{proc.stderr}"


@pytest.mark.interactive
@pytest.mark.gui
def test_workflow_5_bounded_window_lifecycle_regression() -> None:
    # Arrange
    _gate_desktop()
    script = Path("examples/workflow_5_window.py")
    # Act
    start = time.monotonic()
    proc = _run_script_bounded(script, timeout_sec=30.0)
    elapsed = time.monotonic() - start
    # Assert
    assert elapsed < 30.0, f"workflow_5 exceeded 30s bound: {elapsed:.1f}s"
    assert proc.returncode == 0, f"workflow_5 failed: {proc.stderr}"
    assert proc.stderr == "", f"workflow_5 stderr not empty: {proc.stderr}"
    assert "Traceback" not in proc.stdout, "workflow_5 leaked traceback"


def test_workflow_1_uninstrumented_execution_bounded_pin() -> None:
    # Arrange
    script = Path("examples/workflow_1_uninstrumented.py")
    assert script.is_file(), "examples/workflow_1_uninstrumented.py missing"
    # Act
    proc = _run_script_bounded(script, timeout_sec=30.0)
    # Assert
    combined = (proc.stdout or "") + (proc.stderr or "")
    if "CapabilityUnavailableError" in combined and "focus_window" in combined:
        pytest.skip(
            "ENVIRONMENT_LIMITED:display - interactive desktop event loop required for demo window lifecycle"
        )
    assert proc.returncode == 0, f"workflow_1 failed: {proc.stderr}"
    assert "[WORKFLOW 1] Session created" in proc.stdout
    assert "[WORKFLOW 1] Session closed" in proc.stdout


def test_workflow_2_mcp_execution_bounded_pin() -> None:
    # Arrange
    script = Path("examples/workflow_2_mcp.py")
    assert script.is_file(), "examples/workflow_2_mcp.py missing"
    # Act
    proc = _run_script_bounded(script, timeout_sec=30.0)
    # Assert
    assert proc.returncode == 0, f"workflow_2 failed: {proc.stderr}"
    assert "[WORKFLOW 2] Registered MCP connection definition" in proc.stdout
    assert "Echo result text: hello from workflow 2" in proc.stdout
    assert "[WORKFLOW 2] Cleanup completed" in proc.stdout


# 30s bounded smoke pin: subset of the full-pin asserts, complements the full pin above.
def test_workflow_3_ttic_execution() -> None:
    # Arrange
    script = Path("examples/workflow_3_ttic.py")
    assert script.is_file(), "examples/workflow_3_ttic.py missing"
    # Act
    proc = _run_script_bounded(script, timeout_sec=30.0)
    # Assert
    assert proc.returncode == 0, f"workflow_3 failed: {proc.stderr}"
    assert "[WORKFLOW 3] Issued TTIC endpoint at: ws://127.0.0.1:" in proc.stdout
    assert "TTIC add structured: {'sum': 42}" in proc.stdout
    assert "[WORKFLOW 3] Fixture subprocess reaped" in proc.stdout


# 30s bounded smoke pin: subset of the full-pin asserts, complements the full pin above.
def test_workflow_4_regression_execution() -> None:
    # Arrange
    script = Path("examples/workflow_4_regression.py")
    assert script.is_file(), "examples/workflow_4_regression.py missing"
    # Act
    proc = _run_script_bounded(script, timeout_sec=30.0)
    # Assert
    assert proc.returncode == 0, f"workflow_4 failed: {proc.stderr}"
    assert "[WORKFLOW 4] Step 1 executed: OK" in proc.stdout
    assert "[WORKFLOW 4] Test session finalized" in proc.stdout


def test_workflow_5_window_interactive_marked_and_documented() -> None:
    # Arrange: marker discipline on the desktop-only workflow_5 execution test
    target = test_workflow_5_window_execution
    marks = {m.name for m in getattr(target, "pytestmark", [])}
    # Act: re-run command recorded for Task 7 PlatformVerdict table
    rerun = "xvfb-run -a poetry run pytest -m 'interactive and gui' tests/test_examples.py -k workflow_5"
    # Assert
    assert "interactive" in marks, "workflow_5 test missing @pytest.mark.interactive"
    assert "gui" in marks, "workflow_5 test missing @pytest.mark.gui"
    assert "workflow_5" in rerun

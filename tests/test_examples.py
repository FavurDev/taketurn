"""Red-phase test suite for Sprint 4 Task 4 examples/ workflow sources (Tests 2-8)."""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path


def _run_script(script: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script)],
        capture_output=True,
        text=True,
        timeout=180,
    )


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
    assert (
        "[WORKFLOW 2] Registered MCP connection definition: con_example_mcp_001"
        in proc.stdout
    )
    assert "[WORKFLOW 2] Retrieved connection name: local_mcp_service" in proc.stdout


def test_workflow_3_ttic_execution() -> None:
    # Arrange
    script = Path("examples/workflow_3_ttic.py")
    # Act
    proc = _run_script(script)
    # Assert
    assert proc.returncode == 0, f"workflow_3 failed: {proc.stderr}"
    assert "[WORKFLOW 3] Created session for TTIC target" in proc.stdout
    assert "[WORKFLOW 3] Closed TTIC session" in proc.stdout


def test_workflow_4_regression_execution() -> None:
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
                    violations.append(
                        f"{py_file}:{node.lineno}: private module import '{module}'"
                    )
                elif module.startswith(("tests.", "tests", "probes.")):
                    violations.append(
                        f"{py_file}:{node.lineno}: forbidden import '{module}'"
                    )
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith(
                        ("taketurn._", "tests.", "tests", "probes.")
                    ):
                        violations.append(
                            f"{py_file}:{node.lineno}: forbidden import '{alias.name}'"
                        )
    # Assert
    assert violations == [], "Private/forbidden imports found:\n" + "\n".join(
        violations
    )


def test_examples_ruff_check_and_format_clean() -> None:
    # Arrange
    check_cmd = [sys.executable, "-m", "ruff", "check", "examples/"]
    format_cmd = [sys.executable, "-m", "ruff", "format", "--check", "examples/"]
    # Act
    check = subprocess.run(check_cmd, capture_output=True, text=True, timeout=180)
    fmt = subprocess.run(format_cmd, capture_output=True, text=True, timeout=180)
    # Assert
    assert check.returncode == 0, f"ruff check failed:\n{check.stdout}\n{check.stderr}"
    assert (
        fmt.returncode == 0
    ), f"ruff format --check failed:\n{fmt.stdout}\n{fmt.stderr}"


def test_examples_no_facade_sessions_namespace() -> None:
    # Arrange
    examples_dir = Path("examples")
    # Act
    assert examples_dir.is_dir(), "examples/ directory does not exist yet"
    violations: list[str] = []
    for py_file in sorted(examples_dir.glob("*.py")):
        text = py_file.read_text(encoding="utf-8")
        if "client.sessions" in text:
            violations.append(
                f"{py_file}: references unsanctioned 'client.sessions' namespace"
            )
    # Assert
    assert violations == [], "Unsanctioned facade namespace found:\n" + "\n".join(
        violations
    )

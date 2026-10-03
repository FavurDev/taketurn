"""Cross-process run catalog integration suite (Phase 7 Sprint 2 Task 7, RED phase).

Proves IT-7.2.1: a run executed in-process is listed and loaded from a
separate Python interpreter with equal fields, plus TT-144/TT-145/CLI-USAGE
diagnostics and AST guard compliance for tests/helpers/list_load_run.py.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from taketurn import TakeTurn
from taketurn.sequence.model import EvidencePolicy
from tests.fixtures.fake_target import FakeTarget
from tests.gate.nested_pytest_guard import scan_source_for_nested_pytest


def _launch_helper(
    helper_path: Path,
    storage_root: Path,
    run_id: str,
    *,
    timeout: float = 60.0,
    extra_args: Sequence[str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Execute tests/helpers/list_load_run.py in a child process via sys.executable."""
    command = [sys.executable, str(helper_path), str(storage_root), run_id]
    if extra_args is not None:
        command.extend(extra_args)
    env = dict(os.environ)
    repo_root = str(Path.cwd())
    src_dir = str(Path.cwd() / "src")
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        src_dir + os.pathsep + repo_root + (os.pathsep + existing if existing else "")
    )
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout, env=env)


def test_cross_process_list_and_load_matches_in_process_run(tmp_path: Path) -> None:
    # Arrange
    storage_root = tmp_path / "cross_storage"
    tt = TakeTurn(storage_root=storage_root)
    try:
        fake_target = FakeTarget(target_key="cross_target_1")
        handle = tt.open(fake_target)
        b = handle.interact(evidence=EvidencePolicy(retention="always"))
        b.window.click(at={"x": 10, "y": 20})
        b.window.key("a")
        in_process_result = handle.execute(b.run())
        assert in_process_result.status == "completed"
        expected_run_id = in_process_result.run_id
        helper_script = Path("tests/helpers/list_load_run.py")
        # Act
        proc = _launch_helper(helper_script, storage_root, expected_run_id, timeout=60.0)
        # Assert
        assert proc.returncode == 0
        data = json.loads(proc.stdout)
        assert data["status"] == "ok"
        assert data["run_id"] == expected_run_id
        assert data["interaction_id"] == in_process_result.interaction_id
        assert data["terminal_status"] == in_process_result.status
        assert data["step_count"] == len(in_process_result.steps)
        assert len(data["steps"]) == len(in_process_result.steps)
        for step_json, step_obj in zip(data["steps"], in_process_result.steps):
            assert step_json["operation_id"] == step_obj.operation_id
            assert step_json["family"] == step_obj.family
            assert step_json["verb"] == step_obj.verb
            assert step_json["status"] == step_obj.status
        assert len(data["summaries"]) >= 1
        assert any(s["run_id"] == expected_run_id for s in data["summaries"])
    finally:
        tt.shutdown()


def test_helper_script_contains_no_pytest_import() -> None:
    # Arrange
    helper_path = Path("tests/helpers/list_load_run.py")
    source_text = helper_path.read_text(encoding="utf-8")
    # Act
    violations = scan_source_for_nested_pytest(source_text)
    ast_tree = ast.parse(source_text)
    imported_modules: list[str] = []
    for node in ast.walk(ast_tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_modules.append(alias.name)
        if isinstance(node, ast.ImportFrom) and node.module is not None:
            imported_modules.append(node.module)
    # Assert
    assert violations == []
    for mod in imported_modules:
        assert mod != "pytest"
        assert not mod.startswith("pytest.")
        assert not mod.startswith("_pytest")


def test_helper_script_uses_public_api_only() -> None:
    # Arrange
    helper_path = Path("tests/helpers/list_load_run.py")
    source_text = helper_path.read_text(encoding="utf-8")
    ast_tree = ast.parse(source_text)
    # Act
    private_accesses: list[str] = []
    for node in ast.walk(ast_tree):
        if (
            isinstance(node, ast.Attribute)
            and node.attr.startswith("_")
            and not (node.attr.startswith("__") and node.attr.endswith("__"))
        ):
            private_accesses.append(node.attr)
    # Assert
    assert private_accesses == []


def test_cross_process_unknown_run_id_exits_nonzero_with_error_json(tmp_path: Path) -> None:
    # Arrange
    storage_root = tmp_path / "unknown_run_storage"
    tt = TakeTurn(storage_root=storage_root)
    try:
        unknown_id = "run_0123456789abcdef"
        helper_script = Path("tests/helpers/list_load_run.py")
        # Act
        proc = _launch_helper(helper_script, storage_root, unknown_id, timeout=60.0)
        # Assert
        assert proc.returncode == 1
        data = json.loads(proc.stdout)
        assert data["status"] == "error"
        assert data["error_code"] == "TT-145"
        assert data["error_class"] == "RunNotFoundError"
    finally:
        tt.shutdown()


def test_cross_process_corrupt_package_exits_nonzero_with_error_json(tmp_path: Path) -> None:
    # Arrange
    storage_root = tmp_path / "corrupt_storage"
    run_id = "run_deadbeef12345678"
    run_dir = storage_root / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "operations.json").write_text("{}", encoding="utf-8")
    helper_script = Path("tests/helpers/list_load_run.py")
    # Act
    proc = _launch_helper(helper_script, storage_root, run_id, timeout=60.0)
    # Assert
    assert proc.returncode == 1
    data = json.loads(proc.stdout)
    assert data["status"] == "error"
    assert data["error_code"] == "TT-144"
    assert data["error_class"] == "RunPackageCorruptError"


def test_cross_process_invalid_arguments_exits_code_2(tmp_path: Path) -> None:
    # Arrange
    _ = tmp_path
    helper_script = Path("tests/helpers/list_load_run.py")
    command = [sys.executable, str(helper_script)]
    # Act
    proc = subprocess.run(command, capture_output=True, text=True, timeout=60.0)
    # Assert
    assert proc.returncode == 2
    data = json.loads(proc.stdout)
    assert data["status"] == "error"
    assert data["error_code"] == "CLI-USAGE"
    assert data["error_class"] == "UsageError"

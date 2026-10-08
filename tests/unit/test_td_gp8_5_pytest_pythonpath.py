"""TD-GP8-5 regression: pytest pythonpath configuration (red phase)."""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 5: Created TD-GP8-5 pythonpath regression tests.
from __future__ import annotations

import ast
import tomllib
from importlib.machinery import PathFinder
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_pyproject_toml_declares_pytest_pythonpath() -> None:
    # Arrange
    text = (_REPO_ROOT / "pyproject.toml").read_bytes()
    # Act
    data = tomllib.loads(text.decode("utf-8"))
    ini_options = data["tool"]["pytest"]["ini_options"]
    pythonpath = ini_options["pythonpath"]
    # Assert
    assert isinstance(pythonpath, list)
    assert "src" in pythonpath
    assert "." in pythonpath


def test_src_path_resolves_taketurn_package() -> None:
    # Arrange
    text = (_REPO_ROOT / "pyproject.toml").read_bytes()
    # Act
    data = tomllib.loads(text.decode("utf-8"))
    pythonpath = data["tool"]["pytest"]["ini_options"]["pythonpath"]
    assert isinstance(pythonpath, list)
    search_paths = [str(_REPO_ROOT / entry) for entry in pythonpath]
    spec = PathFinder.find_spec("taketurn", search_paths)
    # Assert
    assert spec is not None
    assert spec.origin is not None
    assert (
        Path(spec.origin).resolve() == (_REPO_ROOT / "src" / "taketurn" / "__init__.py").resolve()
    )


def test_no_nested_pytest_invocations_in_test_files() -> None:
    # Arrange
    targets = [
        Path(__file__).resolve(),
        (_REPO_ROOT / "tests" / "unit" / "test_td_gp8_6_listener_logging.py"),
    ]
    # Act
    hits: list[str] = []
    for target in targets:
        tree = ast.parse(target.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Attribute) and func.attr in (
                    "run",
                    "Popen",
                    "call",
                    "system",
                ):
                    hits.append(f"{target.name}:{func.attr}")
                elif isinstance(func, ast.Attribute) and func.attr == "main":
                    hits.append(f"{target.name}:pytest.main")
    # Assert
    assert hits == []

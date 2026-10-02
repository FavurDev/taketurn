"""Regression: no test may launch a nested pytest subprocess (TD-604 directive)."""

from __future__ import annotations

from tests.gate.nested_pytest_guard import (
    scan_source_for_nested_pytest,
    scan_tree_for_nested_pytest,
)


def test_no_nested_pytest_processes() -> None:
    # Arrange / Act
    violations = scan_tree_for_nested_pytest("tests/")
    # Assert
    assert violations == [], "Nested pytest launch patterns found:\n" + "\n".join(violations)


def test_guard_detects_pytest_main_call() -> None:
    # Arrange
    source = "import pytest\npytest.main(['tests/'])\n"
    # Act
    violations = scan_source_for_nested_pytest(source)
    # Assert
    assert violations != [], "guard must flag pytest.main()"


def test_guard_detects_subprocess_pytest_string() -> None:
    # Arrange
    source = "import subprocess\nsubprocess.Popen(['pytest', 'tests/'])\n"
    # Act
    violations = scan_source_for_nested_pytest(source)
    # Assert
    assert violations != [], "guard must flag subprocess Popen pytest"


def test_guard_detects_os_system_pytest() -> None:
    # Arrange
    source = "import os\nos.system('pytest tests/')\n"
    # Act
    violations = scan_source_for_nested_pytest(source)
    # Assert
    assert violations != [], "guard must flag os.system pytest"


def test_guard_detects_runpytest_fixture() -> None:
    # Arrange
    source = "def test_x(runpytest):\n    runpytest.run(['tests/'])\n"
    # Act
    violations = scan_source_for_nested_pytest(source)
    # Assert
    assert violations != [], "guard must flag runpytest fixture use"

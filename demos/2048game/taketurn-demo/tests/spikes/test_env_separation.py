"""Environment-separation tests: game interpreter must not import taketurn."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

GAME_VENV = Path(__file__).resolve().parents[3] / ".venv-spike"

_TIMEOUT_S = 60
SKIP_REASON = (
    "ENVIRONMENT_LIMITED:toolchain - game-side venv .venv-spike is absent; "
    "build it with the README recipe to run this test"
)


def _game_python_path() -> Path:
    """Return the game-side interpreter path for the current OS."""
    if os.name == "nt":
        return GAME_VENV / "Scripts" / "python.exe"
    return GAME_VENV / "bin" / "python"


def _harness_python_path() -> Path:
    """Return the harness interpreter path (sys.executable)."""
    return Path(sys.executable)


def _run_import_probe(interpreter: Path, module_name: str) -> subprocess.CompletedProcess[str]:
    """Run `<interpreter> -c "import <module_name>"` with a bounded timeout."""
    return subprocess.run(
        [str(interpreter), "-c", "import " + module_name],
        capture_output=True,
        text=True,
        timeout=_TIMEOUT_S,
    )


def test_game_interpreter_cannot_import_taketurn() -> None:
    # Arrange
    game_python = _game_python_path()
    if not game_python.exists():
        pytest.skip(SKIP_REASON)
    # Act
    result = _run_import_probe(game_python, "taketurn")
    # Assert
    assert result.returncode != 0
    assert "ModuleNotFoundError" in result.stderr or "No module named 'taketurn'" in result.stderr


def test_harness_interpreter_can_import_taketurn() -> None:
    # Arrange
    harness_python = _harness_python_path()
    # Act
    result = _run_import_probe(harness_python, "taketurn")
    # Assert
    assert result.returncode == 0


def test_skip_path_when_game_interpreter_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    module_under_test = sys.modules[__name__]
    monkeypatch.setattr(
        module_under_test,
        "_game_python_path",
        lambda: tmp_path / "nope" / "python",
    )
    # Act / Assert
    with pytest.raises(pytest.skip.Exception) as excinfo:
        module_under_test.test_game_interpreter_cannot_import_taketurn()
    assert str(excinfo.value).startswith("ENVIRONMENT_LIMITED:toolchain - ")


def test_game_venv_resolves_to_repo_anchor() -> None:
    # Arrange
    expected = Path(__file__).resolve().parents[3] / ".venv-spike"
    # Act
    actual = GAME_VENV
    # Assert
    assert actual == expected, f"Expected {expected}, got {actual}"

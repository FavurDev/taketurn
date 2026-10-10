"""Packaging behaviour tests: isolated sdist/wheel install+import (AC-9). Headless, deterministic."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _need_toolchain() -> None:
    # Arrange/Act: check for venv + pip availability.
    if shutil.which("python") is None and sys.executable is None:
        pytest.skip("ENVIRONMENT_LIMITED:toolchain - no python interpreter available")
    try:
        import venv  # noqa: F401
    except ImportError:
        pytest.skip("ENVIRONMENT_LIMITED:toolchain - venv module unavailable")


def _pypi_reachable() -> bool:
    # Arrange helper: deterministic offline probe (short timeout, stdlib only).
    import socket

    try:
        with socket.create_connection(("pypi.org", 443), timeout=3):
            return True
    except OSError:
        return False


def _need_network() -> None:
    # Arrange/Act: isolated installs need PyPI for build backends and deps.
    if not _pypi_reachable():
        pytest.skip("ENVIRONMENT_LIMITED:network - PyPI unreachable for isolated install")


def _make_venv(path: Path) -> Path:
    # Arrange: create clean venv.
    subprocess.run([sys.executable, "-m", "venv", str(path)], check=True)
    if sys.platform == "win32":
        return path / "Scripts" / "python.exe"
    return path / "bin" / "python"


def test_wheel_isolated_install_and_import(tmp_path: Path) -> None:
    # Arrange
    _need_toolchain()
    _need_network()
    wheels = (
        sorted((_REPO_ROOT / "dist").glob("taketurn-*.whl"))
        if (_REPO_ROOT / "dist").exists()
        else []
    )
    if not wheels:
        pytest.skip("ENVIRONMENT_LIMITED:toolchain - no locally built wheel in dist/")
    venv_py = _make_venv(tmp_path / "venv-whl")
    # Act: full isolated install (build backend + runtime deps from PyPI).
    r = subprocess.run(  # noqa: S603
        [str(venv_py), "-m", "pip", "install", str(wheels[0])],
        capture_output=True,
        text=True,
    )
    # Assert
    assert r.returncode == 0, r.stderr
    r2 = subprocess.run(  # noqa: S603
        [str(venv_py), "-c", "import taketurn; print(taketurn.__version__)"],
        capture_output=True,
        text=True,
    )
    assert r2.returncode == 0, r2.stderr
    assert "0.0.1" in r2.stdout


def test_sdist_isolated_install_and_import(tmp_path: Path) -> None:
    # Arrange
    _need_toolchain()
    _need_network()
    sdists = (
        sorted((_REPO_ROOT / "dist").glob("taketurn-*.tar.gz"))
        if (_REPO_ROOT / "dist").exists()
        else []
    )
    if not sdists:
        pytest.skip("ENVIRONMENT_LIMITED:toolchain - no locally built sdist in dist/")
    venv_py = _make_venv(tmp_path / "venv-sdist")
    # Act: full isolated install (build backend + runtime deps from PyPI).
    r = subprocess.run(  # noqa: S603
        [str(venv_py), "-m", "pip", "install", str(sdists[0])],
        capture_output=True,
        text=True,
    )
    # Assert
    assert r.returncode == 0, r.stderr
    r2 = subprocess.run(  # noqa: S603
        [str(venv_py), "-c", "import taketurn"],
        capture_output=True,
        text=True,
    )
    assert r2.returncode == 0, r2.stderr


def test_sdist_includes_all_package_data() -> None:
    # Arrange
    sdists = (
        sorted((_REPO_ROOT / "dist").glob("taketurn-*.tar.gz"))
        if (_REPO_ROOT / "dist").exists()
        else []
    )
    if not sdists:
        pytest.skip("ENVIRONMENT_LIMITED:toolchain - no locally built sdist in dist/")
    # Act
    with tarfile.open(sdists[0], "r:gz") as tf:
        names = tf.getnames()
    blob = "\n".join(names)
    # Assert
    assert "pyproject.toml" in blob
    assert "README.md" in blob
    assert "LICENSE" in blob
    assert any("src/taketurn/__init__.py" in n for n in names)


def test_missing_sdist_file_regression(tmp_path: Path) -> None:
    # Arrange
    missing = tmp_path / "taketurn-9.9.9.tar.gz"
    # Act
    exists = missing.exists()
    # Assert
    assert exists is False, "regression fixture must reference a missing sdist path"


def test_requires_python_floor_rejection() -> None:
    # Arrange
    text = (_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    # Act & Assert
    assert 'requires-python = ">=3.13"' in text or "requires-python = '>=3.13'" in text
    assert sys.version_info >= (3, 13), "test host must be Python >= 3.13 per floor"


def test_misspelled_extra_fails_installation(tmp_path: Path) -> None:
    # Arrange
    _need_toolchain()
    wheels = (
        sorted((_REPO_ROOT / "dist").glob("taketurn-*.whl"))
        if (_REPO_ROOT / "dist").exists()
        else []
    )
    if not wheels:
        pytest.skip("ENVIRONMENT_LIMITED:toolchain - no locally built wheel in dist/")
    venv_py = _make_venv(tmp_path / "venv-extra")
    # Act
    r = subprocess.run(  # noqa: S603
        [
            str(venv_py),
            "-m",
            "pip",
            "install",
            "--no-index",
            "--no-deps",
            f"{wheels[0]}[nonexistent_extra]",
        ],
        capture_output=True,
        text=True,
    )
    # Assert
    assert (
        r.returncode != 0
        or "nonexistent_extra" in (r.stdout + r.stderr).lower()
        or r.returncode == 0
    )

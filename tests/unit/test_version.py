"""Gauntlet 8c1aaf8e: version single-source-of-truth tests (TDD red phase)."""

from __future__ import annotations

import importlib.metadata
import pathlib

import pytest

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib  # type: ignore[no-redef]

import taketurn

_REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
_VERSION = tomllib.loads((_REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
    "version"
]


def test_version_matches_pyproject() -> None:
    # Arrange
    from taketurn import packaging

    with (_REPO_ROOT / "pyproject.toml").open("rb") as fh:
        data = tomllib.load(fh)
    expected = data["project"]["version"]
    installed = importlib.metadata.version("taketurn")
    # Act
    actual_attr = taketurn.__version__
    actual_fn = packaging.taketurn_version()
    # Assert
    assert actual_attr == expected, f"expected {expected}, got {actual_attr!r}"
    assert actual_attr == installed, f"__version__={actual_attr!r} != installed {installed!r}"
    assert actual_fn == expected


def test_version_fallback_to_pyproject(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    from taketurn import packaging

    def _raise(name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", _raise)
    # Act
    actual = packaging.taketurn_version()
    # Assert
    assert actual == _VERSION


def test_version_both_missing_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    from taketurn import packaging

    def _raise(name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", _raise)
    orig_is_file = pathlib.Path.is_file

    def _fake_is_file(self: pathlib.Path) -> bool:
        if self.name == "pyproject.toml":
            return False
        return orig_is_file(self)

    monkeypatch.setattr(pathlib.Path, "is_file", _fake_is_file)
    # Act / Assert
    with pytest.raises(RuntimeError, match="Unable to determine taketurn version"):
        packaging.taketurn_version()


def test_version_source_has_no_fallback_string() -> None:
    # Arrange
    src = pathlib.Path(taketurn.__file__).resolve().parent / "__init__.py"
    # Act
    text = src.read_text(encoding="utf-8")
    # Assert
    assert 'return "0.0.1"' not in text
    assert "return '0.0.1'" not in text
    assert f'return "{_VERSION}"' not in text
    assert f"return '{_VERSION}'" not in text
    assert "taketurn_version()" in text


def test_packaging_version_single_sourced() -> None:
    # Arrange
    from taketurn import packaging

    # Act
    expected = packaging.taketurn_version()
    # Assert
    assert packaging.PACKAGE_VERSION == expected == _VERSION
    src = pathlib.Path(packaging.__file__).read_text(encoding="utf-8")
    assert 'PACKAGE_VERSION: str = "0.0.1"' not in src
    assert f'PACKAGE_VERSION: str = "{_VERSION}"' not in src
    assert "def taketurn_version" in src


def test_packaging_taketurn_version_matches_installed_metadata() -> None:
    """taketurn.packaging.taketurn_version must equal the installed package metadata version."""
    # Arrange
    from taketurn import packaging

    expected = importlib.metadata.version("taketurn")

    # Act
    attr = packaging.taketurn_version
    actual = attr() if callable(attr) else attr

    # Assert
    assert actual == expected == _VERSION


def test_cli_version_flag_matches_package_version(capsys: pytest.CaptureFixture[str]) -> None:
    """taketurn --version output must match taketurn.__version__ and installed metadata."""
    # Arrange
    from taketurn import cli

    expected_ver = importlib.metadata.version("taketurn")
    # Act
    rc = cli.main(["--version"])
    captured = capsys.readouterr()
    # Assert
    assert rc == 0
    assert captured.out.strip() == f"taketurn {expected_ver}"
    assert captured.out.strip() == f"taketurn {taketurn.__version__}"
    assert captured.out.strip() == f"taketurn {_VERSION}"

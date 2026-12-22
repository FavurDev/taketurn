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


def test_version_matches_pyproject() -> None:
    # Arrange
    with (_REPO_ROOT / "pyproject.toml").open("rb") as fh:
        data = tomllib.load(fh)
    expected = data["project"]["version"]
    # Act
    actual_attr = taketurn.__version__
    actual_fn = taketurn.get_library_version()
    # Assert
    assert actual_attr == expected == "0.0.1", f"expected 0.0.1, got {actual_attr!r}"
    assert actual_fn == expected


def test_version_fallback_to_pyproject(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    def _raise(name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", _raise)
    # Act
    actual = taketurn.get_library_version()
    # Assert
    assert actual == "0.0.1"


def test_version_both_missing_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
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
        taketurn.get_library_version()


def test_version_source_has_no_fallback_string() -> None:
    # Arrange
    src = pathlib.Path(taketurn.__file__).resolve().parent / "__init__.py"
    # Act
    text = src.read_text(encoding="utf-8")
    # Assert
    assert 'return "0.0.1"' not in text
    assert "return '0.0.1'" not in text
    assert "__version__ = get_library_version()" in text


def test_packaging_version_single_sourced() -> None:
    # Arrange
    import taketurn
    from taketurn import packaging

    # Act
    expected = taketurn.get_library_version()
    # Assert
    assert packaging.PACKAGE_VERSION == expected
    src = pathlib.Path(packaging.__file__).read_text(encoding="utf-8")
    assert 'PACKAGE_VERSION: str = "0.0.1"' not in src
    assert "get_library_version" in src


def test_packaging_taketurn_version_matches_installed_metadata() -> None:
    """taketurn.packaging.taketurn_version must equal the installed package metadata version."""
    # Arrange
    from taketurn import packaging

    expected = importlib.metadata.version("taketurn")

    # Act
    attr = packaging.taketurn_version  # type: ignore[attr-defined]
    actual = attr() if callable(attr) else attr

    # Assert
    assert actual == expected

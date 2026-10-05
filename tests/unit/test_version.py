"""Gauntlet 2431d1eb R1: version consistency tests (red phase)."""

from __future__ import annotations

import importlib.metadata
import pathlib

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
    actual = taketurn.__version__
    # Assert
    assert actual == expected == "0.0.1", f"expected 0.0.1, got {actual!r}"
    assert actual != "0.1.0"


def test_version_fallback_to_pyproject(monkeypatch) -> None:
    # Arrange
    def _raise(name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", _raise)
    # Act
    import taketurn as tt_mod

    src = pathlib.Path(tt_mod.__file__).resolve().parent / "__init__.py"
    text = src.read_text(encoding="utf-8")
    # Assert: fallback constant must be 0.0.1, never 0.1.0
    assert '"0.1.0"' not in text, "fallback 0.1.0 still present"
    assert "0.0.1" in text

"""Gauntlet 8c1aaf8e TEST-A2: pytest testpaths scoped to tests/ (red phase)."""

from __future__ import annotations

from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib  # type: ignore[no-redef]

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_pytest_testpaths_scoped_to_tests() -> None:
    # Arrange
    path = _REPO_ROOT / "pyproject.toml"
    # Act
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    testpaths = data["tool"]["pytest"]["ini_options"]["testpaths"]
    # Assert
    assert testpaths == ["tests"], f"testpaths must equal ['tests'] (AC-2), got {testpaths!r}"

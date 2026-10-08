"""Gauntlet 8c1aaf8e: LICENSE and packaging metadata tests."""

from __future__ import annotations

from pathlib import Path
import zipfile

try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib  # type: ignore[no-redef]

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_license_file_and_metadata_compliant() -> None:
    # Arrange
    lic = _REPO_ROOT / "LICENSE"
    # Act
    content = lic.read_text(encoding="utf-8")
    with (_REPO_ROOT / "pyproject.toml").open("rb") as fh:
        data = tomllib.load(fh)
    proj = data["project"]
    # Assert
    assert "MIT License" in content, "LICENSE must contain MIT License text"
    lic_val = proj.get("license", "")
    assert "MIT" in str(lic_val) or "LICENSE" in str(
        data
    ), "pyproject license must cite MIT/LICENSE"
    assert len(proj.get("authors", [])) >= 1, "at least one author required"
    classifiers = proj.get("classifiers", [])
    assert len(classifiers) >= 5
    assert "Programming Language :: Python :: 3.13" in classifiers


def test_wheel_contains_license() -> None:
    # Arrange
    wheels = sorted((_REPO_ROOT / "dist").glob("taketurn-*.whl"))
    assert wheels, "wheel must exist in dist/"
    # Act
    with zipfile.ZipFile(wheels[-1]) as zf:
        namelist = zf.namelist()
    # Assert
    assert any(
        n.endswith(".dist-info/LICENSE") or n.endswith("/LICENSE") or n == "LICENSE"
        for n in namelist
    ), f"LICENSE missing in wheel namelist: {namelist[:10]}"


def test_project_urls_has_changelog() -> None:
    # Arrange
    path = _REPO_ROOT / "pyproject.toml"
    # Act
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    urls = data["project"]["urls"]
    # Assert
    assert "Changelog" in urls
    assert urls["Changelog"] == "https://github.com/FavurDev/taketurn/blob/main/CHANGELOG.md"


def test_pytest_testpaths_scoped_to_tests() -> None:
    # Arrange
    path = _REPO_ROOT / "pyproject.toml"
    # Act
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    testpaths = data["tool"]["pytest"]["ini_options"]["testpaths"]
    # Assert
    assert testpaths == ["tests"], f"testpaths must equal ['tests'], got {testpaths!r}"


def test_release_tag_aligned_with_project_version() -> None:
    # Arrange
    path = _REPO_ROOT / "pyproject.toml"
    # Act
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    version = data["project"]["version"]
    # Assert
    assert version == "0.0.1", f"project version must be 0.0.1, got {version!r}"
    assert isinstance(version, str) and len(version.split(".")) == 3

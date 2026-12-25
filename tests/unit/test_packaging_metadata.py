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
    assert (
        "Development Status :: 5 - Production/Stable" in classifiers
    ), f"classifiers must include Production/Stable, got {classifiers!r}"
    assert (
        "Development Status :: 4 - Beta" not in classifiers
    ), "classifiers must not retain 4 - Beta after 1.0.0 release"


def test_wheel_contains_license(tmp_path) -> None:
    # Arrange
    from tests.packaging.test_packaging_behaviour import build_isolated_wheel

    wheel_path = build_isolated_wheel(target_dir=tmp_path / "isolated_build")
    # Act
    with zipfile.ZipFile(wheel_path) as zf:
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
    assert version == "1.0.0", f"project version must be 1.0.0, got {version!r}"
    assert isinstance(version, str) and len(version.split(".")) == 3


def test_extras_groups_declared() -> None:
    # Arrange
    path = _REPO_ROOT / "pyproject.toml"
    # Act
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    extras = data["project"]["optional-dependencies"]
    # Assert
    assert extras["mcp"] == ["mcp==2.2.0"]
    assert extras["ttic"] == ["websockets>=13.0,<14.0", "jsonschema>=4.23,<5.0"]
    assert extras["media"] == ["pillow>=12,<13"]
    assert extras["all"] == [
        "mcp==2.2.0",
        "websockets>=13.0,<14.0",
        "jsonschema>=4.23,<5.0",
        "pillow>=12,<13",
    ]


def test_poetry_dependencies_agree_with_project_dependencies() -> None:
    # Arrange
    path = _REPO_ROOT / "pyproject.toml"
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    project_deps = data["project"].get("dependencies", [])
    poetry_deps = data.get("tool", {}).get("poetry", {}).get("dependencies", {})
    # Act
    project_names = {
        dep.split(">=")[0].split("==")[0].split("<")[0].split(";")[0].strip().lower()
        for dep in project_deps
    }
    poetry_runtime_names = {
        name.lower()
        for name, spec in poetry_deps.items()
        if name.lower() != "python" and not (isinstance(spec, dict) and spec.get("optional"))
    }
    # Assert
    assert poetry_runtime_names == project_names, (
        f"[tool.poetry.dependencies] runtime deps {poetry_runtime_names!r} "
        f"must agree with [project].dependencies {project_names!r}"
    )


def test_base_install_requires_no_optional_extras() -> None:
    # Arrange
    path = _REPO_ROOT / "pyproject.toml"
    # Act
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    deps = data["project"]["dependencies"]
    # Assert
    assert deps == ["loguru>=0.7,<0.8"]
    assert not any("mcp" in d for d in deps)


def test_metadata_matches_packaging_constants() -> None:
    # Arrange
    from taketurn import packaging

    # Act
    path = _REPO_ROOT / "pyproject.toml"
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    proj = data["project"]
    extras = proj["optional-dependencies"]
    # Assert
    assert proj["name"] == packaging.PACKAGE_NAME == "taketurn"
    assert proj["version"] == packaging.PACKAGE_VERSION == "1.0.0"
    assert packaging.MCP_PIN in extras["mcp"]
    assert packaging.TTIC_DEP_WEBSOCKETS in extras["ttic"]
    assert packaging.TTIC_DEP_JSONSCHEMA in extras["ttic"]
    assert packaging.BASE_DEP_LOGURU in proj["dependencies"]


def test_build_isolated_wheel_under_tmp_path(tmp_path) -> None:
    # Arrange
    from tests.packaging.test_packaging_behaviour import build_isolated_wheel

    target_dir = tmp_path / "isolated_build"
    target_dir.mkdir()
    # Act
    wheel_path = build_isolated_wheel(target_dir=target_dir)
    # Assert
    import zipfile

    assert str(wheel_path).startswith(str(target_dir)), "wheel must live under tmp_path"
    with zipfile.ZipFile(wheel_path) as zf:
        names = zf.namelist()
    assert any("LICENSE" in n for n in names)
    assert any(n.endswith("METADATA") for n in names)
    assert not list((_REPO_ROOT / "dist").glob("*.whl")) or str(wheel_path).startswith(
        str(target_dir)
    )


def test_packaging_version_single_sourced() -> None:
    # Arrange
    from taketurn import packaging

    # Act
    expected = packaging.taketurn_version()
    # Assert
    assert packaging.PACKAGE_VERSION == expected == "1.0.0"
    src = (_REPO_ROOT / "src" / "taketurn" / "packaging.py").read_text(encoding="utf-8")
    assert 'PACKAGE_VERSION: str = "0.0.1"' not in src
    assert 'PACKAGE_VERSION: str = "1.0.0"' not in src
    assert "def taketurn_version" in src

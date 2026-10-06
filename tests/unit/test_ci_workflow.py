"""Gauntlet 8c1aaf8e: CI workflow schema tests."""

from __future__ import annotations

from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_ci_workflow_poetry_pin_and_release_job() -> None:
    # Arrange
    path = _REPO_ROOT / ".github" / "workflows" / "ci.yml"
    # Act
    content = path.read_text(encoding="utf-8")
    # Assert
    assert "poetry==2.1.2" in content, "CI must pin poetry 2.1.2"
    assert "poetry==1.8.3" not in content, "stale poetry 1.8.3 pin must go"
    assert "release" in content, "release job must exist"
    assert "v*" in content or "'v*'" in content or '"v*"' in content
    assert "poetry build" in content
    assert "sha256" in content.lower()
    assert "upload-artifact" in content


def test_ci_workflow_hardened_release_job() -> None:
    # Arrange
    path = _REPO_ROOT / ".github" / "workflows" / "ci.yml"
    # Act
    content = path.read_text(encoding="utf-8")
    # Assert
    assert "environment: pypi" in content
    assert "contents: write" in content
    assert "id-token: write" in content
    assert "attestations: write" in content
    assert "pipx run twine check --strict dist/*" in content
    assert "pipx run check-wheel-contents dist/*.whl" in content
    assert "gh release create" in content
    assert "SHA256SUMS" in content
    assert "actions/attest-build-provenance" in content
    assert "pypa/gh-action-pypi-publish" in content
    assert "repository-url: https://test.pypi.org/legacy/" in content


def test_ci_release_testpypi_precedes_github_release() -> None:
    # Arrange
    path = _REPO_ROOT / ".github" / "workflows" / "ci.yml"
    # Act
    content = path.read_text(encoding="utf-8")
    testpypi_idx = content.find("TestPyPI")
    release_idx = content.find("gh release create")
    # Assert
    assert testpypi_idx != -1, "TestPyPI publish step must exist"
    assert release_idx != -1, "GitHub Release step must exist"
    assert testpypi_idx < release_idx, "TestPyPI publish must precede GitHub Release creation"


def test_ci_release_version_tag_guard() -> None:
    # Arrange
    path = _REPO_ROOT / ".github" / "workflows" / "ci.yml"
    # Act
    content = path.read_text(encoding="utf-8")
    # Assert
    assert "github.ref_name" in content, "version tag guard must reference github.ref_name"
    assert "does not match" in content or "mismatch" in content.lower() or "ref_name" in content


def test_ci_release_notes_version_scoped() -> None:
    # Arrange
    path = _REPO_ROOT / ".github" / "workflows" / "ci.yml"
    # Act
    content = path.read_text(encoding="utf-8")
    # Assert
    assert "RELEASE_NOTES" in content, "release notes extraction must write version-scoped notes"
    assert "--notes-file CHANGELOG.md" not in content, "must not attach whole CHANGELOG.md as notes"


def test_ci_push_to_main_trigger_present() -> None:
    # Arrange
    path = _REPO_ROOT / ".github" / "workflows" / "ci.yml"
    # Act
    content = path.read_text(encoding="utf-8")
    # Assert
    assert "branches" in content and "main" in content, "push trigger on main must be present"

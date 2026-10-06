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

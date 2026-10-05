"""Gauntlet 2431d1eb R5: CI workflow schema test."""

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

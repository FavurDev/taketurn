"""Contract tests for demos/2048game/taketurn-demo/README.md (GR-166eeb33.1.6)."""

from __future__ import annotations

import re
from pathlib import Path

_DEMO_ROOT = Path(__file__).resolve().parents[2]
_README_PATH = _DEMO_ROOT / "README.md"

_EXPECTED_CLIPS = (
    "scripts.clip_01_blackbox",
    "scripts.clip_02_ttic_setup",
    "scripts.clip_03_mcp_setup",
    "scripts.clip_04_achievement",
    "scripts.clip_05_twist",
    "scripts.clip_06_undo_gameover",
    "scripts.clip_07_package_tour",
    "scripts.clip_08_regression",
    "scripts.clip_09_replay_drift",
    "scripts.clip_10_concurrency",
    "scripts.clip_11_autoplayer",
    "scripts.clip_12_head_to_head",
)

_EXPECTED_LINKS = (
    "../README.md",
    "../../../README.md",
    "../../../docs/index.md",
    "docs/integration-guide.md",
    "docs/findings.md",
)


def test_readme_documents_all_twelve_clips() -> None:
    # Arrange
    text = _README_PATH.read_text(encoding="utf-8")
    # Act
    missing = [clip for clip in _EXPECTED_CLIPS if clip not in text]
    # Assert
    assert missing == [], f"README.md missing clip references: {missing}"


def test_readme_documents_clips_11_and_12_with_seed_7() -> None:
    # Arrange
    text = _README_PATH.read_text(encoding="utf-8")
    lines = text.splitlines()
    # Act
    clip11_lines = [line for line in lines if "scripts.clip_11_autoplayer" in line]
    clip12_lines = [line for line in lines if "scripts.clip_12_head_to_head" in line]
    # Assert
    assert any("--seed 7" in line for line in clip11_lines), (
        f"README.md must document scripts.clip_11_autoplayer with --seed 7; found: {clip11_lines}"
    )
    assert any("--seed 7" in line for line in clip12_lines), (
        f"README.md must document scripts.clip_12_head_to_head with --seed 7; found: {clip12_lines}"
    )


def test_readme_documents_secret_scan_command() -> None:
    # Arrange
    text = _README_PATH.read_text(encoding="utf-8")
    # Act / Assert
    assert "harness.secret_scan" in text
    assert "--phase4" in text


def test_readme_setup_uses_requirements_instrumentation_and_env_override() -> None:
    # Arrange
    text = _README_PATH.read_text(encoding="utf-8")
    # Act / Assert
    assert "requirements-instrumentation.txt" in text
    assert "FAVUR2048_GAME_PYTHON" in text
    assert ".venv-spike" in text
    assert "requirements-spike.txt" not in text


def test_readme_has_no_internal_notes() -> None:
    # Arrange
    text = _README_PATH.read_text(encoding="utf-8")
    forbidden = ("Task 7", "SOW-REQ-015", "see task report")
    # Act
    found = [phrase for phrase in forbidden if phrase in text]
    # Assert
    assert found == [], f"README.md contains internal notes: {found}"


def test_readme_links_resolve() -> None:
    # Arrange
    text = _README_PATH.read_text(encoding="utf-8")
    readme_dir = _README_PATH.parent
    # Act
    targets = re.findall(r"\[[^\]]+\]\(([^)]+)\)", text)
    # Assert
    for expected in _EXPECTED_LINKS:
        assert expected in targets, f"expected link {expected!r} not found in README.md"
        resolved = (readme_dir / expected).resolve()
        assert resolved.exists(), f"link target {expected!r} does not exist at {resolved}"

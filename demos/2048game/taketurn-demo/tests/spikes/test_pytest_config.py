"""R8 red-phase: contract_live deselection must be documented (AC-22)."""

from __future__ import annotations

from pathlib import Path


def test_contract_live_deselection_is_documented() -> None:
    # Arrange
    import tomllib

    root = Path(__file__).resolve().parents[2]
    text = (root / "pyproject.toml").read_text(encoding="utf-8")
    data = tomllib.loads(text)
    # Act
    addopts = data.get("tool", {}).get("pytest", {}).get("ini_options", {}).get("addopts", "")
    # Assert
    if "contract_live" in addopts:
        lines = text.splitlines()
        idx = next(i for i, ln in enumerate(lines) if "addopts" in ln)
        window = lines[max(0, idx - 2) : idx + 2]
        # rationale must be a TOML comment (#) adjacent to addopts, not a marker description
        comments = [ln for ln in window if "#" in ln]
        assert comments, f"contract_live deselected with no rationale comment (red): {window!r}"
        blob = "\n".join(comments).lower()
        assert "contract_live" in blob and (
            "reason" in blob
            or "require" in blob
            or "toolchain" in blob
            or "ttic" in blob
            or "fixture" in blob
        ), f"rationale comment does not name contract_live reason: {blob!r}"
    else:
        assert True  # included in default run -> acceptable

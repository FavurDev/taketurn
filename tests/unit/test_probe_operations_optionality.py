"""Probe operations optionality (Gauntlet 14a66799 Round 2, Test 2)."""

from __future__ import annotations

from pathlib import Path

_REASON = "OPTIONAL_EXTRA:mcp - official mcp SDK required for probe operations"
_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_probe_module_skips_without_mcp() -> None:
    # Arrange
    text = (_REPO_ROOT / "tests" / "test_probe_operations.py").read_text(encoding="utf-8")
    # Act & Assert: module must use canonical importorskip seam
    assert "importorskip" in text, "probe module must use pytest.importorskip for mcp"
    assert _REASON in text, f"probe module must carry reason {_REASON!r}"


def test_taketurn_imports_without_mcp() -> None:
    # Arrange & Act
    import taketurn  # noqa: F401

    # Assert
    text = (_REPO_ROOT / "tests" / "test_probe_operations.py").read_text(encoding="utf-8")
    assert _REASON in text

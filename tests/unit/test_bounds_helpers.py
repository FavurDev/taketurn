"""Gauntlet 2431d1eb R7b: public bounds helpers test."""

from __future__ import annotations

import ast
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]


def test_public_bounds_helpers_eliminate_private_imports() -> None:
    # Arrange
    wf = (_REPO / "src/taketurn/facades/window_facade.py").read_text(encoding="utf-8")
    of = (_REPO / "src/taketurn/facades/observe_facade.py").read_text(encoding="utf-8")
    # Act
    combined = wf + "\n" + of
    tree_w = ast.parse(wf)
    tree_o = ast.parse(of)
    imported = set()
    for tree in (tree_w, tree_o):
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                imported.update(a.name for a in node.names)
    # Assert
    assert "_parse_bounds_value" not in imported
    assert "_bounds_to_dict" not in imported
    assert "parse_bounds" in combined and "bounds_to_dict" in combined

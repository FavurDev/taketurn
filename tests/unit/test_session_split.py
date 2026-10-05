"""Gauntlet 2431d1eb R9: session decomposition test."""

from __future__ import annotations

import ast
from pathlib import Path

_REPO = Path(__file__).resolve().parents[2]


def test_session_components_independently_importable() -> None:
    # Arrange
    # Act
    from taketurn.session_target import SessionTarget as ST2
    from taketurn.resource_ledger import ResourceLedger as RL2
    from taketurn.session_registry import SessionRegistry as SR2
    from taketurn.session import SessionTarget, ResourceLedger, SessionRegistry

    # Assert
    assert SessionTarget is ST2
    assert ResourceLedger is RL2
    assert SessionRegistry is SR2
    st_src = (_REPO / "src/taketurn/session_target.py").read_text(encoding="utf-8")
    rl_src = (_REPO / "src/taketurn/resource_ledger.py").read_text(encoding="utf-8")
    assert "ResourceLedger" not in st_src and "SessionRegistry" not in st_src
    assert "SessionRegistry" not in rl_src
    tree = ast.parse((_REPO / "src/taketurn/session.py").read_text(encoding="utf-8"))
    assert any(isinstance(n, (ast.ImportFrom, ast.Import)) for n in ast.walk(tree))

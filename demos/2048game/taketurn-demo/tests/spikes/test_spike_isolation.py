"""AST isolation scan: no game-side spike file may import taketurn."""

from __future__ import annotations

import ast
from pathlib import Path

GAME_SIDE_DIR = Path("spikes/game_side")


def _find_taketurn_imports(source: str) -> list[int]:
    """Return line numbers of any `import taketurn...` or `from taketurn...` statement."""
    tree = ast.parse(source)
    offending: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "taketurn" or alias.name.startswith("taketurn."):
                    offending.append(node.lineno)
        elif isinstance(node, ast.ImportFrom):
            if node.module is not None and (
                node.module == "taketurn" or node.module.startswith("taketurn.")
            ):
                offending.append(node.lineno)
            elif node.module is None and any(a.name == "taketurn" for a in node.names):
                offending.append(node.lineno)
    return offending


def _scan_directory(root: Path) -> dict[Path, list[int]]:
    """Map each offending file under root to its offending line numbers."""
    result: dict[Path, list[int]] = {}
    if not root.exists():
        return result
    for path in sorted(root.rglob("*.py")):
        offending = _find_taketurn_imports(path.read_text(encoding="utf-8"))
        if offending:
            result[path] = offending
    return result


def test_scanner_flags_seeded_taketurn_import(tmp_path: Path) -> None:
    # Arrange
    tmp = tmp_path / "game_side"
    tmp.mkdir()
    (tmp / "bad.py").write_text(
        "# SPIKE \u2014 Phase 1, throwaway; remove in Phase 9 cleanup\nimport taketurn\n",
        encoding="utf-8",
    )
    (tmp / "worse.py").write_text(
        "from taketurn.window import WindowFacade\n",
        encoding="utf-8",
    )
    # Act
    result = _scan_directory(tmp)
    # Assert
    assert len(result) == 2
    assert (tmp / "bad.py") in result and result[tmp / "bad.py"]
    assert (tmp / "worse.py") in result and result[tmp / "worse.py"]


def test_scanner_accepts_allowed_imports(tmp_path: Path) -> None:
    # Arrange
    tmp = tmp_path / "game_side"
    tmp.mkdir()
    (tmp / "ok.py").write_text(
        "\n".join(
            [
                "import os",
                "import sys",
                "import json",
                "import queue",
                "import threading",
                "from src.game import board",
                "import mcp",
                "from mcp.server import Server",
                "import websockets",
                "from websockets import connect",
                "import pygame",
                ""
            ]
        ),
        encoding="utf-8",
    )
    # Act
    result = _scan_directory(tmp)
    # Assert
    assert result == {}


def test_real_game_side_tree_is_clean() -> None:
    # Arrange
    root = GAME_SIDE_DIR
    # Act
    result = _scan_directory(root)
    # Assert
    assert result == {}


def test_scanner_ignores_text_mentions(tmp_path: Path) -> None:
    # Arrange
    tmp = tmp_path / "game_side"
    tmp.mkdir()
    (tmp / "mentions.py").write_text(
        "\n".join(
            [
                "# this file must not import taketurn",
                'doc = "taketurn is forbidden here"',
                ""
            ]
        ),
        encoding="utf-8",
    )
    # Act
    result = _scan_directory(tmp)
    # Assert
    assert result == {}

"""Verify the MCP tool JSON schemas section of docs/integration-guide.md matches core/tools.py."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

GUIDE_REPO_REL = Path("demos/2048game/taketurn-demo/docs/integration-guide.md")
TOOLS_REPO_REL = Path("demos/2048game/src/instrumentation/core/tools.py")
GAME_ROOT_REL = Path("demos/2048game")


def _repo_root() -> Path:
    resolved = Path(__file__).resolve()
    for ancestor in resolved.parents:
        if (ancestor / GUIDE_REPO_REL).is_file():
            return ancestor
    raise AssertionError(f"repository root containing {GUIDE_REPO_REL} not found from {resolved}")


def _extract_mcp_tool_schemas(guide_text: str) -> dict[str, Any]:
    """Extract and parse the JSON block under ``## MCP tool JSON schemas``."""
    in_section = False
    in_json = False
    lines: list[str] = []
    for raw in guide_text.splitlines():
        stripped = raw.strip()
        if not in_section:
            if stripped == "## MCP tool JSON schemas":
                in_section = True
            continue
        if stripped.startswith("## ") and not in_json:
            break
        if not in_json:
            if stripped == "```json":
                in_json = True
            continue
        if stripped == "```":
            break
        lines.append(raw)
    assert lines, "no ```json block found under '## MCP tool JSON schemas'"
    return json.loads("\n".join(lines))


def _load_registered_tools() -> dict[str, Any]:
    """Load TOOLS from demos/2048game/src/instrumentation/core/tools.py."""
    root = _repo_root()
    game_root = str(root / GAME_ROOT_REL)
    inserted = False
    if game_root not in sys.path:
        sys.path.insert(0, game_root)
        inserted = True
    try:
        mod_name = "_demo_core_tools"
        spec = importlib.util.spec_from_file_location(mod_name, root / TOOLS_REPO_REL)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = module
        try:
            spec.loader.exec_module(module)
            return dict(module.TOOLS)
        finally:
            sys.modules.pop(mod_name, None)
    finally:
        if inserted and game_root in sys.path:
            sys.path.remove(game_root)


def test_guide_mcp_tool_schemas_match_core_tools() -> None:
    # Arrange
    root = _repo_root()
    guide_text = (root / GUIDE_REPO_REL).read_text(encoding="utf-8")
    registered = _load_registered_tools()
    expected = {name: spec.input_schema for name, spec in registered.items()}

    # Act
    documented = _extract_mcp_tool_schemas(guide_text)

    # Assert
    assert set(documented.keys()) == set(expected.keys())
    assert documented == expected

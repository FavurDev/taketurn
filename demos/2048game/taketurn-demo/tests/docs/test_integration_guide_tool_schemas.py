"""Verify docs/integration-guide.md MCP tool schemas and resources match core/tools.py."""

from __future__ import annotations

import contextlib
import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest
from taketurn import TakeTurn
from taketurn.instrument.models import HttpEndpoint

from tests.conformance._launch import (
    GAME_ROOT,
    LaunchError,
    launch_game,
    resolve_game_interpreter,
)

GUIDE_REPO_REL = Path("demos/2048game/taketurn-demo/docs/integration-guide.md")
TOOLS_REPO_REL = Path("demos/2048game/src/instrumentation/core/tools.py")
SCHEMA_REPO_REL = Path("demos/2048game/src/instrumentation/core/schema.py")
GAME_ROOT_REL = Path("demos/2048game")

LAUNCH_TIMEOUT_S = 60.0
ATTACH_TIMEOUT_MS = 15000
CALL_TIMEOUT_MS = 10000
SHUTDOWN_TIMEOUT_S = 5.0


class _SessionTargetDouble:
    """Minimal SessionTarget used only to obtain a session id for live MCP attach."""

    def target_key(self) -> str:
        return "docs-tool-schemas-target"

    def required_capabilities(self) -> frozenset[str]:
        return frozenset()

    async def execute(self, op: Any, payload: Any) -> dict[str, Any]:
        return {}

    async def release(self) -> None:
        return None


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


def _extract_documented_resource_uris(guide_text: str) -> list[str]:
    """Extract resource URIs from the ``### Resources`` markdown table."""
    in_resources = False
    in_fence = False
    uris: list[str] = []
    for raw in guide_text.splitlines():
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            if in_resources:
                continue
        if not in_fence and stripped.startswith("#"):
            if in_resources:
                break
            if stripped == "### Resources":
                in_resources = True
            continue
        if not in_resources or not stripped.startswith("|"):
            continue
        first_cell = stripped.split("|")[1].strip()
        if not first_cell or first_cell == "---" or first_cell == "Resource URI":
            continue
        uris.append(first_cell.strip("`"))
    assert uris, "no resource URIs found under '### Resources' in the integration guide"
    return uris


def _load_registry() -> tuple[dict[str, Any], dict[str, Any]]:
    """Load TOOLS and RESOURCES from demos/2048game/src/instrumentation/core/tools.py."""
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
            return dict(module.TOOLS), dict(module.RESOURCES)
        finally:
            sys.modules.pop(mod_name, None)
    finally:
        if inserted and game_root in sys.path:
            sys.path.remove(game_root)


def _guide_drift(
    guide_text: str,
    expected_tool_names: set[str],
    expected_resource_uris: set[str],
) -> list[str]:
    """Compare documented tool names and resource URIs against expected sets in both directions."""
    documented_schemas = _extract_mcp_tool_schemas(guide_text)
    documented_tool_names = set(documented_schemas.keys())
    documented_resources = set(_extract_documented_resource_uris(guide_text))
    drift: list[str] = []
    for name in sorted(expected_tool_names - documented_tool_names):
        drift.append(f"tool missing from guide: {name}")
    for name in sorted(documented_tool_names - expected_tool_names):
        drift.append(f"tool in guide but not in registry: {name}")
    for uri in sorted(expected_resource_uris - documented_resources):
        drift.append(f"resource URI missing from guide: {uri}")
    for uri in sorted(documented_resources - expected_resource_uris):
        drift.append(f"resource URI in guide but not in registry: {uri}")
    return drift


def test_guide_mcp_tool_schemas_match_core_tools() -> None:
    # Arrange
    root = _repo_root()
    guide_text = (root / GUIDE_REPO_REL).read_text(encoding="utf-8")
    registered_tools, _ = _load_registry()
    expected = {name: spec.input_schema for name, spec in registered_tools.items()}

    # Act
    documented = _extract_mcp_tool_schemas(guide_text)

    # Assert
    assert set(documented.keys()) == set(expected.keys())
    assert documented == expected


def test_guide_tool_names_match_registry_both_directions() -> None:
    # Arrange
    root = _repo_root()
    guide_text = (root / GUIDE_REPO_REL).read_text(encoding="utf-8")
    registered_tools, registered_resources = _load_registry()
    expected_tool_names = set(registered_tools.keys())
    expected_resource_uris = set(registered_resources.keys())

    # Act
    drift = _guide_drift(guide_text, expected_tool_names, expected_resource_uris)
    documented = _extract_mcp_tool_schemas(guide_text)
    documented_names = set(documented.keys())

    # Assert
    extra_in_guide = sorted(documented_names - expected_tool_names)
    missing_from_guide = sorted(expected_tool_names - documented_names)
    assert not extra_in_guide, f"tools in guide but not in registry: {extra_in_guide}"
    assert not missing_from_guide, f"tools in registry but missing from guide: {missing_from_guide}"
    assert drift == [], f"guide drift: {drift}"


def test_guide_resource_uris_match_registry_both_directions() -> None:
    # Arrange
    root = _repo_root()
    guide_text = (root / GUIDE_REPO_REL).read_text(encoding="utf-8")
    _, registered_resources = _load_registry()
    expected = set(registered_resources.keys())

    # Act
    documented = set(_extract_documented_resource_uris(guide_text))

    # Assert
    extra_in_guide = sorted(documented - expected)
    missing_from_guide = sorted(expected - documented)
    assert not extra_in_guide, f"resource URIs in guide but not in registry: {extra_in_guide}"
    assert (
        not missing_from_guide
    ), f"resource URIs in registry but missing from guide: {missing_from_guide}"


def test_seeded_extra_tool_in_guide_copy_is_detected() -> None:
    # Arrange
    root = _repo_root()
    guide_path = root / GUIDE_REPO_REL
    guide_text = guide_path.read_text(encoding="utf-8")
    registered_tools, registered_resources = _load_registry()
    expected_tool_names = set(registered_tools.keys())
    expected_resource_uris = set(registered_resources.keys())
    anchor = (
        '  "get_capabilities": {"type": "object", "properties": {}, "additionalProperties": false}'
    )
    replacement = (
        f"{anchor},\n"
        '  "seeded_extra_tool": {"type": "object", "properties": {}, "additionalProperties": false}'
    )
    mutated = guide_text.replace(anchor, replacement, 1)
    assert mutated != guide_text, "seed mutation did not change the guide text"

    # Act
    drift = _guide_drift(mutated, expected_tool_names, expected_resource_uris)

    # Assert
    assert drift, "expected _guide_drift to report the seeded extra tool"
    assert any(
        "seeded_extra_tool" in item for item in drift
    ), f"seeded tool not named in drift: {drift}"
    assert any(
        "tool in guide but not in registry" in item for item in drift
    ), f"wrong drift direction: {drift}"
    assert guide_path.read_text(encoding="utf-8") == guide_text


def test_removed_tool_from_guide_copy_is_detected() -> None:
    # Arrange
    root = _repo_root()
    guide_path = root / GUIDE_REPO_REL
    guide_text = guide_path.read_text(encoding="utf-8")
    registered_tools, registered_resources = _load_registry()
    expected_tool_names = set(registered_tools.keys())
    expected_resource_uris = set(registered_resources.keys())
    # Remove the trailing comma from the preceding entry along with the last key so JSON stays valid.
    anchor = (
        "  },\n"
        '  "get_capabilities": {"type": "object", "properties": {}, "additionalProperties": false}\n'
        "}"
    )
    mutated = guide_text.replace(anchor, "  }\n}", 1)
    assert mutated != guide_text, "removal mutation did not change the guide text"

    # Act
    drift = _guide_drift(mutated, expected_tool_names, expected_resource_uris)

    # Assert
    assert drift, "expected _guide_drift to report the removed tool"
    assert any(
        "get_capabilities" in item for item in drift
    ), f"removed tool not named in drift: {drift}"
    assert any(
        "tool missing from guide" in item for item in drift
    ), f"wrong drift direction: {drift}"
    assert guide_path.read_text(encoding="utf-8") == guide_text


def test_guide_drift_reports_both_directions_on_synthetic_text() -> None:
    # Arrange
    synthetic_guide = (
        "### Resources\n"
        "\n"
        "| Resource URI | Contents |\n"
        "| --- | --- |\n"
        "| `game://alpha` | Alpha resource. |\n"
        "\n"
        "## MCP tool JSON schemas\n"
        "\n"
        "```json\n"
        "{\n"
        '  "alpha": {"type": "object", "properties": {}, "additionalProperties": false},\n'
        '  "extra": {"type": "object", "properties": {}, "additionalProperties": false}\n'
        "}\n"
        "```\n"
    )
    expected_tool_names = {"alpha", "beta"}
    expected_resource_uris = {"game://alpha", "game://beta"}

    # Act
    drift = _guide_drift(synthetic_guide, expected_tool_names, expected_resource_uris)

    # Assert
    assert "tool missing from guide: beta" in drift
    assert "tool in guide but not in registry: extra" in drift
    assert "resource URI missing from guide: game://beta" in drift
    assert not any("game://alpha" in item for item in drift)


def test_load_registry_returns_tools_and_resources_without_leaking_state() -> None:
    # Arrange
    sys_path_before = list(sys.path)

    # Act
    tools, resources = _load_registry()

    # Assert
    assert isinstance(tools, dict) and tools
    assert isinstance(resources, dict) and resources
    assert "_demo_core_tools" not in sys.modules
    assert sys.path == sys_path_before


def _extract_tools_table_first_cells(guide_text: str) -> list[str]:
    """Extract tool names from the first column of the ``### Tools`` markdown table."""
    in_tools = False
    in_fence = False
    names: list[str] = []
    for raw in guide_text.splitlines():
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            if in_tools:
                continue
        if not in_fence and stripped.startswith("#"):
            if in_tools:
                break
            if stripped == "### Tools":
                in_tools = True
            continue
        if not in_tools or not stripped.startswith("|"):
            continue
        first_cell = stripped.split("|")[1].strip()
        if not first_cell or first_cell == "---" or first_cell.lower() == "tool":
            continue
        names.append(first_cell.strip("`"))
    return names


def test_guide_documents_exactly_ten_tools_and_two_resources() -> None:
    """AC-4: guide documents the exact 10-tool / 2-resource core/tools.py registry."""
    # Arrange
    root = _repo_root()
    guide_text = (root / GUIDE_REPO_REL).read_text(encoding="utf-8")
    registered_tools, registered_resources = _load_registry()

    # Act
    documented = _extract_mcp_tool_schemas(guide_text)
    uris = _extract_documented_resource_uris(guide_text)

    # Assert
    assert len(registered_tools) == 10, f"expected 10 registered tools, got {len(registered_tools)}"
    assert len(registered_resources) == 2, (
        f"expected 2 registered resources, got {len(registered_resources)}"
    )
    assert set(documented.keys()) == set(registered_tools.keys())
    assert {"simulate_move", "get_rules"} <= set(documented.keys())
    assert set(uris) == set(registered_resources.keys())
    assert len(uris) == 2


def test_guide_has_no_eight_tools_prose() -> None:
    """AC-4: stale 'eight tools' prose is replaced and ### Tools lists simulate_move and get_rules."""
    # Arrange
    root = _repo_root()
    guide_text = (root / GUIDE_REPO_REL).read_text(encoding="utf-8")

    # Act
    lowered = guide_text.lower()
    table_tools = _extract_tools_table_first_cells(guide_text)

    # Assert
    assert "eight tools" not in lowered, "stale 'eight tools' prose still present in integration-guide.md"
    assert "ten tools are registered" in lowered, (
        "expected 'ten tools are registered' prose in integration-guide.md"
    )
    assert "get_rules" in table_tools, f"get_rules missing from ### Tools table: {table_tools}"
    assert "simulate_move" in table_tools, (
        f"simulate_move missing from ### Tools table: {table_tools}"
    )


def _load_schema_module() -> Any:
    """Load demos/2048game/src/instrumentation/core/schema.py without leaking sys.path."""
    root = _repo_root()
    game_root = str(root / GAME_ROOT_REL)
    inserted = False
    if game_root not in sys.path:
        sys.path.insert(0, game_root)
        inserted = True
    try:
        mod_name = "_demo_core_schema"
        spec = importlib.util.spec_from_file_location(mod_name, root / SCHEMA_REPO_REL)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = module
        try:
            spec.loader.exec_module(module)
            return module
        finally:
            sys.modules.pop(mod_name, None)
    finally:
        if inserted and game_root in sys.path:
            sys.path.remove(game_root)


def _extract_top_level_object_keys(text: str) -> set[str]:
    """Extract top-level quoted object keys from the first ``{...}`` block in *text*."""
    start = text.find("{")
    assert start != -1, f"no '{{' object literal found in line: {text!r}"
    depth = 0
    in_string = False
    escape = False
    keys: set[str] = set()
    i = start
    while i < len(text):
        ch = text[i]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == "{":
            depth += 1
            i += 1
            continue
        if ch == "}":
            depth -= 1
            i += 1
            if depth == 0:
                break
            continue
        if ch == '"' and depth == 1:
            end = text.find('"', i + 1)
            if end != -1:
                rest = text[end + 1 :].lstrip()
                if rest.startswith(":"):
                    keys.add(text[i + 1 : end])
                i = end + 1
                continue
        if ch == '"':
            in_string = True
        i += 1
    return keys


def _extract_subsection_bullet_line(guide_text: str, heading_prefix: str, bullet_prefix: str) -> str:
    """Return the first bullet line starting with *bullet_prefix* under *heading_prefix*."""
    in_sub = False
    for raw in guide_text.splitlines():
        stripped = raw.strip()
        if not in_sub:
            if stripped.startswith(heading_prefix):
                in_sub = True
            continue
        if stripped.startswith("#"):
            break
        if stripped.startswith(bullet_prefix):
            return stripped
    raise AssertionError(f"bullet {bullet_prefix!r} not found under {heading_prefix!r}")


def _extract_autoplayer_cli_table(guide_text: str) -> dict[str, list[str]]:
    """Return ``{subcommand: [documented --flags]}`` from the ``## Autoplayer CLI`` table."""
    in_section = False
    in_fence = False
    rows: dict[str, list[str]] = {}
    for raw in guide_text.splitlines():
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence and (stripped.startswith("## ") or stripped.startswith("### ")):
            if in_section:
                break
            if stripped in ("## Autoplayer CLI", "### Autoplayer CLI"):
                in_section = True
            continue
        if not in_section or in_fence or not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in stripped.split("|")[1:-1]]
        if len(cells) < 3:
            continue
        subcmd = cells[0].strip("`")
        if not subcmd or subcmd == "---" or subcmd.lower() == "subcommand":
            continue
        flags = re.findall(r"--[a-z0-9][a-z0-9-]*", cells[2])
        rows[subcmd] = flags
    assert rows, "no rows parsed from '## Autoplayer CLI' table in integration-guide.md"
    return rows


def test_guide_simulate_and_rules_output_keys_match_schema() -> None:
    """RF-3a2acf65a04e23916ba3: documented simulate_move/get_rules keys match core/schema.py."""
    # Arrange
    root = _repo_root()
    guide_text = (root / GUIDE_REPO_REL).read_text(encoding="utf-8")
    schema = _load_schema_module()
    expected_rules_keys = set(schema.build_rules().keys())
    empty_grid = [[0] * 4 for _ in range(4)]
    expected_sim_keys = set(
        schema.build_simulate_move(
            "left", True, empty_grid, empty_grid, 0, 0, None, False, 1
        ).keys()
    )

    # Act
    rules_out_line = _extract_subsection_bullet_line(
        guide_text, "### `get_rules`", "- **Output**:"
    )
    sim_in_line = _extract_subsection_bullet_line(
        guide_text, "### `simulate_move`", "- **Input**:"
    )
    sim_out_line = _extract_subsection_bullet_line(
        guide_text, "### `simulate_move`", "- **Output**:"
    )
    doc_rules_keys = _extract_top_level_object_keys(rules_out_line)
    doc_sim_in_keys = _extract_top_level_object_keys(sim_in_line)
    doc_sim_out_keys = _extract_top_level_object_keys(sim_out_line)

    # Assert
    assert doc_rules_keys == expected_rules_keys, (
        f"get_rules output keys drifted from core/schema.py: "
        f"missing={sorted(expected_rules_keys - doc_rules_keys)}, "
        f"extra={sorted(doc_rules_keys - expected_rules_keys)}"
    )
    assert doc_sim_in_keys == {"direction"}, (
        f"simulate_move input keys drifted from core/tools.py: got {sorted(doc_sim_in_keys)}"
    )
    assert doc_sim_out_keys == expected_sim_keys, (
        f"simulate_move output keys drifted from core/schema.py: "
        f"missing={sorted(expected_sim_keys - doc_sim_out_keys)}, "
        f"extra={sorted(doc_sim_out_keys - expected_sim_keys)}"
    )


def test_guide_autoplayer_cli_table_flags_match_parser() -> None:
    """RF-3a2acf65a04e23916ba3: every flag in the Autoplayer CLI table is accepted by build_parser."""
    # Arrange
    from autoplayer.__main__ import build_parser

    root = _repo_root()
    guide_text = (root / GUIDE_REPO_REL).read_text(encoding="utf-8")
    parser = build_parser()
    subparsers_action = next(
        a for a in parser._actions if isinstance(a, argparse._SubParsersAction)
    )
    subcommands = subparsers_action.choices

    # Act
    documented = _extract_autoplayer_cli_table(guide_text)
    drift: list[str] = []
    for subcmd, flags in documented.items():
        if subcmd not in subcommands:
            drift.append(f"unknown subcommand in guide table: {subcmd}")
            continue
        valid_flags: set[str] = set()
        for action in subcommands[subcmd]._actions:
            valid_flags.update(action.option_strings)
        for flag in flags:
            if flag not in valid_flags:
                drift.append(f"{subcmd}: undocumented/unknown flag {flag}")

    # Assert
    assert set(documented.keys()) == set(subcommands.keys()), (
        f"autoplayer subcommands drifted: guide={sorted(documented.keys())}, "
        f"parser={sorted(subcommands.keys())}"
    )
    assert drift == [], f"autoplayer CLI table flags drifted from build_parser(): {drift}"


@pytest.mark.contract_live
def test_live_mcp_tools_list_matches_guide_tool_names(tmp_path: Path) -> None:
    # Arrange
    root = _repo_root()
    guide_text = (root / GUIDE_REPO_REL).read_text(encoding="utf-8")
    guide_tool_names = set(_extract_mcp_tool_schemas(guide_text).keys())
    guide_resource_uris = set(_extract_documented_resource_uris(guide_text))
    interpreter = resolve_game_interpreter()
    storage_root = tmp_path / "taketurn-storage"
    evidence_root = tmp_path / "evidence"
    launch_env = {"FAVUR2048_MCP": "1", "SDL_VIDEODRIVER": "dummy", "SDL_AUDIODRIVER": "dummy"}

    try:
        with launch_game(
            launch_env,
            interpreter=interpreter,
            timeout_s=LAUNCH_TIMEOUT_S,
            cwd=GAME_ROOT,
            evidence_dir=evidence_root,
        ) as handle:
            turn = TakeTurn(storage_root=str(storage_root))
            session_id = turn.sessions.create(_SessionTargetDouble())
            endpoint = HttpEndpoint(url=f"http://127.0.0.1:{handle.port}/mcp")
            turn.instrument.attach_mcp(session_id, endpoint=endpoint, timeout_ms=ATTACH_TIMEOUT_MS)
            try:
                # Act
                tool_descriptors = turn.instrument.list_tools(
                    session_id, timeout_ms=CALL_TIMEOUT_MS
                )
                resource_descriptors = turn.instrument.list_resources(
                    session_id, timeout_ms=CALL_TIMEOUT_MS
                )
                live_tool_names = {d.name for d in tool_descriptors}
                live_resource_uris = {d.uri for d in resource_descriptors}

                # Assert
                assert (
                    live_tool_names == guide_tool_names
                ), f"live tools/list vs guide mismatch: {sorted(live_tool_names ^ guide_tool_names)}"
                assert (
                    live_resource_uris == guide_resource_uris
                ), f"live resources/list vs guide mismatch: {sorted(live_resource_uris ^ guide_resource_uris)}"
            finally:
                with contextlib.suppress(Exception):
                    turn.instrument.detach(session_id)
                with contextlib.suppress(Exception):
                    turn.shutdown(timeout_s=SHUTDOWN_TIMEOUT_S)
    except LaunchError as exc:
        pytest.fail(f"game launch failed: {exc.reason}: {exc}")

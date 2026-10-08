"""Headless README verification suite (Gauntlet 685a9676, RED phase).

Verifies README.md front door per blueprint Unit 2.
Filesystem read-only; no GUI, no subprocess, no network.
"""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
README_PATH = REPO_ROOT / "README.md"
PYPROJECT_PATH = REPO_ROOT / "pyproject.toml"

REQUIRED_SECTIONS = [
    "What is TakeTurn",
    "Key Capabilities",
    "Installation",
    "Quickstart",
    "Running Examples",
    "Running Tests",
    "Architecture and Documentation Map",
    "Error Taxonomy",
    "License",
]

EXPECTED_EXAMPLES = [
    "examples/workflow_1_uninstrumented.py",
    "examples/workflow_2_mcp.py",
    "examples/workflow_3_ttic.py",
    "examples/workflow_4_regression.py",
    "examples/workflow_5_window.py",
    "examples/workflow_6_sequence.py",
]

ALLOWED_PREFIXES = ("docs/", "examples/", "protocol/", "src/", "tests/")
ALLOWED_FILES = ("pyproject.toml", "README.md", "spec.md")


def load_readme_content() -> str:
    """Read README.md text, asserting the file exists."""
    assert README_PATH.is_file(), f"missing README: {README_PATH}"
    return README_PATH.read_text(encoding="utf-8")


def test_readme_exists_and_non_empty():
    # Arrange
    path = README_PATH
    # Act
    assert path.exists(), f"missing README: {path}"
    size = path.stat().st_size
    # Assert
    assert size >= 1000, f"README too small (stub): {size} bytes"


def test_readme_contains_required_sections():
    # Arrange
    text = load_readme_content()
    # Act
    headings = re.findall(r"^##\s+(.+)$", text, flags=re.MULTILINE)
    # Assert
    for section in REQUIRED_SECTIONS:
        assert any(section.lower() in h.lower() for h in headings), f"missing section: {section}"


def test_readme_installation_commands_match_pyproject():
    # Arrange
    text = load_readme_content()
    pyproject = PYPROJECT_PATH.read_bytes()
    # Act
    data = tomllib.loads(pyproject.decode("utf-8"))
    requires = str(data.get("project", {}).get("requires-python", ""))
    has_base = "poetry install" in text
    has_extra = ("poetry install --extras ttic" in text) or ("poetry install -E ttic" in text)
    has_python = (">=3.13" in text) or ("3.13" in text and requires != "")
    # Assert
    assert has_base, "base 'poetry install' command missing"
    assert has_extra, "ttic extra install command missing"
    assert has_python, "Python >=3.13 requirement missing"
    assert "mcp" in text and "loguru" in text, "dependencies mcp/loguru not mentioned"


def test_readme_referenced_relative_paths_exist():
    # Arrange
    text = load_readme_content()
    # Act
    link_targets = re.findall(r"\[([^\]]+)\]\(([^\)]+)\)", text)
    code_refs = re.findall(r"`([a-zA-Z0-9_\-\./\\]+\.[a-zA-Z0-9]+)`", text)
    candidates: list[str] = []
    for _, target in link_targets:
        t = target.strip().split()[0].strip("\"'")
        if t.startswith(("http://", "https://", "mailto:", "#")):
            continue
        if t.startswith(ALLOWED_PREFIXES) or t in ALLOWED_FILES:
            candidates.append(t.rstrip("/"))
    for ref in code_refs:
        if ref.startswith(ALLOWED_PREFIXES) or ref in ALLOWED_FILES:
            if "." not in ref.split("/")[-1]:
                continue
            candidates.append(ref)
    for example in EXPECTED_EXAMPLES:
        if example in text and example not in candidates:
            candidates.append(example)
    # Assert
    missing = [p for p in candidates if not (REPO_ROOT / p).exists()]
    assert not missing, f"Referenced paths in README do not exist: {missing}"
    assert candidates, "no repository paths referenced in README"


def test_readme_quickstart_uses_valid_facade_symbols():
    # Arrange
    import taketurn

    text = load_readme_content()
    # Act
    blocks = re.findall(r"```python(.*?)```", text, flags=re.DOTALL)
    assert blocks, "no python quickstart code block found"
    snippet = max(blocks, key=len)
    tree = ast.parse(snippet)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "taketurn":
            for alias in node.names:
                imported.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "taketurn" or alias.name.startswith("taketurn."):
                    imported.add("taketurn")
    attrs: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            attrs.add(node.attr)
    # Assert
    assert imported, "quickstart must import from taketurn"
    for name in imported:
        if name == "taketurn":
            continue
        assert name in taketurn.__all__, f"imported symbol not in taketurn.__all__: {name}"
    facade_attrs = set(dir(taketurn.TakeTurn))
    for attr in attrs:
        if attr in ("storage_root",):
            continue
        # Only validate known facade verbs; ignore locals like print args
        if attr in (
            "window",
            "observe",
            "sessions",
            "instrument",
            "interact",
            "execute",
            "shutdown",
            "find_windows",
            "attach_window",
            "focus",
            "type",
            "click",
            "capture",
            "close",
        ):
            assert (attr in facade_attrs) or any(
                attr in set(dir(cls))
                for cls in (
                    taketurn.WindowFacade,
                    taketurn.ObserveFacade,
                    taketurn.SessionsFacade,
                    taketurn.InstrumentFacade,
                )
            ), f"unknown facade symbol: {attr}"
    assert "click_mouse" not in attrs and "get_screenshot" not in attrs
    # Negative assertion: invented result-model attributes must be rejected.
    for invented in ("observation.id", "observation.width", "observation.height", "report.status"):
        assert invented not in snippet, f"invented attribute in quickstart: {invented}"
    # Positive assertion: real result-model fields must be present.
    for real in ("observation_id", "client_bounds", "session_id", "already_closed"):
        assert real in attrs, f"real result-model field missing from quickstart: {real}"


def test_readme_pytest_markers_match_pyproject():
    # Arrange
    text = load_readme_content()
    data = tomllib.loads(PYPROJECT_PATH.read_bytes().decode("utf-8"))
    # Act
    raw_markers = data["tool"]["pytest"]["ini_options"]["markers"]
    markers = [m.split(":")[0].strip() for m in raw_markers]
    # Assert
    assert set(markers) == {
        "linux",
        "gui",
        "windows",
        "d3d",
        "contract",
        "interactive",
        "contract_live",
    }, f"unexpected markers: {markers}"
    for marker in markers:
        assert marker in text, f"marker not documented in README: {marker}"

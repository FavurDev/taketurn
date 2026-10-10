"""Headless docs verification suite (Gauntlet cdf49e37, RED phase).

Verifies post-fix docs content via static pathlib + regex + AST analysis.
Filesystem read-only; no GUI, no subprocess, no network, no taketurn imports.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"

TARGET_PAGES = ("sequence.md", "instrument.md", "instrumentation.md")
PROTOCOL_METHODS = ("target_key", "required_capabilities", "execute", "release")


def _read_doc(name: str) -> str:
    path = DOCS_DIR / name
    assert path.is_file(), f"missing docs page: {path}"
    return path.read_text(encoding="utf-8")


def _first_python_block(text: str) -> str:
    # Arrange: find fenced python blocks
    blocks = re.findall(r"```python(.*?)```", text, flags=re.DOTALL)
    assert blocks, "no fenced python code block found"
    # Act: return first block
    return blocks[0]


def _block_defines_target(block: str) -> bool:
    try:
        tree = ast.parse(block)
    except SyntaxError:
        return False
    defined: set[str] = set()
    methods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            defined.add(node.name)
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    methods.add(item.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    defined.add(t.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            defined.add(node.target.id)
    has_double = bool({"DocTarget", "TargetDouble"} & defined) or "target" in defined
    has_methods = set(PROTOCOL_METHODS) <= methods
    has_assignment = re.search(r"(?m)^\s*target\s*=", block) is not None
    return (has_double and has_methods) or (has_assignment and has_methods)


def test_first_code_blocks_define_target() -> None:
    # Arrange
    pages = list(TARGET_PAGES)
    # Act
    results = {}
    for page in pages:
        text = _read_doc(page)
        block = _first_python_block(text)
        results[page] = _block_defines_target(block)
    # Assert
    for page in pages:
        assert results[page], f"first code block in docs/{page} does not define a target double"


def test_ttic_install_commands_agree() -> None:
    # Arrange
    instrument = _read_doc("instrument.md")
    instrumentation = _read_doc("instrumentation.md")
    # Act
    canonical = "pip install taketurn[ttic]"
    has_canonical = canonical in instrument and canonical in instrumentation
    has_poetry_conflict = "poetry install --extras ttic" in instrument
    # Assert
    assert has_canonical, "canonical 'pip install taketurn[ttic]' missing from instrument docs"
    assert (
        not has_poetry_conflict
    ), "conflicting 'poetry install --extras ttic' still in docs/instrument.md"


def test_ttic_listener_starter_inlined() -> None:
    # Arrange
    text = _read_doc("instrumentation.md")
    # Act
    blocks = re.findall(r"```python(.*?)```", text, flags=re.DOTALL)
    # Assert
    assert any(
        "start_ttic_listener(" in b for b in blocks
    ), "start_ttic_listener( starter not inlined"
    joined = "\n".join(blocks)
    assert "ttic_endpoint" in joined, "ttic_endpoint missing from instrumentation.md blocks"
    assert "await_ttic" in joined, "await_ttic missing from instrumentation.md blocks"
    assert ".stop()" in joined, "listener .stop() teardown missing from instrumentation.md blocks"


def test_runs_page_exists_and_linked() -> None:
    # Arrange
    runs_path = DOCS_DIR / "runs.md"
    index_text = _read_doc("index.md")
    # Act
    assert runs_path.is_file(), "docs/runs.md missing"
    runs_text = runs_path.read_text(encoding="utf-8")
    # Assert
    for symbol in ("tt.runs.list", "load", "replay", "compare"):
        assert symbol in runs_text, f"docs/runs.md missing coverage: {symbol}"
    assert re.search(r"\[.*?\]\(runs\.md\)", index_text), "docs/index.md does not link to runs.md"


def test_window_ownership_and_target_contract_documented() -> None:
    # Arrange
    index_text = _read_doc("index.md")
    # Act: collect docs pages reachable from index links
    link_targets = re.findall(r"\[[^\]]+\]\(([^)]+)\)", index_text)
    md_targets = [t.strip().split()[0] for t in link_targets if t.strip().endswith(".md")]
    reachable = {"index.md": index_text}
    for target in md_targets:
        candidate = DOCS_DIR / target
        if candidate.is_file():
            reachable[target] = candidate.read_text(encoding="utf-8")
    joined = "\n".join(reachable.values())
    # Assert
    assert "assume_ownership" in joined, "assume_ownership not documented in reachable docs"
    assert "SessionTarget" in joined, "SessionTarget protocol not documented in reachable docs"
    assert "tt.open" in joined, "tt.open not documented in reachable docs"
    for method in PROTOCOL_METHODS:
        assert method in joined, f"SessionTarget method {method} not documented"


def test_index_one_hop_completeness() -> None:
    # Arrange
    text = _read_doc("index.md")
    # Act & Assert: AC-12 one-hop links to 7 API + 7 guide pages
    for page in (
        "window.md",
        "observe.md",
        "instrument.md",
        "sequence.md",
        "sessions.md",
        "runs.md",
        "regression.md",
    ):
        assert page in text, f"docs/index.md missing API page link: {page}"
    for page in (
        "platform.md",
        "troubleshooting.md",
        "scope.md",
        "non-goals.md",
        "release-conventions.md",
    ):
        assert page in text, f"docs/index.md missing guide page link: {page}"
    assert "ttic" in text.lower(), "docs/index.md missing TTIC authoring guide link"


def test_window_docs_cover_all_13_facade_methods() -> None:
    # Arrange
    text = _read_doc("window.md")
    # Act & Assert: AC-13 all 13 WindowFacade methods documented
    for method in (
        "attach",
        "find_windows",
        "attach_window",
        "bind",
        "bounds",
        "focus",
        "key",
        "type",
        "hotkey",
        "click",
        "drag",
        "scroll",
        "close",
    ):
        assert method in text, f"docs/window.md missing WindowFacade method: {method}"


def test_sessions_docs_current_api_no_deferrals() -> None:
    # Arrange
    text = _read_doc("sessions.md")
    # Act & Assert: AC-14 current API, no stale deferrals
    for symbol in ("create", "get_record", "get_summary", "dispatch", "close", "list"):
        assert symbol in text, f"docs/sessions.md missing session API: {symbol}"
    assert (
        "Phase 2" not in text and "Phase 3" not in text
    ), "stale Phase 2/3 deferral language must go"


def test_regression_module_docstrings_cite_tt_issue_ids() -> None:
    # Arrange
    import ast as _ast
    import re as _re

    reg_dir = REPO_ROOT / "tests" / "regression"
    files = sorted(reg_dir.glob("test_*.py"))
    pattern = _re.compile(r"TT-\d{3}")
    # Act
    missing = []
    for path in files:
        tree = _ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        doc = _ast.get_docstring(tree) or ""
        if not pattern.search(doc):
            missing.append(path.name)
    # Assert
    assert files, "expected regression test files to exist"
    assert missing == [], f"regression modules missing TT-XXX citation: {missing}"

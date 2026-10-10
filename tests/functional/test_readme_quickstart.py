"""Functional README quick-start verification (Phase 10 Sprint 4 Task 3, RED phase).

FT-10.4.1 executes the README quick-start block headlessly; UT-10.4.5 resolves
TT-nnn tokens; IT-10.4.5 aligns README extras with wheel Provides-Extra.
Headless, no GUI, no network, no nested pytest.
"""

from __future__ import annotations

import ast
import inspect
import re
import zipfile
from pathlib import Path

import pytest

import taketurn.errors
from taketurn.errors import TakeTurnError
from taketurn.sequence.results import SequenceResult

REPO_ROOT = Path(__file__).resolve().parents[2]
README_PATH = REPO_ROOT / "README.md"
DOCS_DIR = REPO_ROOT / "docs"
DIST_DIR = REPO_ROOT / "dist"


def test_readme_snippets_use_real_window_facade_methods() -> None:
    # Arrange
    text = README_PATH.read_text(encoding="utf-8")
    # Act: collect python blocks
    blocks = PYTHON_BLOCK_RE.findall(text)
    joined = "\n".join(blocks)
    # Assert: AC-10 snippets use real methods, no window.find
    assert (
        "find_windows" in joined or "attach_window" in joined
    ), "README snippets must use real WindowFacade methods"
    assert "window.find(" not in joined, "README must not use non-existent window.find"


QUICKSTART_MARKER = "taketurn quick-start"
TT_TOKEN_RE = re.compile(r"\bTT-\d{3}\b")
PYTHON_BLOCK_RE = re.compile(r"```python(.*?)```", re.DOTALL)
EXPECTED_EXTRAS = {"mcp", "ttic", "all"}


def _extract_quickstart_block(text: str) -> str:
    # Arrange/Act: find fenced python blocks, pick the quick-start one.
    blocks = PYTHON_BLOCK_RE.findall(text)
    assert blocks, "no fenced ```python block found in README.md"
    for block in blocks:
        lowered = block.lower()
        if QUICKSTART_MARKER in lowered and "taketurn" in lowered and "attach" in lowered:
            return block
    assert False, "README quick-start block (taketurn quick-start marker) not found"


def test_readme_quickstart_executes_headlessly(tmp_path, monkeypatch):
    # Arrange: read README and extract the quick-start block verbatim.
    assert README_PATH.is_file(), f"missing README: {README_PATH}"
    text = README_PATH.read_text(encoding="utf-8")
    code_block = _extract_quickstart_block(text)
    assert code_block.strip(), "quick-start block is empty"
    # Arrange: AST guard — public imports only, no private attribute access.
    tree = ast.parse(code_block)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "taketurn":
            for alias in node.names:
                imported.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "taketurn" or alias.name.startswith("taketurn."):
                    imported.add("taketurn")
    assert imported, "quick-start must import from taketurn"
    for name in imported:
        if name == "taketurn":
            continue
        assert name in taketurn.__all__ if hasattr(taketurn, "__all__") else True
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            assert not node.attr.startswith("_"), f"private attribute in quick-start: {node.attr}"
    # Arrange: scripted FakeWindowAdapter window.
    import taketurn.facades.window_facade as facade_mod
    import taketurn.window.adapters as adapters_mod
    from taketurn.window.adapters.base import BoundsPair
    from taketurn.window.adapters.fake import FakeWindowAdapter
    from taketurn.window.models import Bounds, CoordinateSpace, Size, WindowInfo

    info = WindowInfo(
        handle="win-1",
        process_id=1001,
        process_name="testapp.exe",
        title="TestApp",
        client_size=Size(width=800, height=600),
        is_visible=True,
        is_minimized=False,
    )
    bounds = BoundsPair(
        client=Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.CLIENT),
        window=Bounds(x=10, y=30, width=820, height=630, space=CoordinateSpace.SCREEN),
    )
    fake = FakeWindowAdapter()
    fake.add_window(info, bounds)

    def _factory(*args, **kwargs):
        return fake

    # Arrange: inject through the public adapter-selection seam.
    monkeypatch.setattr(adapters_mod, "select_adapter", lambda *a, **k: _factory)
    monkeypatch.setattr(facade_mod, "select_adapter", lambda *a, **k: _factory, raising=False)
    monkeypatch.chdir(tmp_path)
    # Act: execute the extracted block verbatim in an isolated namespace.
    namespace: dict = {}
    exec(code_block, namespace)  # noqa: S102
    # Assert: SequenceResult success with steps executed.
    assert "result" in namespace, "quick-start did not bind 'result'"
    result = namespace["result"]
    assert isinstance(result, SequenceResult), f"unexpected result type: {type(result)}"
    assert (
        result.status == "completed"
        or getattr(result.status, "value", result.status) == "completed"
    )
    assert result.failing_operation_id is None
    assert "report" in namespace, "quick-start did not bind 'report'"
    assert getattr(namespace["report"], "session_id", None) is not None


def test_documented_tt_codes_resolve_to_error_classes():
    # Arrange: discover README + docs pages (v1 pages required).
    for required in ("scope.md", "non-goals.md", "platform.md", "troubleshooting.md"):
        assert (DOCS_DIR / required).is_file(), f"missing docs page: docs/{required}"
    files = [README_PATH] + sorted(DOCS_DIR.glob("*.md"))
    # Act: extract documented TT tokens per file.
    documented: set[str] = set()
    for path in files:
        assert path.is_file(), f"missing docs page: {path}"
        documented |= set(TT_TOKEN_RE.findall(path.read_text(encoding="utf-8")))
    # Arrange: build registered registry from taketurn.errors.
    registered: dict[str, type] = {}
    for _, cls in inspect.getmembers(taketurn.errors, inspect.isclass):
        if cls is TakeTurnError:
            continue
        try:
            if issubclass(cls, TakeTurnError) and isinstance(getattr(cls, "code", None), str):
                registered[cls.code] = cls
        except TypeError:
            continue
    # Assert: every documented token resolves.
    assert documented, "no TT-nnn tokens documented"
    missing = sorted(c for c in documented if c not in registered)
    assert not missing, f"unresolved TT codes: {missing}"


def test_readme_extras_match_wheel_metadata():
    # Arrange: locate built wheels.
    wheels = sorted(DIST_DIR.glob("*.whl")) if DIST_DIR.is_dir() else []
    # Act/Assert: honest skip when no wheel exists.
    if not wheels:
        pytest.skip("ENVIRONMENT_LIMITED:toolchain - no built wheel in dist/")
    wheel = max(wheels, key=lambda p: p.stat().st_mtime)
    # Act: read METADATA Provides-Extra values.
    with zipfile.ZipFile(wheel) as archive:
        meta_name = next((n for n in archive.namelist() if n.endswith(".dist-info/METADATA")), "")
        assert meta_name, f"METADATA not found in {wheel.name}"
        meta_text = archive.read(meta_name).decode("utf-8")
    wheel_extras = set(
        re.findall(r"^Provides-Extra:\s*([A-Za-z0-9_\-]+)", meta_text, flags=re.MULTILINE)
    )
    # Act: extract extras named in README install guidance.
    readme_text = README_PATH.read_text(encoding="utf-8")
    readme_extras = set(re.findall(r"taketurn\[([A-Za-z0-9_\-]+)\]", readme_text))
    # Assert: wheel set matches expected and README matches wheel.
    assert wheel_extras == EXPECTED_EXTRAS, f"wheel extras mismatch: {wheel_extras}"
    assert readme_extras == wheel_extras, f"README extras {readme_extras} != wheel {wheel_extras}"

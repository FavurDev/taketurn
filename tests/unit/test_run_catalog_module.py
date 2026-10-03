"""Red-phase contract tests for RunCatalog/RunSummary split into sequence/catalog.py.

Blueprint: TEST-01..08 equivalents as AST + behavioral checks (no subprocesses).
All tests must FAIL red until catalog.py exists and package.py is codec-pure.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

_CATALOG = Path("src/taketurn/sequence/catalog.py")
_PACKAGE = Path("src/taketurn/sequence/package.py")


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _taketurn_imports(tree: ast.Module) -> set[str]:
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("taketurn"):
            out.add(node.module)
    return out


# Arrange helper shared: require catalog module present (red if absent).
def _require_catalog_tree() -> ast.Module:
    # Arrange
    if not _CATALOG.exists():
        pytest.fail("src/taketurn/sequence/catalog.py is absent (red phase)")
    # Act
    return _parse(_CATALOG)


def test_catalog_module_exists_and_exports() -> None:
    # Arrange / Act
    tree = _require_catalog_tree()
    # Assert
    src = ast.unparse(tree)
    assert "__all__" in src
    assert "RunSummary" in src
    assert "RunCatalog" in src


def test_package_codec_purity_restored() -> None:
    # Arrange
    tree = _parse(_PACKAGE)
    # Act
    full = _taketurn_imports(tree)
    src = ast.unparse(tree)
    # Assert
    assert "taketurn._logging" not in full
    assert "StorageManager" not in src
    assert "open(" not in src


def test_one_way_dependency_catalog_may_import_package() -> None:
    # Arrange
    catalog_tree = _require_catalog_tree()
    package_tree = _parse(_PACKAGE)
    # Act
    package_src = ast.unparse(package_tree)
    # Assert: package never imports catalog (one-way only)
    assert "catalog" not in package_src
    assert "taketurn.sequence.catalog" not in _taketurn_imports(package_tree)
    # catalog may reference package constants
    assert "taketurn.sequence.package" in _taketurn_imports(catalog_tree)


def test_facade_import_paths_preserved() -> None:
    # Arrange / Act
    from taketurn.sequence.catalog import RunCatalog, RunSummary

    # Assert
    assert RunCatalog is not None
    assert RunSummary is not None


def test_catalog_has_no_json_import() -> None:
    # Arrange
    tree = _require_catalog_tree()
    # Act
    mods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                mods.add(a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module.split(".")[0])
    # Assert
    assert "json" not in mods
    assert "json" not in _taketurn_imports(tree)


def test_catalog_no_module_level_mutable_state() -> None:
    # Arrange
    tree = _require_catalog_tree()
    # Act / Assert: module-level assignments must be UPPER_CASE
    # (__all__ is the immutable dunder export tuple, exempt by convention)
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            if isinstance(node, ast.Assign):
                names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            else:
                names = [node.target.id] if isinstance(node.target, ast.Name) else []
            for name in names:
                if name == "__all__":
                    continue
                assert name == name.upper(), f"mutable module state: {name}"


def test_run_catalog_list_returns_sorted_summaries(tmp_path: Path) -> None:
    # Arrange
    from taketurn.artifacts import StorageManager
    from taketurn.sequence.catalog import RunCatalog
    from taketurn.sequence.evidence import RunPackageWriter
    from taketurn.sequence.model import EvidencePolicy, Interaction, Operation, SequenceLimits
    from taketurn.sequence.package import PackageBuilder
    from taketurn.sequence.results import SequenceResult, StepResult

    storage = StorageManager(tmp_path)

    def _pkg(run_id: str, started: str) -> None:
        inter = Interaction(
            interaction_id="int_abcdef123456",
            session_id="ses_testphase7s2",  # type: ignore[arg-type]
            operations=(
                Operation(
                    operation_id="op_0001", position=1, family="observe", verb="screenshot", args={}
                ),
            ),
            evidence=EvidencePolicy(retention="always"),
            limits=SequenceLimits(),
        )
        res = SequenceResult(
            interaction_id="int_abcdef123456",
            run_id=run_id,
            session_id="ses_testphase7s2",  # type: ignore[arg-type]
            status="completed",
            steps=(
                StepResult(
                    operation_id="op_0001",
                    index=0,
                    family="observe",
                    verb="screenshot",
                    status="ok",
                ),
            ),
        )
        pkg = PackageBuilder.build(inter, res, started, ended_utc=started)
        RunPackageWriter(storage).write(pkg, EvidencePolicy(retention="always"))

    _pkg("run_000000000002", "2026-10-03T10:00:00Z")
    _pkg("run_000000000001", "2026-10-03T09:00:00Z")
    catalog = RunCatalog(storage)
    # Act
    summaries = catalog.list()
    # Assert
    assert len(summaries) == 2
    assert summaries[0].run_id == "run_000000000001"
    assert summaries[1].run_id == "run_000000000002"
    assert summaries[0].status == "completed"


def test_run_catalog_load_valid_package(tmp_path: Path) -> None:
    # Arrange
    from taketurn.artifacts import StorageManager
    from taketurn.sequence.catalog import RunCatalog
    from taketurn.sequence.evidence import RunPackageWriter
    from taketurn.sequence.model import EvidencePolicy, Interaction, Operation, SequenceLimits
    from taketurn.sequence.package import PackageBuilder, RunPackage
    from taketurn.sequence.results import SequenceResult, StepResult

    storage = StorageManager(tmp_path)
    inter = Interaction(
        interaction_id="int_abcdef123456",
        session_id="ses_testphase7s2",  # type: ignore[arg-type]
        operations=(
            Operation(
                operation_id="op_0001", position=1, family="observe", verb="screenshot", args={}
            ),
        ),
        evidence=EvidencePolicy(retention="always"),
        limits=SequenceLimits(),
    )
    res = SequenceResult(
        interaction_id="int_abcdef123456",
        run_id="run_000000000001",
        session_id="ses_testphase7s2",  # type: ignore[arg-type]
        status="completed",
        steps=(
            StepResult(
                operation_id="op_0001",
                index=0,
                family="observe",
                verb="screenshot",
                status="ok",
            ),
        ),
    )
    pkg = PackageBuilder.build(inter, res, "2026-10-03T09:00:00Z", ended_utc="2026-10-03T09:00:01Z")
    RunPackageWriter(storage).write(pkg, EvidencePolicy(retention="always"))
    catalog = RunCatalog(storage)
    # Act
    package = catalog.load("run_000000000001")
    # Assert
    assert isinstance(package, RunPackage)
    assert package.run_id == "run_000000000001"
    assert package.interaction_id == "int_abcdef123456"


def test_run_catalog_load_traversal_rejection() -> None:
    # Arrange
    from unittest.mock import MagicMock

    from taketurn.artifacts import StorageManager
    from taketurn.errors import RunNotFoundError
    from taketurn.sequence.catalog import RunCatalog

    mock_storage = MagicMock(spec=StorageManager)
    catalog = RunCatalog(mock_storage)
    # Act / Assert
    for bad in ["../../etc/passwd", "run_invalid!", "run_short", "run_" + "a" * 40]:
        with pytest.raises(RunNotFoundError):
            catalog.load(bad)
    mock_storage.read_json.assert_not_called()


def test_run_catalog_load_missing_manifest_raises_corrupt(tmp_path: Path) -> None:
    # Arrange
    from taketurn.artifacts import StorageManager
    from taketurn.errors import RunPackageCorruptError
    from taketurn.sequence.catalog import RunCatalog

    storage = StorageManager(tmp_path)
    (tmp_path / "runs" / "run_000000000001").mkdir(parents=True)
    catalog = RunCatalog(storage)
    # Act / Assert
    with pytest.raises(RunPackageCorruptError) as exc:
        catalog.load("run_000000000001")
    assert exc.value.part == "manifest"
    assert exc.value.reason == "manifest_missing"

"""Headless TDD unit and integration tests for Phase 7 catalogue spec and fixtures.

Covers AC-1 through AC-5 from ``registry://pseudocode/phase_7_sprint_1_task_1_code.md``:
- ``CatalogueError`` and ``CAT_ERROR_SLUGS`` in ``harness.errors``
- ``ClipSpec``, ``CLIP_SPECS``, ``get_spec``, and ``RETAINED_CANDIDATES`` in ``harness.catalogue``
- AST no-mutable-containers check on ``harness/catalogue.py``
- Integration load of committed Phase 7 mini RunPackage v1 fixtures via ``TakeTurn.runs.load``
"""

from __future__ import annotations

import ast
import dataclasses
import json
import shutil
from pathlib import Path

import pytest
from taketurn import TakeTurn

from tests.docs.test_integration_guide_commands import (
    EXPECTED_CLIP_ORDER,
    guide_path,
    powershell_clip_blocks,
)

DEMO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "phase7"


def _load_fixture_run_ids() -> tuple[str, ...]:
    """Read all fixture run IDs from ``manifest.json`` in manifest order."""
    manifest = json.loads((FIXTURES_DIR / "manifest.json").read_text(encoding="utf-8"))
    return tuple(
        run_id for package in manifest["packages"] for run_id in package["run_ids"]
    )


FIXTURE_RUN_IDS: tuple[str, ...] = _load_fixture_run_ids()


# ---------------------------------------------------------------------------
# Unit tests — CatalogueError and the CAT slug table (harness/errors.py)
# ---------------------------------------------------------------------------


def test_catalogue_error_attributes() -> None:
    """CatalogueError stores message, reason, and optional context fields."""
    # Arrange
    from harness.errors import CatalogueError, HarnessError

    # Act
    error = CatalogueError(
        "boom",
        reason="frame_missing",
        clip_id="03",
        run_id="run_0000000000a1",
        tt_code="TT-137",
    )

    # Assert
    assert str(error) == "boom"
    assert error.reason == "frame_missing"
    assert error.clip_id == "03"
    assert error.run_id == "run_0000000000a1"
    assert error.tt_code == "TT-137"
    assert isinstance(error, HarnessError)


def test_catalogue_error_optional_context_defaults_to_none() -> None:
    """CatalogueError defaults clip_id, run_id, and tt_code to None."""
    # Arrange
    from harness.errors import CatalogueError

    # Act
    error = CatalogueError("unknown", reason="unknown_clip")

    # Assert
    assert error.clip_id is None
    assert error.run_id is None
    assert error.tt_code is None
    assert error.reason == "unknown_clip"


def test_cat_error_slugs_cover_cat_01_to_16() -> None:
    """CAT_ERROR_SLUGS is an immutable 16-entry tuple covering CAT-01..CAT-16."""
    # Arrange
    from harness.errors import CAT_ERROR_SLUGS

    expected_codes = tuple(f"CAT-{i:02d}" for i in range(1, 17))
    expected_slugs = (
        "unknown_clip",
        "run_not_found",
        "run_not_passed_unlabelled",
        "frame_missing",
        "containment_escape",
        "hash_mismatch",
        "raw_exists",
        "no_screenshots",
        "unfittable_frame_count",
        "media_dependency_missing",
        "size_budget",
        "export_output",
        "duration_out_of_window",
        "probe_failed",
        "source_unreadable",
        "export_input",
    )

    # Act
    codes = tuple(code for code, _slug in CAT_ERROR_SLUGS)
    slugs = tuple(slug for _code, slug in CAT_ERROR_SLUGS)

    # Assert
    assert isinstance(CAT_ERROR_SLUGS, tuple)
    assert len(CAT_ERROR_SLUGS) == 16
    assert codes == expected_codes
    assert slugs == expected_slugs


def test_cat_error_slugs_include_export_input() -> None:
    """T9 (TD-P7S1-4): CAT_ERROR_SLUGS maps CAT-16 to export_input."""
    # Arrange
    from harness.errors import CAT_ERROR_SLUGS

    slugs = dict(CAT_ERROR_SLUGS)

    # Act & Assert
    assert slugs.get("CAT-16") == "export_input"
    assert "export_input" in slugs.values()


# ---------------------------------------------------------------------------
# Unit tests — catalogue data (harness/catalogue.py)
# ---------------------------------------------------------------------------


def test_12_specs_in_order() -> None:
    """CLIP_SPECS is a 12-entry tuple ordered 01..12 with unique IDs."""
    # Arrange
    from harness.catalogue import CLIP_SPECS

    # Act
    ids = tuple(spec.clip_id for spec in CLIP_SPECS)

    # Assert
    assert isinstance(CLIP_SPECS, tuple)
    assert len(CLIP_SPECS) == 12
    assert ids == (
        "01",
        "02",
        "03",
        "04",
        "05",
        "06",
        "07",
        "08",
        "09",
        "10",
        "11",
        "12",
    )
    assert len(set(ids)) == 12


def test_unknown_clip_raises_catalogue_error() -> None:
    """AC-1: get_spec('13') raises CatalogueError(reason='unknown_clip')."""
    # Arrange
    from harness.catalogue import get_spec
    from harness.errors import CatalogueError, HarnessError

    bad_id = "13"

    # Act
    with pytest.raises(CatalogueError) as exc_info:
        get_spec(bad_id)

    # Assert
    assert exc_info.value.reason == "unknown_clip"
    assert exc_info.value.clip_id == "13"
    assert isinstance(exc_info.value, HarnessError)


def test_unknown_clip_empty_string_raises_catalogue_error() -> None:
    """get_spec('') raises CatalogueError(reason='unknown_clip')."""
    # Arrange
    from harness.catalogue import get_spec
    from harness.errors import CatalogueError

    bad_id = ""

    # Act
    with pytest.raises(CatalogueError) as exc_info:
        get_spec(bad_id)

    # Assert
    assert exc_info.value.reason == "unknown_clip"
    assert exc_info.value.clip_id == ""


def test_get_spec_returns_spec_for_each_known_id() -> None:
    """get_spec returns the exact ClipSpec instance from CLIP_SPECS for each ID."""
    # Arrange
    from harness.catalogue import CLIP_SPECS, ClipSpec, get_spec

    # Act & Assert
    for expected in CLIP_SPECS:
        actual = get_spec(expected.clip_id)
        assert actual is expected
        assert isinstance(actual, ClipSpec)


def test_clipspec_is_frozen() -> None:
    """ClipSpec instances are frozen and reject attribute mutation."""
    # Arrange
    from harness.catalogue import get_spec

    spec = get_spec("01")

    # Act & Assert
    with pytest.raises((dataclasses.FrozenInstanceError, AttributeError)):
        spec.min_seconds = 99  # type: ignore[misc]
    assert spec.min_seconds == 30


@pytest.mark.parametrize(
    (
        "clip_id",
        "expected_min",
        "expected_max",
        "expected_policy",
        "expected_run_count",
        "expected_subject",
        "expected_edits",
        "expected_limitations",
    ),
    [
        ("01", 30, 90, "fresh", 1, "gameplay", "none", ()),
        ("02", 30, 90, "fresh", 1, "gameplay", "none", ("F-P6-01",)),
        ("03", 30, 90, "fresh", 1, "gameplay", "none", ()),
        ("04", 30, 90, "fresh", 1, "gameplay", "none", ()),
        ("05", 30, 90, "fresh", 1, "gameplay", "none", ("F-P6-01",)),
        ("06", 30, 90, "fresh", 1, "gameplay", "none", ()),
        ("07", 30, 90, "fresh", 1, "package_tour", "none", ()),
        (
            "08",
            30,
            90,
            "fresh",
            2,
            "gameplay",
            "E1, E2, E3, E4 (tests/generated/EDITS.md)",
            (),
        ),
        ("09", 30, 90, "fresh", 2, "gameplay", "none", ()),
        ("10", 30, 90, "fresh", 2, "gameplay", "none", ()),
        ("11", 30, 180, "retained", 1, "gameplay", "none", ("F-P6-02", "60-move cap")),
        ("12", 30, 90, "retained", 2, "gameplay", "none", ("F-P6-02", "60-move cap")),
    ],
)
def test_windows_preset_policy_run_count_subject_edits_limitations(
    clip_id: str,
    expected_min: int,
    expected_max: int,
    expected_policy: str,
    expected_run_count: int,
    expected_subject: str,
    expected_edits: str,
    expected_limitations: tuple[str, ...],
) -> None:
    """AC-5: Per-clip metadata matches the Phase 7 catalogue specification."""
    # Arrange
    from harness.catalogue import CUT_PRESET, get_spec

    # Act
    spec = get_spec(clip_id)

    # Assert
    assert spec.min_seconds == expected_min
    assert spec.max_seconds == expected_max
    assert spec.preset == CUT_PRESET == "social"
    assert spec.expected_exit == 0
    assert spec.source_policy == expected_policy
    assert spec.run_count == expected_run_count
    assert spec.subject == expected_subject
    assert spec.hand_edits == expected_edits
    assert spec.known_limitations == expected_limitations


def test_commands_equal_guide_powershell_blocks() -> None:
    """AC-2: Spec commands equal the integration guide PowerShell clip blocks verbatim."""
    # Arrange
    from harness.catalogue import CLIP_SPECS

    guide_text = guide_path().read_text(encoding="utf-8")
    blocks = powershell_clip_blocks(guide_text)

    # Act
    commands = tuple(spec.command for spec in CLIP_SPECS)
    bodies = tuple(block.body for block in blocks)

    # Assert
    assert len(blocks) == 12
    assert commands == bodies


def test_order_matches_expected_clip_order() -> None:
    """AC-2: Spec script_module order matches EXPECTED_CLIP_ORDER."""
    # Arrange
    from harness.catalogue import CLIP_SPECS

    # Act
    modules = tuple(spec.script_module.removeprefix("scripts.") for spec in CLIP_SPECS)

    # Assert
    assert modules == EXPECTED_CLIP_ORDER
    assert all(spec.script_module.startswith("scripts.") for spec in CLIP_SPECS)


def test_no_module_level_mutable_containers() -> None:
    """AC-4: harness/catalogue.py contains no module-level mutable container."""
    # Arrange
    catalogue_path = DEMO_ROOT / "harness" / "catalogue.py"
    source = catalogue_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(catalogue_path))
    forbidden_types = (
        ast.List,
        ast.Dict,
        ast.Set,
        ast.ListComp,
        ast.DictComp,
        ast.SetComp,
    )
    forbidden_calls = {"list", "dict", "set"}

    # Act
    violations: list[str] = []
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        for node in ast.walk(stmt):
            if isinstance(node, forbidden_types):
                violations.append(f"line {node.lineno}: {type(node).__name__}")
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in forbidden_calls
            ):
                violations.append(f"line {node.lineno}: call {node.func.id}()")

    # Assert
    assert violations == [], f"Mutable containers at module level: {violations}"


def test_retained_candidates_are_immutable_pairs() -> None:
    """RETAINED_CANDIDATES is a tuple of (clip_id, run_id) pairs with cited Phase 4-6 runs."""
    # Arrange
    from harness.catalogue import RETAINED_CANDIDATES

    # Act
    candidates = RETAINED_CANDIDATES

    # Assert
    assert isinstance(candidates, tuple)
    assert all(
        isinstance(entry, tuple)
        and len(entry) == 2
        and isinstance(entry[0], str)
        and isinstance(entry[1], str)
        for entry in candidates
    )
    assert ("02", "run_4396864306fe37f8") in candidates
    assert ("05", "run_eaba208273ff9f93") in candidates


# ---------------------------------------------------------------------------
# Integration tests — fixture packages through the public facade
# ---------------------------------------------------------------------------


def test_fixture_packages_load_via_public_facade(tmp_path: Path) -> None:
    """AC-3: Every committed fixture package loads through a real TakeTurn on tmp storage."""
    # Arrange
    storage_root = tmp_path / "store"
    shutil.copytree(FIXTURES_DIR, storage_root)
    turn = TakeTurn(storage_root=storage_root)

    # Act & Assert
    try:
        loaded_ids: list[str] = []
        for run_id in FIXTURE_RUN_IDS:
            package = turn.runs.load(run_id)
            assert package.run_id == run_id
            loaded_ids.append(package.run_id)
        assert len(FIXTURE_RUN_IDS) == 6
        assert tuple(loaded_ids) == FIXTURE_RUN_IDS
    finally:
        turn.shutdown()


def test_fixture_manifest_lists_five_packages_and_six_run_ids() -> None:
    """Committed fixture manifest.json matches schema phase7-fixtures/1."""
    # Arrange
    manifest = json.loads((FIXTURES_DIR / "manifest.json").read_text(encoding="utf-8"))

    # Act
    packages = manifest["packages"]
    package_ids = tuple(pkg["id"] for pkg in packages)
    all_run_ids = tuple(run_id for pkg in packages for run_id in pkg["run_ids"])

    # Assert
    assert manifest["schema"] == "phase7-fixtures/1"
    assert len(packages) == 5
    assert len(all_run_ids) == 6
    assert package_ids == (
        "blackbox",
        "instrumented",
        "failed-tt137",
        "two-run",
        "zero-screenshot",
    )


# ---------------------------------------------------------------------------
# Regression test — existing harness.errors hierarchy unchanged
# ---------------------------------------------------------------------------


def test_existing_harness_error_hierarchy_unchanged() -> None:
    """Appending CatalogueError preserves every existing HarnessError subclass."""
    # Arrange
    from harness.errors import (
        AttachError,
        CatalogueError,
        HarnessBuildError,
        HarnessConfigError,
        HarnessError,
        InstrumentError,
        LaunchError,
        PortLineError,
    )

    existing_classes = (
        HarnessConfigError,
        HarnessBuildError,
        LaunchError,
        PortLineError,
        AttachError,
        InstrumentError,
    )

    # Act & Assert
    for cls in existing_classes:
        assert issubclass(cls, HarnessError)
    assert issubclass(CatalogueError, HarnessError)
    assert HarnessError("m", reason="r").reason == "r"

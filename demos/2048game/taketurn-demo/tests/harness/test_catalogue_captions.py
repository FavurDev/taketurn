"""Headless TDD unit tests for Phase 7 TimelineCaptioner (``harness.captions``).

Covers AC-1 through AC-9 and edge cases (T1-T20) from
``registry://pseudocode/phase_7_sprint_1_task_3_code.md``:
- Caption grammar for blackbox, instrumented, failed TT-137, and two-run fixtures
- One caption per screenshot label in operation order with no extra keys
- ``derive_stop_reason`` variants (PASSED, FAILED TT-137 F-P6-01, 60-move cap)
- Determinism (identical input yields identical bytes) and non-mutation
- Error paths (``no_screenshots``, ``unsupported_package_schema``)
- AST purity scan (no forbidden imports, no module-level mutable containers)
"""

from __future__ import annotations

import ast
import copy
import json
from pathlib import Path
from typing import Any

import pytest

from harness.catalogue import get_spec
from harness.errors import CatalogueError, HarnessError

DEMO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures" / "phase7"

_PACKAGE_PARTS: tuple[str, ...] = (
    "manifest",
    "operations",
    "steps",
    "timeline",
    "instrumentation",
    "diagnostics",
)


def _load_documents(run_id: str) -> dict[str, Any]:
    """Load a committed fixture run directory into a six-part documents mapping."""
    run_dir = FIXTURES_DIR / "runs" / run_id
    return {
        part: json.loads((run_dir / f"{part}.json").read_text(encoding="utf-8"))
        for part in _PACKAGE_PARTS
    }


# ---------------------------------------------------------------------------
# Unit tests — grammar (AC-1, AC-4, AC-5)
# ---------------------------------------------------------------------------


def test_instrumented_fixture_captions_contain_step_action_and_state() -> None:
    """T1 (AC-1): Instrumented fixture captions include step, action, and nearest get_state."""
    # Arrange
    from harness.captions import derive_captions

    docs = _load_documents("run_0000000000a2")
    spec = get_spec("02")

    # Act
    captions = derive_captions(docs, spec)

    # Assert
    assert list(captions) == ["before_state", "after_state"]
    assert (
        captions["before_state"] == "Clip 02 · step 1/3 · screenshot · Move 3 · Score 120 · Max 64"
    )
    assert captions["after_state"] == "Clip 02 · step 3/3 · get_state · Move 3 · Score 120 · Max 64"
    for caption in captions.values():
        assert "step " in caption
        assert "Move 3" in caption
        assert "Score 120" in caption
        assert "Max 64" in caption


def test_blackbox_fixture_captions() -> None:
    """T2 (AC-4): Blackbox fixture captions contain Clip ID, step, and action only."""
    # Arrange
    from harness.captions import derive_captions

    docs = _load_documents("run_0000000000a1")
    spec = get_spec("01")

    # Act
    captions = derive_captions(docs, spec)

    # Assert
    assert list(captions) == ["frame_0", "frame_1"]
    assert captions["frame_0"] == "Clip 01 · step 1/2 · screenshot"
    assert captions["frame_1"] == "Clip 01 · step 2/2 · screenshot"
    for caption in captions.values():
        assert "Move " not in caption
        assert "fail " not in caption
        assert "pass " not in caption


def test_failed_tt137_fixture_captions() -> None:
    """T3 (AC-4): Failed TT-137 fixture appends fail TT-137 after the failing step."""
    # Arrange
    from harness.captions import derive_captions

    docs = _load_documents("run_0000000000a3")
    spec = get_spec("02")

    # Act
    captions = derive_captions(docs, spec)

    # Assert
    assert list(captions) == ["pre_failure", "post_failure"]
    assert captions["pre_failure"] == "Clip 02 · step 1/3 · screenshot"
    assert captions["post_failure"] == "Clip 02 · step 3/3 · get_state · fail TT-137"


def test_two_run_fixtures_captioned_in_order() -> None:
    """T4 (AC-4, AC-5): Two-run fixtures caption each run in order with expected grammar."""
    # Arrange
    from harness.captions import derive_captions

    docs_a = _load_documents("run_0000000000a4")
    docs_b = _load_documents("run_0000000000a5")
    spec = get_spec("09")

    # Act
    captions_a = derive_captions(docs_a, spec)
    captions_b = derive_captions(docs_b, spec)
    combined = {**captions_a, **captions_b}

    # Assert
    assert list(captions_a) == ["run_a_frame"]
    assert list(captions_b) == ["run_b_frame"]
    assert list(combined) == ["run_a_frame", "run_b_frame"]
    assert combined["run_a_frame"] == "Clip 09 · step 1/1 · screenshot"
    assert combined["run_b_frame"] == "Clip 09 · step 1/1 · screenshot"


@pytest.mark.parametrize(
    "run_id",
    ["run_0000000000a1", "run_0000000000a2", "run_0000000000a3"],
)
def test_one_caption_per_screenshot_label_no_extra_keys(run_id: str) -> None:
    """T5 (AC-5): One caption per screenshot label in operation order, with no extra keys."""
    # Arrange
    from harness.captions import derive_captions

    docs = _load_documents(run_id)
    spec = get_spec("02")
    screenshot_ops = sorted(
        (
            op
            for op in docs["operations"]["items"]
            if op.get("family") == "observe" and op.get("verb") == "screenshot"
        ),
        key=lambda op: op.get("position", 0),
    )
    expected_labels = [
        str(op.get("label") or (op.get("args") or {}).get("label") or op["operation_id"])
        for op in screenshot_ops
    ]

    # Act
    captions = derive_captions(docs, spec)

    # Assert
    assert list(captions) == expected_labels
    assert len(captions) == len(expected_labels)
    assert set(captions) == set(expected_labels)


def test_label_fallback_uses_operation_id() -> None:
    """T6 (AC-5): Missing op.label and args.label fall back to operation_id."""
    # Arrange
    from harness.captions import derive_captions

    docs = copy.deepcopy(_load_documents("run_0000000000a1"))
    for op in docs["operations"]["items"]:
        if op.get("family") == "observe" and op.get("verb") == "screenshot":
            op["label"] = None
            if isinstance(op.get("args"), dict):
                op["args"].pop("label", None)
    spec = get_spec("01")

    # Act
    captions = derive_captions(docs, spec)

    # Assert
    assert list(captions) == ["op_0001", "op_0002"]
    assert captions["op_0001"] == "Clip 01 · step 1/2 · screenshot"
    assert captions["op_0002"] == "Clip 01 · step 2/2 · screenshot"


# ---------------------------------------------------------------------------
# Unit tests — stop reason (AC-2, AC-6)
# ---------------------------------------------------------------------------


def test_stop_reason_passed_for_completed_blackbox() -> None:
    """T7 (AC-6): Completed package without 60-move cap returns PASSED."""
    # Arrange
    from harness.captions import derive_stop_reason

    docs = _load_documents("run_0000000000a1")
    spec = get_spec("01")

    # Act
    reason = derive_stop_reason(docs, spec)

    # Assert
    assert reason == "PASSED"


def test_stop_reason_failed_tt137_with_f_p6_01() -> None:
    """T8 (AC-2): Failed TT-137 fixture with F-P6-01 spec returns FAILED: TT-137 ... (F-P6-01)."""
    # Arrange
    from harness.captions import derive_stop_reason

    docs = _load_documents("run_0000000000a3")
    spec = get_spec("02")

    # Act
    reason = derive_stop_reason(docs, spec)

    # Assert
    assert reason == "FAILED: TT-137 get_state (F-P6-01)"
    assert reason.startswith("FAILED: TT-137 ")
    assert reason.endswith("(F-P6-01)")


def test_stop_reason_60_move_cap() -> None:
    """T9 (AC-6): Completed package with 60-move cap limitation returns STOPPED: 60-move cap."""
    # Arrange
    from dataclasses import replace

    from harness.captions import derive_stop_reason

    docs = _load_documents("run_0000000000a1")
    spec = replace(get_spec("11"), known_limitations=("60-move cap",))

    # Act
    reason = derive_stop_reason(docs, spec)

    # Assert
    assert reason == "STOPPED: 60-move cap"


def test_stop_reason_failed_without_limitation_id_omits_parenthetical() -> None:
    """T10 (AC-6): Failed package with no F- limitation omits the parenthetical suffix."""
    # Arrange
    from harness.captions import derive_stop_reason

    docs = _load_documents("run_0000000000a3")
    spec = get_spec("01")

    # Act
    reason = derive_stop_reason(docs, spec)

    # Assert
    assert reason == "FAILED: TT-137 get_state"
    assert "(" not in reason


def test_stop_reason_zero_screenshot_failed_package_does_not_raise() -> None:
    """T11 (AC-6): Zero-screenshot failed package still produces a FAILED stop reason."""
    # Arrange
    from harness.captions import derive_stop_reason

    docs = _load_documents("run_0000000000a6")
    spec = get_spec("02")

    # Act
    reason = derive_stop_reason(docs, spec)

    # Assert
    assert isinstance(reason, str)
    assert reason.startswith("FAILED: ")
    assert reason.endswith("(F-P6-01)")


# ---------------------------------------------------------------------------
# Unit tests — errors and purity (AC-3, AC-7, AC-8, AC-9)
# ---------------------------------------------------------------------------


def test_zero_screenshot_package_raises_no_screenshots() -> None:
    """T12 (AC-3): Zero-screenshot package raises CatalogueError(reason='no_screenshots')."""
    # Arrange
    from harness.captions import derive_captions

    docs = _load_documents("run_0000000000a6")
    spec = get_spec("02")

    # Act
    with pytest.raises(CatalogueError) as exc_info:
        derive_captions(docs, spec)

    # Assert
    assert exc_info.value.reason == "no_screenshots"
    assert exc_info.value.clip_id == "02"
    assert exc_info.value.run_id == "run_0000000000a6"
    assert isinstance(exc_info.value, HarnessError)


def test_unsupported_schema_raises() -> None:
    """T13 (AC-8): Non-v1 package_schema_version raises unsupported_package_schema."""
    # Arrange
    from harness.captions import derive_captions, derive_stop_reason

    docs = copy.deepcopy(_load_documents("run_0000000000a1"))
    docs["manifest"]["package_schema_version"] = 2
    spec = get_spec("01")

    # Act & Assert — derive_captions
    with pytest.raises(CatalogueError) as cap_exc:
        derive_captions(docs, spec)
    assert cap_exc.value.reason == "unsupported_package_schema"
    assert cap_exc.value.clip_id == "01"
    assert cap_exc.value.run_id == "run_0000000000a1"

    # Act & Assert — derive_stop_reason
    with pytest.raises(CatalogueError) as stop_exc:
        derive_stop_reason(docs, spec)
    assert stop_exc.value.reason == "unsupported_package_schema"


def test_determinism_identical_bytes() -> None:
    """T14 (AC-7): Identical input yields identical JSON bytes and stop reason."""
    # Arrange
    from harness.captions import derive_captions, derive_stop_reason

    docs = _load_documents("run_0000000000a2")
    spec = get_spec("02")

    # Act
    first = derive_captions(docs, spec)
    second = derive_captions(docs, spec)
    bytes_first = json.dumps(first, ensure_ascii=False)
    bytes_second = json.dumps(second, ensure_ascii=False)
    reason_first = derive_stop_reason(docs, spec)
    reason_second = derive_stop_reason(docs, spec)

    # Assert
    assert first == second
    assert bytes_first == bytes_second
    assert list(first) == list(second)
    assert reason_first == reason_second


def test_module_has_no_forbidden_imports_or_mutable_globals() -> None:
    """T15 (AC-9): harness/captions.py has only allowed imports and no mutable globals."""
    # Arrange
    captions_path = DEMO_ROOT / "harness" / "captions.py"
    source = captions_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(captions_path))
    allowed_imports = {"__future__", "typing", "collections.abc", "harness.errors"}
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
    mutable_violations: list[str] = []
    imported_modules: set[str] = set()
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        for node in ast.walk(stmt):
            if isinstance(node, forbidden_types):
                mutable_violations.append(f"line {node.lineno}: {type(node).__name__}")
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in forbidden_calls
            ):
                mutable_violations.append(f"line {node.lineno}: call {node.func.id}()")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    imported_modules.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module is not None:
                imported_modules.add(node.module)

    # Assert
    assert mutable_violations == [], f"Mutable containers at module level: {mutable_violations}"
    assert (
        imported_modules <= allowed_imports
    ), f"Forbidden imports: {imported_modules - allowed_imports}"
    assert "taketurn" not in imported_modules
    assert "harness.catalogue" not in imported_modules


# ---------------------------------------------------------------------------
# Unit tests — edge cases and purity (T16-T20)
# ---------------------------------------------------------------------------


def test_duplicate_screenshot_labels_collapse_to_last() -> None:
    """T16: Duplicate screenshot labels collapse to one key, last in operation order wins."""
    # Arrange
    from harness.captions import derive_captions

    docs = copy.deepcopy(_load_documents("run_0000000000a1"))
    for op in docs["operations"]["items"]:
        if op.get("family") == "observe" and op.get("verb") == "screenshot":
            op["args"]["label"] = "frame"
    spec = get_spec("01")

    # Act
    captions = derive_captions(docs, spec)

    # Assert
    assert list(captions) == ["frame"]
    assert captions["frame"] == "Clip 01 · step 2/2 · screenshot"


def test_screenshot_first_operation_renders_screenshot_action() -> None:
    """T17: Screenshot as the first operation renders 'screenshot' as its action."""
    # Arrange
    from harness.captions import derive_captions

    docs = copy.deepcopy(_load_documents("run_0000000000a1"))
    spec = get_spec("01")

    # Act
    captions = derive_captions(docs, spec)

    # Assert
    assert captions["frame_0"] == "Clip 01 · step 1/2 · screenshot"


def test_get_state_failed_step_produces_no_state_segments() -> None:
    """T18: A failed get_state step is ignored for state segments and emits fail code."""
    # Arrange
    from harness.captions import derive_captions

    docs = copy.deepcopy(_load_documents("run_0000000000a2"))
    for step in docs["steps"]["items"]:
        if step["index"] == 1:
            step["status"] = "failed"
            step["error_code"] = "TT-137"
    spec = get_spec("02")

    # Act
    captions = derive_captions(docs, spec)

    # Assert
    assert "Move " not in captions["before_state"]
    assert "Move " not in captions["after_state"]
    assert captions["after_state"] == "Clip 02 · step 3/3 · get_state · fail TT-137"


def test_stop_reason_unknown_status_raises_unsupported_schema() -> None:
    """T19 (AC-8): Unknown manifest.status raises CatalogueError(reason='unsupported_package_schema')."""
    # Arrange
    from harness.captions import derive_stop_reason

    docs = copy.deepcopy(_load_documents("run_0000000000a1"))
    docs["manifest"]["status"] = "cancelled"
    spec = get_spec("01")

    # Act
    with pytest.raises(CatalogueError) as exc_info:
        derive_stop_reason(docs, spec)

    # Assert
    assert exc_info.value.reason == "unsupported_package_schema"


def test_derive_captions_does_not_mutate_package() -> None:
    """T20: derive_captions and derive_stop_reason do not mutate the input package dict."""
    # Arrange
    from harness.captions import derive_captions, derive_stop_reason

    docs = _load_documents("run_0000000000a2")
    snapshot = json.dumps(docs, sort_keys=True)
    spec = get_spec("02")

    # Act
    derive_captions(docs, spec)
    derive_stop_reason(docs, spec)

    # Assert
    assert json.dumps(docs, sort_keys=True) == snapshot


# ---------------------------------------------------------------------------
# Phase 7 Sprint 3 Task 3 — committed-raw caption derivation (AC-1, T1-T2)
# ---------------------------------------------------------------------------


def test_committed_raw_captions_match_committed_cut_captions_byte_for_byte(
    tmp_path: Path,
) -> None:
    """T1 (AC-1): Captions derived from committed raws match committed cuts byte-for-byte."""
    # Arrange
    from harness.captions import derive_captions, derive_stop_reason
    from harness.cuts import CAPTIONS_SCHEMA
    from harness.rawcopy import (
        RawSource,
        load_caption_package,
        try_read_json,
        write_json_lf,
    )

    clip_ids = tuple(f"{i:02d}" for i in range(1, 10))

    # Act & Assert
    for clip_id in clip_ids:
        raw_dir = DEMO_ROOT / "clips" / "raw" / f"clip-{clip_id}"
        cut_captions_path = DEMO_ROOT / "clips" / "cuts" / f"clip-{clip_id}.captions.json"
        spec = get_spec(clip_id)

        package = load_caption_package(raw_dir)
        captions = derive_captions(package, spec)
        stop_reason = derive_stop_reason(package, spec)
        raw_payload = try_read_json(raw_dir / "SOURCE.json")
        assert isinstance(raw_payload, dict), f"clip {clip_id}: SOURCE.json unreadable"
        raw = RawSource.from_dict(raw_payload, raw_dir=raw_dir)
        payload = {
            "schema": CAPTIONS_SCHEMA,
            "clip_id": clip_id,
            "run_ids": list(raw.run_ids),
            "captions": dict(captions),
            "stop_reason": stop_reason,
        }
        out_path = tmp_path / f"clip-{clip_id}.captions.json"
        write_json_lf(out_path, payload)

        assert (
            out_path.read_bytes() == cut_captions_path.read_bytes()
        ), f"clip {clip_id}: re-derived captions differ from committed {cut_captions_path.name}"


def test_loader_reads_only_the_raw_directory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T2 (AC-1): load_caption_package reads only the raw clip directory, never .taketurn/."""
    # Arrange
    from harness.rawcopy import load_caption_package

    forbidden_root = (DEMO_ROOT / ".taketurn").resolve()
    real_read_text = Path.read_text
    real_read_bytes = Path.read_bytes
    real_open = Path.open

    def _guard(path: Path) -> None:
        resolved = path.resolve()
        if resolved == forbidden_root or resolved.is_relative_to(forbidden_root):
            raise AssertionError(f"Unexpected read under .taketurn/: {resolved}")

    def _guarded_read_text(self: Path, *args: Any, **kwargs: Any) -> str:
        _guard(self)
        return real_read_text(self, *args, **kwargs)

    def _guarded_read_bytes(self: Path) -> bytes:
        _guard(self)
        return real_read_bytes(self)

    def _guarded_open(self: Path, *args: Any, **kwargs: Any) -> Any:
        _guard(self)
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _guarded_read_text)
    monkeypatch.setattr(Path, "read_bytes", _guarded_read_bytes)
    monkeypatch.setattr(Path, "open", _guarded_open)

    # Act
    package = load_caption_package(DEMO_ROOT / "clips" / "raw" / "clip-01")

    # Assert
    assert "manifest" in package
    assert "operations" in package
    assert "steps" in package

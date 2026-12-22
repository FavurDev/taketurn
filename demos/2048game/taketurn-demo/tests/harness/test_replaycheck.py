"""Headless unit tests for harness.replaycheck (Phase 5 Sprint 3 Task 1, AC-1, AC-2)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest

from harness.secret_scan import mask_value
from tests.harness.test_private_import_scan import scan_source

_DEMO_ROOT = Path(__file__).resolve().parents[2]
_REPLAYCHECK_PATH = _DEMO_ROOT / "harness" / "replaycheck.py"

_PHASE4_EXPORTS: frozenset[str] = frozenset(
    {
        "DEFAULT_KNOWN_SECRET_ENV",
        "DEFAULT_ROOTS",
        "EXIT_CLEAN",
        "EXIT_CONTROL_MISSED",
        "EXIT_HIT",
        "LABEL_ACHIEVEMENT",
        "LABEL_FINAL",
        "LABEL_GAME_OVER",
        "LABEL_SETUP",
        "LABEL_START",
        "RUN_RECORD_SCHEMA",
        "AssertionFailure",
        "AttachError",
        "BuildContext",
        "GameEnv",
        "GameProcess",
        "HarnessBuildError",
        "HarnessConfig",
        "HarnessConfigError",
        "HarnessError",
        "InstrumentBinding",
        "InstrumentError",
        "LaunchError",
        "LaunchMode",
        "PortLineError",
        "RegenTransformError",
        "RunRecord",
        "ScanHit",
        "ScanReport",
        "ScriptContext",
        "TeardownReport",
        "TRANSFORM_VERSION",
        "ThrowawayBuildError",
        "TticPrep",
        "attach_game",
        "bind_instrument",
        "bounded_teardown",
        "build_parser",
        "ensure_game_env",
        "label_move",
        "label_undo",
        "launch_game",
        "load_config",
        "mask_value",
        "mcp_connect",
        "parse_args",
        "parse_port_line",
        "prepare_build",
        "print_run_lines",
        "repoint",
        "require_interactive_desktop",
        "run_script",
        "scan_outputs",
        "ttic_prepare",
        "write_run_record",
    }
)


@dataclass(frozen=True)
class _FakeStep:
    """Duck-typed StepResult double for headless replaycheck tests."""

    index: int
    family: str
    verb: str
    operation_id: str
    value: object


@dataclass(frozen=True)
class _FakeOperation:
    """Duck-typed PackagedOperation double for headless replaycheck tests."""

    operation_id: str
    family: str
    verb: str
    args: dict[str, object]


@dataclass(frozen=True)
class _FakePackage:
    """Duck-typed RunPackage double for headless replaycheck tests."""

    run_id: str
    source_run_id: str | None
    operations: tuple[_FakeOperation, ...]
    steps: tuple[_FakeStep, ...]


def _make_package(
    run_id: str,
    source_run_id: str | None,
    get_state_values: Sequence[dict[str, object]],
    *,
    wrap_structured: bool = True,
) -> _FakePackage:
    """Build a duck-typed RunPackage with sequential 1-based get_state steps."""
    operations: list[_FakeOperation] = []
    steps: list[_FakeStep] = []
    for idx, payload in enumerate(get_state_values, start=1):
        op_id = f"op_{idx}"
        operations.append(
            _FakeOperation(
                operation_id=op_id,
                family="instrument",
                verb="call",
                args={"name": "get_state", "arguments": {}},
            )
        )
        step_value: object = (
            {
                "schema_version": 1,
                "structured": payload,
                "content": [],
                "is_error": False,
            }
            if wrap_structured
            else payload
        )
        steps.append(
            _FakeStep(
                index=idx,
                family="instrument",
                verb="call",
                operation_id=op_id,
                value=step_value,
            )
        )
    return _FakePackage(
        run_id=run_id,
        source_run_id=source_run_id,
        operations=tuple(operations),
        steps=tuple(steps),
    )


def test_compare_payloads_reports_board_divergence_at_step_and_pointer() -> None:
    """TEST 1 (AC-1): /board divergence is reported at the exact step and pointer."""
    # Arrange
    from harness.replaycheck import compare_payloads

    expected_board = [[2, 2, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    actual_board = [[4, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    original = _make_package("run_aaaaaaaaaaaa", None, [{"board": expected_board, "score": 0}])
    replay = _make_package(
        "run_bbbbbbbbbbbb", "run_aaaaaaaaaaaa", [{"board": actual_board, "score": 0}]
    )

    # Act
    result = compare_payloads(original, replay, pointers=("/board",))

    # Assert
    assert result.equal is False
    assert result.divergences == (
        {
            "step": 1,
            "pointer": "/board",
            "expected": expected_board,
            "actual": actual_board,
        },
    )
    assert result.compared_steps == (1,)
    assert result.original_run_id == "run_aaaaaaaaaaaa"
    assert result.replay_run_id == "run_bbbbbbbbbbbb"
    assert result.pointers == ("/board",)


def test_compare_payloads_reports_equal_for_identical_packages() -> None:
    """TEST 2 (AC-1, equal case): identical linked packages yield equal=True and no divergences."""
    # Arrange
    from harness.replaycheck import compare_payloads

    payload: dict[str, object] = {
        "board": [[0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
        "score": 0,
        "move_count": 0,
    }
    original = _make_package("run_aaaaaaaaaaaa", None, [payload])
    replay = _make_package("run_bbbbbbbbbbbb", "run_aaaaaaaaaaaa", [payload])

    # Act
    result = compare_payloads(original, replay, pointers=("/board", "/score", "/move_count"))

    # Assert
    assert result.equal is True
    assert result.divergences == ()
    assert result.compared_steps == (1,)


def test_compare_payloads_reports_divergence_at_step_k_only() -> None:
    """TEST 3 (AC-1, multi-step): divergence at step 2 does not report earlier equal step 1."""
    # Arrange
    from harness.replaycheck import compare_payloads

    board_a = [[2, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    board_b = [[4, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    board_b_diff = [[8, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    original = _make_package("run_aaaaaaaaaaaa", None, [{"board": board_a}, {"board": board_b}])
    replay = _make_package(
        "run_bbbbbbbbbbbb", "run_aaaaaaaaaaaa", [{"board": board_a}, {"board": board_b_diff}]
    )

    # Act
    result = compare_payloads(original, replay, pointers=("/board",))

    # Assert
    assert len(result.divergences) == 1
    assert result.divergences[0]["step"] == 2
    assert result.divergences[0]["pointer"] == "/board"
    assert result.divergences[0]["expected"] == board_b
    assert result.divergences[0]["actual"] == board_b_diff
    assert result.compared_steps == (1, 2)
    assert result.equal is False


def test_compare_payloads_raises_value_error_when_replay_unlinked() -> None:
    """TEST 4 (AC-2): unlinked replay (wrong source_run_id or None) raises ValueError."""
    # Arrange
    from harness.replaycheck import compare_payloads

    board = [[0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    original = _make_package("run_aaaaaaaaaaaa", None, [{"board": board}])
    wrong_link = _make_package("run_bbbbbbbbbbbb", "run_cccccccccccc", [{"board": board}])
    no_link = _make_package("run_dddddddddddd", None, [{"board": board}])

    # Act / Assert
    with pytest.raises(ValueError) as exc_wrong:
        compare_payloads(original, wrong_link, pointers=("/board",))
    assert "run_cccccccccccc" in str(exc_wrong.value)
    assert "run_aaaaaaaaaaaa" in str(exc_wrong.value)

    with pytest.raises(ValueError) as exc_none:
        compare_payloads(original, no_link, pointers=("/board",))
    assert "None" in str(exc_none.value)
    assert "run_aaaaaaaaaaaa" in str(exc_none.value)


def test_compare_payloads_marks_one_sided_pointer_with_absent() -> None:
    """TEST 5 (R-1): a pointer resolving on only one side records '<absent>' on the missing side."""
    # Arrange
    from harness.replaycheck import compare_payloads

    board = [[0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    orig_has_board = _make_package("run_aaaaaaaaaaaa", None, [{"board": board}])
    replay_missing_board = _make_package("run_bbbbbbbbbbbb", "run_aaaaaaaaaaaa", [{"score": 0}])

    orig_missing_score = _make_package("run_aaaaaaaaaaaa", None, [{"board": board}])
    replay_has_score = _make_package("run_bbbbbbbbbbbb", "run_aaaaaaaaaaaa", [{"score": 0}])

    # Act
    res_replay_missing = compare_payloads(
        orig_has_board, replay_missing_board, pointers=("/board",)
    )
    res_orig_missing = compare_payloads(orig_missing_score, replay_has_score, pointers=("/score",))

    # Assert
    assert res_replay_missing.equal is False
    assert res_replay_missing.divergences == (
        {"step": 1, "pointer": "/board", "expected": board, "actual": "<absent>"},
    )
    assert res_orig_missing.equal is False
    assert res_orig_missing.divergences == (
        {"step": 1, "pointer": "/score", "expected": "<absent>", "actual": 0},
    )


def test_compare_payloads_raises_key_error_when_pointer_absent_on_both_sides() -> None:
    """TEST 6 (R-2): a pointer resolving on neither side raises KeyError(pointer)."""
    # Arrange
    from harness.replaycheck import compare_payloads

    original = _make_package("run_aaaaaaaaaaaa", None, [{"score": 0}])
    replay = _make_package("run_bbbbbbbbbbbb", "run_aaaaaaaaaaaa", [{"score": 0}])

    # Act
    with pytest.raises(KeyError) as excinfo:
        compare_payloads(original, replay, pointers=("/board",))

    # Assert
    assert excinfo.value.args[0] == "/board"


def test_compare_payloads_resolves_structured_bare_and_prefixed_pointers() -> None:
    """TEST 7 (D-5): pointers resolve against structured payloads, bare step values, and /structured-prefixed paths."""
    # Arrange
    from harness.replaycheck import compare_payloads

    board_a = [[2, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    board_b = [[4, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    orig_structured = _make_package(
        "run_aaaaaaaaaaaa", None, [{"board": board_a}], wrap_structured=True
    )
    rep_structured = _make_package(
        "run_bbbbbbbbbbbb", "run_aaaaaaaaaaaa", [{"board": board_b}], wrap_structured=True
    )
    orig_bare = _make_package("run_aaaaaaaaaaaa", None, [{"board": board_a}], wrap_structured=False)
    rep_bare = _make_package(
        "run_bbbbbbbbbbbb", "run_aaaaaaaaaaaa", [{"board": board_b}], wrap_structured=False
    )

    # Act
    res_structured = compare_payloads(orig_structured, rep_structured, pointers=("/board",))
    res_bare = compare_payloads(orig_bare, rep_bare, pointers=("/board",))
    res_prefixed = compare_payloads(
        orig_structured, rep_structured, pointers=("/structured/board",)
    )

    # Assert
    assert res_structured.divergences == (
        {"step": 1, "pointer": "/board", "expected": board_a, "actual": board_b},
    )
    assert res_bare.divergences == (
        {"step": 1, "pointer": "/board", "expected": board_a, "actual": board_b},
    )
    assert res_prefixed.divergences == (
        {"step": 1, "pointer": "/structured/board", "expected": board_a, "actual": board_b},
    )


def test_payload_comparison_to_dict_is_json_ready_and_masks_string_leaves() -> None:
    """TEST 8 (R-3, D-9): to_dict is JSON-ready, masks string leaves via mask_value, keeps ints, and honours redact."""
    # Arrange
    from harness.replaycheck import compare_payloads

    expected_str = "abcdefghijkl"
    actual_str = "abcdefghijklm"
    board_a = [[2, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    board_b = [[4, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]

    orig_str = _make_package("run_aaaaaaaaaaaa", None, [{"label": expected_str, "board": board_a}])
    rep_str = _make_package(
        "run_bbbbbbbbbbbb", "run_aaaaaaaaaaaa", [{"label": actual_str, "board": board_b}]
    )
    comparison = compare_payloads(orig_str, rep_str, pointers=("/label", "/board"))

    # Act
    masked_data = comparison.to_dict()
    encoded = json.dumps(masked_data)
    raw_data = comparison.to_dict(redact=lambda s: s)

    # Assert
    assert isinstance(encoded, str)
    assert masked_data["original_run_id"] == "run_aaaaaaaaaaaa"
    assert masked_data["replay_run_id"] == "run_bbbbbbbbbbbb"
    assert isinstance(masked_data["compared_steps"], list)
    assert isinstance(masked_data["pointers"], list)
    divs = masked_data["divergences"]
    assert isinstance(divs, list)
    assert divs[0]["expected"] == mask_value(expected_str)
    assert divs[0]["actual"] == mask_value(actual_str)
    assert divs[1]["expected"] == board_a
    assert divs[1]["actual"] == board_b
    raw_divs = raw_data["divergences"]
    assert isinstance(raw_divs, list)
    assert raw_divs[0]["expected"] == expected_str
    assert raw_divs[0]["actual"] == actual_str


def test_replaycheck_has_no_private_taketurn_imports() -> None:
    """TEST 9 (R-6): harness/replaycheck.py passes the AST private-import scan."""
    # Arrange
    source = _REPLAYCHECK_PATH.read_text(encoding="utf-8")

    # Act
    violations = scan_source(source, "harness/replaycheck.py", in_harness_tree=True)

    # Assert
    assert violations == []


def test_harness_exports_new_names_additively() -> None:
    """TEST 10 (R-5, D-13): harness.__all__ adds the 3 new exports without removing any Phase 4 export."""
    # Arrange
    import harness
    from harness import replaycheck, runrecord

    # Act
    exported = set(harness.__all__)

    # Assert
    assert "PayloadComparison" in exported
    assert "compare_payloads" in exported
    assert "StageResult" in exported
    assert harness.compare_payloads is replaycheck.compare_payloads
    assert harness.PayloadComparison is replaycheck.PayloadComparison
    assert harness.StageResult is runrecord.StageResult
    assert _PHASE4_EXPORTS.issubset(exported)


def test_compare_payloads_step_count_mismatch_returns_equal_false() -> None:
    """TEST R1 (AC-2 item 3): 5 vs 3 get_state steps returns equal=False with step_count_mismatch."""
    # Arrange
    from harness.replaycheck import compare_payloads

    board = [[2, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    original = _make_package("run_aaaaaaaaaaaa", None, [{"board": board} for _ in range(5)])
    replay = _make_package(
        "run_bbbbbbbbbbbb", "run_aaaaaaaaaaaa", [{"board": board} for _ in range(3)]
    )

    # Act
    result = compare_payloads(original, replay, pointers=("/board",))

    # Assert
    assert result.equal is False
    assert {
        "step": None,
        "pointer": None,
        "reason": "step_count_mismatch",
        "expected": 5,
        "actual": 3,
    } in result.divergences


def test_compare_payloads_zero_comparable_steps_both_empty_returns_equal_false() -> None:
    """TEST R2 (AC-2 item 3): 0 vs 0 get_state steps returns equal=False with no_comparable_steps."""
    # Arrange
    from harness.replaycheck import compare_payloads

    original = _make_package("run_aaaaaaaaaaaa", None, [])
    replay = _make_package("run_bbbbbbbbbbbb", "run_aaaaaaaaaaaa", [])

    # Act
    result = compare_payloads(original, replay, pointers=("/board",))

    # Assert
    assert result.equal is False
    assert result.divergences == (
        {
            "step": None,
            "pointer": None,
            "reason": "no_comparable_steps",
            "expected": 0,
            "actual": 0,
        },
    )


@pytest.mark.parametrize(("orig_count", "replay_count"), [(3, 0), (0, 3)])
def test_compare_payloads_one_side_zero_steps_returns_no_comparable_steps(
    orig_count: int,
    replay_count: int,
) -> None:
    """TEST R3 (AC-2 item 3): one side with 0 steps returns no_comparable_steps, not step_count_mismatch."""
    # Arrange
    from harness.replaycheck import compare_payloads

    board = [[2, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    original = _make_package(
        "run_aaaaaaaaaaaa", None, [{"board": board} for _ in range(orig_count)]
    )
    replay = _make_package(
        "run_bbbbbbbbbbbb", "run_aaaaaaaaaaaa", [{"board": board} for _ in range(replay_count)]
    )

    # Act
    result = compare_payloads(original, replay, pointers=("/board",))

    # Assert
    assert result.equal is False
    assert result.divergences == (
        {
            "step": None,
            "pointer": None,
            "reason": "no_comparable_steps",
            "expected": orig_count,
            "actual": replay_count,
        },
    )
    assert all(div.get("reason") != "step_count_mismatch" for div in result.divergences)


def test_compare_payloads_invalid_pointer_raises_value_error_before_comparison() -> None:
    """TEST R4 (AC-2 item 3): non-RFC 6901 pointer 'a/b' raises ValueError even on zero-step pair."""
    # Arrange
    from harness.replaycheck import compare_payloads

    original = _make_package("run_aaaaaaaaaaaa", None, [])
    replay = _make_package("run_bbbbbbbbbbbb", "run_aaaaaaaaaaaa", [])

    # Act & Assert
    with pytest.raises(ValueError, match="invalid pointer"):
        compare_payloads(original, replay, pointers=("a/b",))


@pytest.mark.parametrize("bad_pointer", ["a/b", "/a~", "/a~2b", "/~x", "board"])
def test_compare_payloads_rejects_invalid_rfc6901_pointers(bad_pointer: str) -> None:
    """TEST R5 (invalid pointers): malformed RFC 6901 pointers raise ValueError('invalid pointer: ...')."""
    # Arrange
    from harness.replaycheck import compare_payloads

    original = _make_package("run_aaaaaaaaaaaa", None, [{"board": [[0]]}])
    replay = _make_package("run_bbbbbbbbbbbb", "run_aaaaaaaaaaaa", [{"board": [[0]]}])

    # Act & Assert
    with pytest.raises(ValueError, match="invalid pointer"):
        compare_payloads(original, replay, pointers=(bad_pointer,))


@pytest.mark.parametrize(
    ("pointer", "payload"),
    [
        ("", {"board": [[2]]}),
        ("/board", {"board": [[2]]}),
        ("/a~0b", {"a~b": 1}),
        ("/a~1b", {"a/b": 2}),
    ],
)
def test_compare_payloads_accepts_valid_rfc6901_pointers(
    pointer: str,
    payload: dict[str, object],
) -> None:
    """TEST R5 (valid pointers): valid RFC 6901 pointers are accepted and compare cleanly."""
    # Arrange
    from harness.replaycheck import compare_payloads

    original = _make_package("run_aaaaaaaaaaaa", None, [payload])
    replay = _make_package("run_bbbbbbbbbbbb", "run_aaaaaaaaaaaa", [payload])

    # Act
    result = compare_payloads(original, replay, pointers=(pointer,))

    # Assert
    assert result.equal is True
    assert result.divergences == ()


def test_compare_payloads_equal_length_identical_packages_returns_equal_true() -> None:
    """TEST R6 (regression): equal-length identical packages yield equal=True and empty divergences."""
    # Arrange
    from harness.replaycheck import compare_payloads

    board = [[2, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]]
    original = _make_package(
        "run_aaaaaaaaaaaa", None, [{"board": board, "score": i} for i in range(3)]
    )
    replay = _make_package(
        "run_bbbbbbbbbbbb", "run_aaaaaaaaaaaa", [{"board": board, "score": i} for i in range(3)]
    )

    # Act
    result = compare_payloads(original, replay, pointers=("/board", "/score"))

    # Assert
    assert result.equal is True
    assert result.divergences == ()

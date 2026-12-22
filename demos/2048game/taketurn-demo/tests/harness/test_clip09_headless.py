"""Headless unit tests for scripts.clip_09_replay_drift (Phase 5 Sprint 3 Task 3, SOW:P5.6/P5.8)."""

from __future__ import annotations

import io
import json
import re
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from harness import HarnessConfig, HarnessError, StageResult
from scripts import clip_09_replay_drift as clip09

DEMO_ROOT = Path(__file__).resolve().parents[2]
FIXED_NOW = "2026-12-19T00:00:00Z"


class _CodedError(Exception):
    """Test double for a TakeTurn coded exception carrying a ``.code`` attribute."""

    def __init__(self, code: str, message: str, *, result: Any = None) -> None:
        super().__init__(message)
        self.code = code
        if result is not None:
            self.result = result


def _make_coded_error(code: str, message: str, *, result: Any = None) -> _CodedError:
    """Build a coded error double with ``.code`` set."""
    return _CodedError(code, message, result=result)


@dataclass(frozen=True)
class _FakeStepDifference:
    """Test double matching ``StepDifference``."""

    index: int
    field: str
    expected: object
    actual: object


@dataclass(frozen=True)
class _FakeReplayComparison:
    """Test double matching ``ReplayComparison``."""

    equivalent: bool
    original_run_id: str = "run_src"
    replay_run_id: str = "run_rep"
    differences: tuple[_FakeStepDifference, ...] = ()


@dataclass(frozen=True)
class _FakePayloadComparison:
    """Test double matching ``PayloadComparison`` with ``to_dict()``."""

    equal: bool
    divergences: list[dict[str, object]]
    compared_steps: int = 4
    pointers: tuple[str, ...] = ("/board", "/score", "/move_count", "/achievements_unlocked")
    original_run_id: str = "run_src"
    replay_run_id: str = "run_rep"

    def to_dict(self, *, redact: Any = None) -> dict[str, object]:
        """Serialize to the same key shape as ``PayloadComparison.to_dict()``."""
        del redact
        return {
            "original_run_id": self.original_run_id,
            "replay_run_id": self.replay_run_id,
            "compared_steps": self.compared_steps,
            "pointers": list(self.pointers),
            "divergences": list(self.divergences),
            "equal": self.equal,
        }


@dataclass(frozen=True)
class _FakeBuildContext:
    """Test double matching ``BuildContext``."""

    build_id: str
    config: HarnessConfig
    patch_sha256: str | None
    root: Path | None = None
    patch_path: Path | None = None
    kept: bool = False


class _FakeGame:
    """Test double matching ``GameProcess``."""

    def __init__(self) -> None:
        self.reaped = False

    def reap(self) -> None:
        """Record that the game process was reaped."""
        self.reaped = True


class _FakeTurn:
    """Minimal TakeTurn facade double for headless stage tests."""

    def __init__(self) -> None:
        self.shutdown_calls = 0

    def shutdown(self) -> None:
        """Record facade shutdown."""
        self.shutdown_calls += 1


def _make_config(tmp_path: Path) -> HarnessConfig:
    """Build a deterministic ``HarnessConfig`` rooted under ``tmp_path``."""
    return HarnessConfig(
        game_root=tmp_path / "game",
        game_python=Path(sys.executable),
        storage_root=tmp_path / "storage",
        window_title="Favur 2048",
        launch_timeout_s=5.0,
        teardown_budget_s=2.0,
        platform="windows",
    )


def _make_collaborators(
    config: HarnessConfig,
    *,
    patch_sha256: str | None = "sha",
    replay_result: Any = None,
    replay_error: Exception | None = None,
    compare_result: _FakeReplayComparison | None = None,
    compare_error: Exception | None = None,
    payload_result: _FakePayloadComparison | None = None,
    payload_error: Exception | None = None,
    calls: dict[str, int] | None = None,
) -> clip09.StageCollaborators:
    """Build a ``StageCollaborators`` bundle backed by deterministic fakes."""
    tracker = calls if calls is not None else {}

    @contextmanager
    def _prepare_build(cfg: HarnessConfig, build_id: str, *, keep: bool = False) -> Any:
        del cfg, keep
        tracker["prepare_build"] = tracker.get("prepare_build", 0) + 1
        yield _FakeBuildContext(
            build_id=build_id,
            config=config,
            patch_sha256=patch_sha256 if build_id != "shipped" else None,
        )

    @contextmanager
    def _launch_game(cfg: HarnessConfig, mode: Any, *, seed: int | None = None) -> Any:
        del cfg, mode, seed
        tracker["launch_game"] = tracker.get("launch_game", 0) + 1
        yield _FakeGame()

    def _attach_game(turn: Any, game: Any, *, title: str = "") -> str:
        del turn, game, title
        tracker["attach_game"] = tracker.get("attach_game", 0) + 1
        return "sid-1"

    def _bind_instrument(
        turn: Any, session_id: str, *, instrument_id: str = "mcp", game: Any = None
    ) -> None:
        del turn, session_id, instrument_id, game
        tracker["bind_instrument"] = tracker.get("bind_instrument", 0) + 1

    def _teardown(turn: Any, sessions: Any, games: Any) -> None:
        del turn, sessions, games
        tracker["teardown"] = tracker.get("teardown", 0) + 1

    def _load_package(turn: Any, run_id: str) -> dict[str, str]:
        del turn
        tracker["load_package"] = tracker.get("load_package", 0) + 1
        return {"run_id": run_id}

    def _replay_run(turn: Any, run_id: str, session_id: str) -> Any:
        del turn, run_id, session_id
        tracker["replay_run"] = tracker.get("replay_run", 0) + 1
        if replay_error is not None:
            raise replay_error
        return replay_result if replay_result is not None else SimpleNamespace(run_id="run_rep")

    def _compare_runs(turn: Any, original_id: str, replay: Any) -> Any:
        del turn, original_id, replay
        tracker["compare_runs"] = tracker.get("compare_runs", 0) + 1
        if compare_error is not None:
            raise compare_error
        return (
            compare_result if compare_result is not None else _FakeReplayComparison(equivalent=True)
        )

    def _compare_payloads(original: Any, replay: Any, *, pointers: Any) -> Any:
        del original, replay, pointers
        tracker["compare_payloads"] = tracker.get("compare_payloads", 0) + 1
        if payload_error is not None:
            raise payload_error
        return (
            payload_result
            if payload_result is not None
            else _FakePayloadComparison(equal=True, divergences=[])
        )

    return clip09.StageCollaborators(
        prepare_build=_prepare_build,
        launch_game=_launch_game,
        attach_game=_attach_game,
        bind_instrument=_bind_instrument,
        teardown=_teardown,
        now=lambda: FIXED_NOW,
        load_package=_load_package,
        replay_run=_replay_run,
        compare_runs=_compare_runs,
        compare_payloads=_compare_payloads,
    )


# ---------------------------------------------------------------------------
# Unit — decide_verdict
# ---------------------------------------------------------------------------


def test_decide_verdict_returns_0_only_for_pass_then_drift() -> None:
    """decide_verdict returns ('pass-then-drift', 0) for pass followed by drift."""
    # Arrange
    stage_results = [
        StageResult(stage="shipped", run_id="run_a", package_path="/p/a", verdict="pass"),
        StageResult(stage="patch-1", run_id="run_b", package_path="/p/b", verdict="drift"),
    ]

    # Act
    verdict, code = clip09.decide_verdict(stage_results)

    # Assert
    assert verdict == "pass-then-drift"
    assert code == 0


@pytest.mark.parametrize(
    ("v0", "v1"),
    [
        ("pass", "pass"),
        ("drift", "drift"),
        ("refused", "pass"),
        ("pass", "refused"),
        ("pass", "error"),
        ("error", "drift"),
        ("drift", "pass"),
        ("refused", "refused"),
    ],
)
def test_decide_verdict_returns_1_for_every_other_pair(v0: str, v1: str) -> None:
    """decide_verdict returns exit code 1 for every well-formed pair other than pass-then-drift."""
    # Arrange
    pair = [
        StageResult(stage="shipped", run_id="run_a", package_path="/p/a", verdict=v0),
        StageResult(stage="patch-1", run_id="run_b", package_path="/p/b", verdict=v1),
    ]

    # Act
    verdict, code = clip09.decide_verdict(pair)

    # Assert
    assert verdict == f"{v0}-then-{v1}"
    assert code == 1


@pytest.mark.parametrize(
    "bad_input",
    [
        None,
        [StageResult(stage="shipped", run_id="run_a", package_path="/p/a", verdict="pass")],
        [
            StageResult(stage="shipped", run_id="run_a", package_path="/p/a", verdict="pass"),
            StageResult(stage="patch-1", run_id="run_b", package_path="/p/b", verdict="drift"),
            StageResult(stage="extra", run_id="run_c", package_path="/p/c", verdict="pass"),
        ],
        [
            SimpleNamespace(verdict=""),
            StageResult(stage="patch-1", run_id="run_b", package_path="/p/b", verdict="drift"),
        ],
    ],
)
def test_decide_verdict_returns_2_for_malformed_input(bad_input: Any) -> None:
    """decide_verdict returns ('error', 2) for None, wrong length, or empty verdict."""
    # Arrange & Act
    verdict, code = clip09.decide_verdict(bad_input)

    # Assert
    assert verdict == "error"
    assert code == 2


# ---------------------------------------------------------------------------
# Unit — map_stage_verdict
# ---------------------------------------------------------------------------


def test_map_stage_verdict_taketurn_equivalent_true_payload_equal_false_is_drift_payload() -> None:
    """TakeTurn equivalent=True with payload equal=False maps to drift with detector=payload."""
    # Arrange & Act
    verdict, detail, detector = clip09.map_stage_verdict(
        refusal=None,
        taketurn_equivalent=True,
        payload_equal=False,
        error_detail=None,
    )

    # Assert
    assert verdict == "drift"
    assert detector == "payload"
    assert detail == "detector=payload"


def test_map_stage_verdict_taketurn_equivalent_false_payload_equal_true_is_drift_taketurn() -> None:
    """TakeTurn equivalent=False with payload equal=True maps to drift with detector=taketurn."""
    # Arrange & Act
    verdict, detail, detector = clip09.map_stage_verdict(
        refusal=None,
        taketurn_equivalent=False,
        payload_equal=True,
        error_detail=None,
    )

    # Assert
    assert verdict == "drift"
    assert detector == "taketurn"
    assert detail == "detector=taketurn"


def test_map_stage_verdict_both_detectors_fire_yields_taketurn_plus_payload() -> None:
    """Both detectors firing maps to drift with detector=taketurn+payload."""
    # Arrange & Act
    verdict, detail, detector = clip09.map_stage_verdict(
        refusal=None,
        taketurn_equivalent=False,
        payload_equal=False,
        error_detail=None,
    )

    # Assert
    assert verdict == "drift"
    assert detector == "taketurn+payload"
    assert detail == "detector=taketurn+payload"


def test_map_stage_verdict_both_detectors_clean_yields_pass() -> None:
    """Both detectors clean maps to pass with no detector and empty detail."""
    # Arrange & Act
    verdict, detail, detector = clip09.map_stage_verdict(
        refusal=None,
        taketurn_equivalent=True,
        payload_equal=True,
        error_detail=None,
    )

    # Assert
    assert verdict == "pass"
    assert detector is None
    assert detail == ""


def test_tt142_refusal_is_refused_with_the_rendered_message() -> None:
    """TT-142 refusal maps to refused with 'TT-142: <message>' and detector=None."""
    # Arrange
    refusal = ("TT-142", "instrumentation schema drift: get_state changed")

    # Act
    verdict, detail, detector = clip09.map_stage_verdict(
        refusal=refusal,
        taketurn_equivalent=None,
        payload_equal=None,
        error_detail=None,
    )

    # Assert
    assert verdict == "refused"
    assert detail.startswith("TT-142: ")
    assert "instrumentation schema drift: get_state changed" in detail
    assert detector is None


def test_tt125_step_failure_is_error() -> None:
    """TT-125 step failure maps to error with the error detail."""
    # Arrange & Act
    verdict, detail, detector = clip09.map_stage_verdict(
        refusal=None,
        taketurn_equivalent=None,
        payload_equal=None,
        error_detail="step 3 failed",
    )

    # Assert
    assert verdict == "error"
    assert detail == "step 3 failed"
    assert detector is None


def test_missing_detector_results_without_refusal_or_error_is_error() -> None:
    """Missing detector results without refusal or error maps defensively to error."""
    # Arrange & Act
    verdict, detail, detector = clip09.map_stage_verdict(
        refusal=None,
        taketurn_equivalent=None,
        payload_equal=None,
        error_detail=None,
    )

    # Assert
    assert verdict == "error"
    assert detail
    assert detector is None


# ---------------------------------------------------------------------------
# Unit — line formatters
# ---------------------------------------------------------------------------


def test_format_stage_line_renders_stage_run_id_package_and_verdict() -> None:
    """format_stage_line formats STAGE, RUN_ID, RUN_PACKAGE, and VERDICT."""
    # Arrange
    stage_result = StageResult(stage="shipped", run_id="run_a", package_path="/p/a", verdict="pass")

    # Act
    line = clip09.format_stage_line(stage_result)

    # Assert
    assert line == "STAGE=shipped RUN_ID=run_a RUN_PACKAGE=/p/a VERDICT=pass"


def test_format_stage_line_renders_none_for_missing_run_id_and_package() -> None:
    """format_stage_line renders 'none' when run_id or package_path is absent."""
    # Arrange
    stage_result = StageResult(
        stage="shipped",
        run_id=None,
        package_path=None,
        verdict="refused",
        detail="TT-142: x",
    )

    # Act
    line = clip09.format_stage_line(stage_result)

    # Assert
    assert line == "STAGE=shipped RUN_ID=none RUN_PACKAGE=none VERDICT=refused"


def test_format_taketurn_line_prints_equivalent_true_for_stage_2() -> None:
    """format_taketurn_line prints equivalent=true and differences=0 for stage 2."""
    # Arrange
    comparison = _FakeReplayComparison(equivalent=True, differences=())

    # Act
    line = clip09.format_taketurn_line("patch-1", comparison, None)

    # Assert
    assert line == "TAKETURN_COMPARE stage=patch-1 equivalent=true differences=0"


def test_format_taketurn_line_prints_refusal_code_and_message() -> None:
    """format_taketurn_line prints refused=true with code and rendered message."""
    # Arrange
    refusal = ("TT-142", "schema drift")

    # Act
    line = clip09.format_taketurn_line("shipped", None, refusal)

    # Assert
    assert line == "TAKETURN_COMPARE stage=shipped refused=true code=TT-142 message=schema drift"


def test_format_payload_line_prints_equal_false_with_divergence_count() -> None:
    """format_payload_line prints equal=false with the divergence count."""
    # Arrange
    payload = _FakePayloadComparison(
        equal=False,
        divergences=[{"step": 3, "pointer": "/board", "expected": [[2]], "actual": [[4]]}],
    )

    # Act
    line = clip09.format_payload_line("patch-1", payload)

    # Assert
    assert line == "PAYLOAD_COMPARE stage=patch-1 equal=false divergences=1"


# ---------------------------------------------------------------------------
# Unit — comparison record
# ---------------------------------------------------------------------------


def test_stage2_comparison_record_keeps_taketurn_verbatim_beside_payload() -> None:
    """Stage-2 comparison record keeps TakeTurn equivalent=True verbatim beside payload equal=False."""
    # Arrange
    taketurn = _FakeReplayComparison(equivalent=True, differences=())
    payload = _FakePayloadComparison(
        equal=False,
        divergences=[{"step": 3, "pointer": "/board", "expected": [[2]], "actual": [[4]]}],
    )

    # Act
    record = clip09.build_comparison_record(
        stage="patch-1",
        source_run_id="run_src",
        replay_run_id="run_rep",
        taketurn=taketurn,
        refusal=None,
        payload=payload,
        detector="payload",
        verdict="drift",
    )

    # Assert
    assert record["schema"] == "taketurn-demo/replay-comparison/1"
    assert record["taketurn"]["equivalent"] is True
    assert record["taketurn"]["differences"] == []
    assert record["payload"]["equal"] is False
    assert record["payload"]["divergences"][0]["pointer"] == "/board"
    assert record["detector"] == "payload"
    assert record["verdict"] == "drift"
    assert record["taketurn_refusal"] is None


def test_refused_stage_record_carries_taketurn_refusal_and_null_detectors() -> None:
    """Refused stage record carries taketurn_refusal and null detectors and replay_run_id."""
    # Arrange
    refusal = ("TT-142", "schema drift")

    # Act
    record = clip09.build_comparison_record(
        stage="shipped",
        source_run_id="run_src",
        replay_run_id=None,
        taketurn=None,
        refusal=refusal,
        payload=None,
        detector=None,
        verdict="refused",
    )

    # Assert
    assert record["taketurn"] is None
    assert record["payload"] is None
    assert record["taketurn_refusal"] == {"code": "TT-142", "message": "schema drift"}
    assert record["replay_run_id"] is None


def test_write_comparison_record_writes_under_harness_records(tmp_path: Path) -> None:
    """write_comparison_record writes comparison-<stage>.json atomically under harness-records."""
    # Arrange
    record: dict[str, object] = {
        "schema": "taketurn-demo/replay-comparison/1",
        "stage": "patch-1",
        "source_run_id": "run_src",
        "replay_run_id": "run_rep",
        "taketurn": {"equivalent": True, "differences": []},
        "taketurn_refusal": None,
        "payload": {"equal": False, "divergences": []},
        "detector": "payload",
        "verdict": "drift",
    }

    # Act
    path = clip09.write_comparison_record(record, storage_root=tmp_path, stage="patch-1")

    # Assert
    assert path == tmp_path / "harness-records" / "comparison-patch-1.json"
    assert json.loads(path.read_text(encoding="utf-8")) == record
    entries = list((tmp_path / "harness-records").iterdir())
    assert entries == [path]


# ---------------------------------------------------------------------------
# Unit — source index
# ---------------------------------------------------------------------------


def test_source_run_id_is_read_from_regression_sources_json(tmp_path: Path) -> None:
    """read_source_index and resolve_source_run extract scenarios.double_merge.run_id."""
    # Arrange
    index_path = tmp_path / "regression-sources.json"
    index_path.write_text(
        json.dumps(
            {
                "schema": "taketurn-demo/regression-sources/1",
                "scenarios": {"double_merge": {"run_id": "run_abc123", "game_seed": 42}},
            }
        ),
        encoding="utf-8",
    )

    # Act
    index = clip09.read_source_index(index_path)
    run_id = clip09.resolve_source_run(index, "double_merge")

    # Assert
    assert run_id == "run_abc123"


def test_missing_index_raises_harness_error_source_index_missing(tmp_path: Path) -> None:
    """read_source_index raises HarnessError(reason='source_index_missing') when file is absent."""
    # Arrange
    path = tmp_path / "absent.json"

    # Act & Assert
    with pytest.raises(HarnessError) as exc_info:
        clip09.read_source_index(path)
    assert exc_info.value.reason == "source_index_missing"


def test_malformed_index_raises_harness_error_source_index_missing(tmp_path: Path) -> None:
    """read_source_index raises HarnessError(reason='source_index_missing') on invalid JSON."""
    # Arrange
    path = tmp_path / "bad.json"
    path.write_text("not json", encoding="utf-8")

    # Act & Assert
    with pytest.raises(HarnessError) as exc_info:
        clip09.read_source_index(path)
    assert exc_info.value.reason == "source_index_missing"


def test_missing_double_merge_entry_raises_harness_error_source_index_missing() -> None:
    """resolve_source_run raises HarnessError(reason='source_index_missing') when scenario is absent."""
    # Arrange
    index = {"scenarios": {"undo_score": {"run_id": "run_x"}}}

    # Act & Assert
    with pytest.raises(HarnessError) as exc_info:
        clip09.resolve_source_run(index, "double_merge")
    assert exc_info.value.reason == "source_index_missing"


def test_main_with_a_missing_index_exits_2_without_writing_a_comparison_record(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """main exits 2 without writing any comparison record when the source index is missing."""
    # Arrange
    config = _make_config(tmp_path)
    fakes = _make_collaborators(config)
    buf = io.StringIO()
    exit_codes: list[int] = []

    monkeypatch.setattr(clip09, "SOURCE_INDEX_RELPATH", Path("docs/evidence/does-not-exist.json"))
    monkeypatch.setattr(clip09, "load_config", lambda *, platform=None: config)
    monkeypatch.setattr(clip09, "ensure_game_env", lambda cfg: None)

    def _record_exit(code: int) -> None:
        exit_codes.append(code)

    # Act
    clip09.main(
        ["--platform", "windows"],
        collaborators=fakes,
        turn_factory=lambda *a, **kw: _FakeTurn(),
        exit_fn=_record_exit,
        stdout=buf,
    )

    # Assert
    assert exit_codes == [2]
    records_dir = config.storage_root / "harness-records"
    assert not list(records_dir.glob("comparison-*.json")) if records_dir.exists() else True


# ---------------------------------------------------------------------------
# Unit — _run_stage with fakes
# ---------------------------------------------------------------------------


def test_stage_with_taketurn_equivalent_true_and_payload_equal_false_yields_drift(
    tmp_path: Path,
) -> None:
    """Stage with TakeTurn equivalent=True and payload equal=False yields drift with detector=payload."""
    # Arrange
    config = _make_config(tmp_path)
    calls: dict[str, int] = {}
    fakes = _make_collaborators(
        config,
        patch_sha256="sha",
        replay_result=SimpleNamespace(run_id="run_rep"),
        compare_result=_FakeReplayComparison(equivalent=True, differences=()),
        payload_result=_FakePayloadComparison(
            equal=False,
            divergences=[{"step": 3, "pointer": "/score", "expected": 4, "actual": 8}],
        ),
        calls=calls,
    )
    buf = io.StringIO()

    # Act
    stage_result, child = clip09._run_stage(
        "patch-1",
        keep=False,
        turn=_FakeTurn(),
        config=config,
        seed=42,
        source_run_id="run_src",
        collaborators=fakes,
        force_failure=False,
        stdout=buf,
        platform_label="windows",
        environment="windows-host",
    )

    # Assert
    assert stage_result.verdict == "drift"
    assert stage_result.detail == "detector=payload"
    output = buf.getvalue()
    assert "TAKETURN_COMPARE stage=patch-1 equivalent=true" in output
    assert "PAYLOAD_COMPARE stage=patch-1 equal=false" in output
    comp_path = config.storage_root / "harness-records" / "comparison-patch-1.json"
    assert comp_path.is_file()
    comp = json.loads(comp_path.read_text(encoding="utf-8"))
    assert comp["taketurn"]["equivalent"] is True
    assert comp["payload"]["equal"] is False
    assert comp["detector"] == "payload"
    assert child is not None
    assert child.status == "failed"
    assert child.build == {"build_id": "patch-1", "patch_sha256": "sha"}
    assert calls.get("teardown") == 1


def test_stage_with_both_detectors_clean_yields_pass(tmp_path: Path) -> None:
    """Stage with TakeTurn equivalent=True and payload equal=True yields pass."""
    # Arrange
    config = _make_config(tmp_path)
    fakes = _make_collaborators(
        config,
        replay_result=SimpleNamespace(run_id="run_shipped"),
        compare_result=_FakeReplayComparison(equivalent=True, differences=()),
        payload_result=_FakePayloadComparison(equal=True, divergences=[]),
    )
    buf = io.StringIO()

    # Act
    stage_result, child = clip09._run_stage(
        "shipped",
        keep=False,
        turn=_FakeTurn(),
        config=config,
        seed=42,
        source_run_id="run_src",
        collaborators=fakes,
        force_failure=False,
        stdout=buf,
        platform_label="windows",
        environment="windows-host",
    )

    # Assert
    assert stage_result.verdict == "pass"
    assert child is not None
    assert child.status == "passed"
    comp_path = config.storage_root / "harness-records" / "comparison-shipped.json"
    comp = json.loads(comp_path.read_text(encoding="utf-8"))
    assert comp["verdict"] == "pass"
    assert comp["detector"] is None


def test_tt142_refusal_on_stage_1_yields_refused_and_exit_1(tmp_path: Path) -> None:
    """TT-142 refusal on stage 1 yields refused with rendered message and exit code 1."""
    # Arrange
    config = _make_config(tmp_path)
    fakes = _make_collaborators(
        config,
        replay_error=_make_coded_error("TT-142", "instrumentation schema drift: get_state changed"),
    )
    buf = io.StringIO()
    drift_stage = StageResult(
        stage="patch-1",
        run_id="run_b",
        package_path="/p/b",
        verdict="drift",
        detail="detector=payload",
    )

    # Act
    stage_result, child = clip09._run_stage(
        "shipped",
        keep=False,
        turn=_FakeTurn(),
        config=config,
        seed=42,
        source_run_id="run_src",
        collaborators=fakes,
        force_failure=False,
        stdout=buf,
        platform_label="windows",
        environment="windows-host",
    )
    verdict, code = clip09.decide_verdict([stage_result, drift_stage])

    # Assert
    assert stage_result.verdict == "refused"
    assert "TT-142" in stage_result.detail
    assert "instrumentation schema drift: get_state changed" in stage_result.detail
    assert "TAKETURN_COMPARE stage=shipped refused=true code=TT-142" in buf.getvalue()
    comp_path = config.storage_root / "harness-records" / "comparison-shipped.json"
    comp = json.loads(comp_path.read_text(encoding="utf-8"))
    assert comp["taketurn_refusal"]["code"] == "TT-142"
    assert comp["payload"] is None
    assert child is not None
    assert verdict == "refused-then-drift"
    assert code == 1


def test_tt125_during_replay_yields_error_with_message(tmp_path: Path) -> None:
    """TT-125 during replay yields stage verdict error with the exception message."""
    # Arrange
    config = _make_config(tmp_path)
    fakes = _make_collaborators(
        config,
        replay_error=_make_coded_error("TT-125", "step 3 failed"),
    )
    buf = io.StringIO()

    # Act
    stage_result, child = clip09._run_stage(
        "shipped",
        keep=False,
        turn=_FakeTurn(),
        config=config,
        seed=42,
        source_run_id="run_src",
        collaborators=fakes,
        force_failure=False,
        stdout=buf,
        platform_label="windows",
        environment="windows-host",
    )

    # Assert
    assert stage_result.verdict == "error"
    assert stage_result.detail == "step 3 failed"
    assert child is not None
    assert child.status == "failed"


def test_compare_value_error_raises_harness_error_compare_unlinked(tmp_path: Path) -> None:
    """ValueError from compare_runs (unlinked replay) raises HarnessError(reason='compare_unlinked')."""
    # Arrange
    config = _make_config(tmp_path)
    fakes = _make_collaborators(
        config,
        compare_error=ValueError("replay run does not link to original run_id"),
    )
    buf = io.StringIO()

    # Act & Assert
    with pytest.raises(HarnessError) as exc_info:
        clip09._run_stage(
            "shipped",
            keep=False,
            turn=_FakeTurn(),
            config=config,
            seed=42,
            source_run_id="run_src",
            collaborators=fakes,
            force_failure=False,
            stdout=buf,
            platform_label="windows",
            environment="windows-host",
        )
    assert exc_info.value.reason == "compare_unlinked"


def test_compare_payloads_key_error_raises_harness_error_payload_compare_failed(
    tmp_path: Path,
) -> None:
    """KeyError from compare_payloads raises HarnessError(reason='payload_compare_failed')."""
    # Arrange
    config = _make_config(tmp_path)
    fakes = _make_collaborators(
        config,
        payload_error=KeyError("/board"),
    )
    buf = io.StringIO()

    # Act & Assert
    with pytest.raises(HarnessError) as exc_info:
        clip09._run_stage(
            "shipped",
            keep=False,
            turn=_FakeTurn(),
            config=config,
            seed=42,
            source_run_id="run_src",
            collaborators=fakes,
            force_failure=False,
            stdout=buf,
            platform_label="windows",
            environment="windows-host",
        )
    assert exc_info.value.reason == "payload_compare_failed"


def test_force_failure_forces_stage_1_to_error_while_keeping_detector_results(
    tmp_path: Path,
) -> None:
    """--force-failure forces stage 1 to error while preserving TakeTurn and payload detector results."""
    # Arrange
    config = _make_config(tmp_path)
    fakes = _make_collaborators(
        config,
        compare_result=_FakeReplayComparison(equivalent=True, differences=()),
        payload_result=_FakePayloadComparison(equal=True, divergences=[]),
    )
    buf = io.StringIO()

    # Act
    stage_result, child = clip09._run_stage(
        "shipped",
        keep=False,
        turn=_FakeTurn(),
        config=config,
        seed=42,
        source_run_id="run_src",
        collaborators=fakes,
        force_failure=True,
        stdout=buf,
        platform_label="windows",
        environment="windows-host",
    )

    # Assert
    assert stage_result.verdict == "error"
    assert stage_result.detail == "forced failure (--force-failure)"
    comp_path = config.storage_root / "harness-records" / "comparison-shipped.json"
    comp = json.loads(comp_path.read_text(encoding="utf-8"))
    assert comp["taketurn"]["equivalent"] is True
    assert comp["payload"]["equal"] is True
    assert child is not None
    assert child.status == "failed"


# ---------------------------------------------------------------------------
# Unit — parent record and parent_run_id
# ---------------------------------------------------------------------------


def test_parent_run_id_is_deterministic_and_matches_run_id_pattern() -> None:
    """parent_run_id is deterministic and matches ^run_[0-9a-f]{16}$."""
    # Arrange
    run_ids = ("run_a", "run_b")

    # Act
    first = clip09.parent_run_id(run_ids)
    second = clip09.parent_run_id(run_ids)

    # Assert
    assert first == second
    assert re.match(r"^run_[0-9a-f]{16}$", first)


def test_parent_run_id_raises_value_error_on_empty_input() -> None:
    """parent_run_id raises ValueError when given an empty sequence."""
    # Arrange & Act & Assert
    with pytest.raises(ValueError):
        clip09.parent_run_id(())


def test_force_failure_yields_exit_1_with_a_retained_failed_parent_record() -> None:
    """Forced failure produces error-then-drift, exit 1, and a failed parent RunRecord."""
    # Arrange
    stage_results = [
        StageResult(
            stage="shipped",
            run_id="run_a",
            package_path="/p/a",
            verdict="error",
            detail="forced failure (--force-failure)",
        ),
        StageResult(
            stage="patch-1",
            run_id="run_b",
            package_path="/p/b",
            verdict="drift",
            detail="detector=payload",
        ),
    ]
    child_records = [
        clip09.build_child_record(
            stage_results[0],
            build_id="shipped",
            patch_sha256=None,
            script="clip_09_replay_drift",
            clip="09",
            platform="windows",
            environment="windows-host",
            seed=42,
            started_utc=FIXED_NOW,
            finished_utc=FIXED_NOW,
            taketurn_version="0.1.0",
        ),
        clip09.build_child_record(
            stage_results[1],
            build_id="patch-1",
            patch_sha256="sha",
            script="clip_09_replay_drift",
            clip="09",
            platform="windows",
            environment="windows-host",
            seed=42,
            started_utc=FIXED_NOW,
            finished_utc=FIXED_NOW,
            taketurn_version="0.1.0",
        ),
    ]

    # Act
    verdict, code = clip09.decide_verdict(stage_results)
    parent = clip09.build_parent_record(
        stage_results,
        child_records,
        verdict=verdict,
        exit_code=code,
        script="clip_09_replay_drift",
        clip="09",
        platform="windows",
        environment="windows-host",
        seed=42,
        parent_run_id="run_0123456789abcdef",
        package_path="/p/parent",
        started_utc=FIXED_NOW,
        finished_utc=FIXED_NOW,
        taketurn_version="0.1.0",
    )

    # Assert
    assert verdict == "error-then-drift"
    assert code == 1
    assert parent.status == "failed"
    assert parent.exit_code == 1
    assert parent.verdict == "error-then-drift"
    assert parent.children == ("run_a", "run_b")
    assert parent.stages is not None and len(parent.stages) == 2
    assert parent.failure is not None
    assert parent.failure["error_type"] == "AssertionFailure"


def test_build_child_record_marks_a_drift_stage_as_failed_with_a_failure_dict() -> None:
    """build_child_record marks a drift stage failed with detail message and build metadata."""
    # Arrange
    stage_result = StageResult(
        stage="patch-1",
        run_id="run_b",
        package_path="/p/b",
        verdict="drift",
        detail="detector=payload",
    )

    # Act
    child = clip09.build_child_record(
        stage_result,
        build_id="patch-1",
        patch_sha256="sha",
        script="clip_09_replay_drift",
        clip="09",
        platform="windows",
        environment="windows-host",
        seed=42,
        started_utc=FIXED_NOW,
        finished_utc=FIXED_NOW,
        taketurn_version="0.1.0",
    )

    # Assert
    assert child.status == "failed"
    assert child.exit_code == 1
    assert child.failure is not None
    assert child.failure["message"] == "detector=payload"
    assert child.build == {"build_id": "patch-1", "patch_sha256": "sha"}


# ---------------------------------------------------------------------------
# Unit — guard_shipped_tree
# ---------------------------------------------------------------------------


def _make_git_config(tmp_path: Path) -> HarnessConfig:
    """Build a HarnessConfig whose game_root sits inside a fake .git repo root."""
    (tmp_path / ".git").mkdir()
    game_root = tmp_path / "demos" / "2048game"
    game_root.mkdir(parents=True)
    return HarnessConfig(
        game_root=game_root,
        game_python=Path(sys.executable),
        storage_root=tmp_path / "storage",
        window_title="Favur 2048",
        launch_timeout_s=5.0,
        teardown_budget_s=2.0,
        platform="windows",
    )


def test_guard_shipped_tree_returns_dirty_paths_from_porcelain_output(tmp_path: Path) -> None:
    """guard_shipped_tree extracts modified file paths from git status --porcelain output."""
    # Arrange
    config = _make_git_config(tmp_path)

    def _git_runner(cmd: Any, cwd: Path) -> tuple[int, str, str]:
        del cmd, cwd
        return (0, " M demos/2048game/src/game/app.py\n", "")

    # Act
    paths = clip09.guard_shipped_tree(_git_runner, config)

    # Assert
    assert paths == ["demos/2048game/src/game/app.py"]


def test_guard_shipped_tree_returns_empty_list_when_clean(tmp_path: Path) -> None:
    """guard_shipped_tree returns an empty list when porcelain output is empty."""
    # Arrange
    config = _make_git_config(tmp_path)

    def _git_runner(cmd: Any, cwd: Path) -> tuple[int, str, str]:
        del cmd, cwd
        return (0, "", "")

    # Act
    paths = clip09.guard_shipped_tree(_git_runner, config)

    # Assert
    assert paths == []


def test_guard_shipped_tree_raises_harness_error_git_missing_when_git_cannot_spawn(
    tmp_path: Path,
) -> None:
    """guard_shipped_tree raises HarnessError(reason='git_missing') when git raises OSError."""
    # Arrange
    config = _make_git_config(tmp_path)

    def _git_runner(cmd: Any, cwd: Path) -> tuple[int, str, str]:
        del cmd, cwd
        raise OSError("no git")

    # Act & Assert
    with pytest.raises(HarnessError) as exc_info:
        clip09.guard_shipped_tree(_git_runner, config)
    assert exc_info.value.reason == "git_missing"


def test_guard_shipped_tree_raises_harness_error_git_failed_on_non_zero_exit(
    tmp_path: Path,
) -> None:
    """guard_shipped_tree raises HarnessError(reason='git_failed') when git exits non-zero."""
    # Arrange
    config = _make_git_config(tmp_path)

    def _git_runner(cmd: Any, cwd: Path) -> tuple[int, str, str]:
        del cmd, cwd
        return (128, "", "fatal: not a git repository")

    # Act & Assert
    with pytest.raises(HarnessError) as exc_info:
        clip09.guard_shipped_tree(_git_runner, config)
    assert exc_info.value.reason == "git_failed"


# ---------------------------------------------------------------------------
# Source review — findings register (AC-5)
# ---------------------------------------------------------------------------


def test_findings_contains_fp503_with_run_id_platform_and_steps() -> None:
    """docs/findings.md records F-P5-03 with platform, run id, steps, and structural/equivalent details."""
    # Arrange
    findings_path = DEMO_ROOT / "docs" / "findings.md"
    text = findings_path.read_text(encoding="utf-8")

    # Act
    match = re.search(r"(?ms)^## F-P5-03\b.*?(?=^## |\Z)", text)

    # Assert
    assert match is not None, "Expected heading '## F-P5-03' in docs/findings.md"
    block = match.group(0)
    assert "- **Platform**: windows" in block
    assert "- **Run ID**: run_" in block
    assert "- **Steps**:" in block
    assert "equivalent" in block.lower()
    assert "structural" in block.lower()


# ---------------------------------------------------------------------------
# Review-pass regression pins — source load refusal & real library version
# ---------------------------------------------------------------------------


def test_source_package_load_tt142_refusal_yields_refused_and_exit_1(
    tmp_path: Path,
) -> None:
    """A TT-142 refusal from load_package maps to verdict 'refused' and skips replay_run."""
    # Arrange
    config = _make_config(tmp_path)
    turn = _FakeTurn()
    replay_called = False

    def _failing_load(t: Any, run_id: str) -> Any:
        del t, run_id
        raise _make_coded_error("TT-142", "source package schema drift")

    def _unexpected_replay(t: Any, source_id: str, sid: str) -> Any:
        nonlocal replay_called
        del t, source_id, sid
        replay_called = True
        return SimpleNamespace(run_id="run_bbbbbbbbbbbbbbbb")

    base_collabs = _make_collaborators(config)
    collabs = clip09.StageCollaborators(
        prepare_build=base_collabs.prepare_build,
        launch_game=base_collabs.launch_game,
        attach_game=base_collabs.attach_game,
        bind_instrument=base_collabs.bind_instrument,
        teardown=base_collabs.teardown,
        now=base_collabs.now,
        load_package=_failing_load,
        replay_run=_unexpected_replay,
        compare_runs=base_collabs.compare_runs,
        compare_payloads=base_collabs.compare_payloads,
    )
    buf = io.StringIO()

    # Act
    stage_result, child_record = clip09._run_stage(
        "shipped",
        keep=False,
        turn=turn,
        config=config,
        seed=42,
        source_run_id="run_3ffdc236b20c9ea4",
        collaborators=collabs,
        force_failure=False,
        stdout=buf,
        platform_label="windows",
        environment=None,
    )
    _, exit_code = clip09.decide_verdict(
        [
            stage_result,
            StageResult(
                stage="patch-1", run_id=None, package_path=None, verdict="drift", detail="ok"
            ),
        ]
    )

    # Assert
    assert not replay_called
    assert stage_result.verdict == "refused"
    assert "TT-142" in stage_result.detail
    assert "source package schema drift" in stage_result.detail
    assert child_record is not None
    assert child_record.status == "failed"
    assert exit_code == 1
    assert "TAKETURN_COMPARE stage=shipped refused=true code=TT-142" in buf.getvalue()


def test_library_version_reads_taketurn_package_version_when_turn_lacks_getter() -> None:
    """_library_version falls back to taketurn.get_library_version() when turn lacks the method."""
    # Arrange
    import taketurn

    turn_without_getter = SimpleNamespace()

    # Act
    version = clip09._library_version(turn_without_getter)

    # Assert
    assert version == str(taketurn.get_library_version())
    assert version != "unknown"


def test_write_comparison_record_fsyncs_before_replace(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T10 (AC-5): write_comparison_record calls os.fsync before os.replace and writes valid JSON."""
    # Arrange
    import os

    real_fsync = os.fsync
    fsync_calls: list[int] = []

    def _spy_fsync(fd: int) -> None:
        fsync_calls.append(fd)
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", _spy_fsync)
    record: dict[str, object] = {"schema": "taketurn.comparison.v1", "verdict": "drift"}

    # Act
    path = clip09.write_comparison_record(record, storage_root=tmp_path, stage="patch-1")

    # Assert
    assert len(fsync_calls) >= 1
    assert json.loads(path.read_text(encoding="utf-8")) == record


def test_write_comparison_record_interrupted_replace_leaves_no_partial_or_tmp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T11 (AC-5): Interrupted os.replace leaves no partial target file and no temp file behind."""
    # Arrange
    import os

    def _boom_replace(src: object, dst: object) -> None:
        del src, dst
        raise OSError("simulated crash")

    monkeypatch.setattr(os, "replace", _boom_replace)
    record: dict[str, object] = {"schema": "taketurn.comparison.v1", "verdict": "drift"}

    # Act
    with pytest.raises(OSError, match="simulated crash"):
        clip09.write_comparison_record(record, storage_root=tmp_path, stage="patch-1")

    # Assert
    records_dir = tmp_path / "harness-records"
    assert not (records_dir / "comparison-patch-1.json").exists()
    assert list(records_dir.glob(".comparison-patch-1-*.tmp")) == []


def test_clip09_stage_teardown_logs_warning_and_skips_shutdown(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T12 (AC-6): clip 09 _stage_teardown logs teardown failures at WARNING and does not call shutdown."""
    # Arrange
    import logging

    class _FailingInstrument:
        def detach(self, sid: str) -> None:
            raise RuntimeError(f"boom-{sid}")

    class _NoopSessions:
        def close(self, sid: str) -> None:
            del sid

        def list(self) -> list[object]:
            return []

    class _SpyTurn:
        def __init__(self) -> None:
            self.instrument = _FailingInstrument()
            self.sessions = _NoopSessions()
            self.shutdown_calls = 0

        def shutdown(self, **_kwargs: Any) -> None:
            self.shutdown_calls += 1

    fake_turn = _SpyTurn()

    # Act
    with caplog.at_level(logging.WARNING, logger="scripts.clip_09_replay_drift"):
        clip09._stage_teardown(fake_turn, ["sid-1"], [])

    # Assert
    assert fake_turn.shutdown_calls == 0
    assert any("instrument.detach(sid-1)" in rec.getMessage() for rec in caplog.records)

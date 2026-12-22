"""Headless unit tests for the Phase 5 Sprint 2 regression scenario catalogue and source recorder."""

from __future__ import annotations

import io
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace, TracebackType
from typing import Any

import pytest

from scripts._clip_common import DEFAULT_SEED, MOVE_AFTER_MS, SEEDED_BOARD, load_board_args
from scripts.clip_04_achievement import NEAR_UNLOCK_BOARD, TARGET_ACHIEVEMENT


@dataclass(frozen=True)
class _FakeStep:
    """Minimal StepResult test double."""

    operation_id: str
    index: int
    family: str
    verb: str
    status: str
    value: Any


@dataclass(frozen=True)
class _FakeResult:
    """Minimal SequenceResult test double."""

    run_id: str
    status: str
    failing_operation_id: str | None = None
    steps: tuple[_FakeStep, ...] = ()


@dataclass(frozen=True)
class _FakePackage:
    """Minimal RunPackage test double."""

    run_id: str
    status: str
    steps: tuple[_FakeStep, ...]


class _FakeInstrumentRecorder:
    """Records instrument.call invocations on a parent _FakeBuilder."""

    def __init__(self, calls: list[dict[str, Any]]) -> None:
        self._calls = calls

    def call(
        self,
        name: str,
        arguments: Mapping[str, Any] | None = None,
        *,
        instrument: str | None = None,
        timeout_ms: int = 5000,
        before_ms: int = 0,
        after_ms: int = 0,
    ) -> None:
        self._calls.append(
            {
                "kind": "instrument_call",
                "name": name,
                "arguments": dict(arguments) if arguments is not None else {},
                "instrument": instrument,
                "timeout_ms": timeout_ms,
                "before_ms": before_ms,
                "after_ms": after_ms,
            }
        )


class _FakeWindowRecorder:
    """Records window.key invocations on a parent _FakeBuilder."""

    def __init__(self, calls: list[dict[str, Any]]) -> None:
        self._calls = calls

    def key(
        self,
        key: str,
        *,
        before_ms: int = 0,
        after_ms: int = 0,
        label: str | None = None,
    ) -> None:
        self._calls.append(
            {
                "kind": "window_key",
                "name": key,
                "before_ms": before_ms,
                "after_ms": after_ms,
                "label": label,
            }
        )


class _FakeObserveRecorder:
    """Records observe.screenshot invocations on a parent _FakeBuilder."""

    def __init__(self, calls: list[dict[str, Any]]) -> None:
        self._calls = calls

    def screenshot(
        self,
        label: str | None = None,
        *,
        before_ms: int = 0,
        after_ms: int = 0,
    ) -> None:
        self._calls.append(
            {
                "kind": "screenshot",
                "label": label,
                "before_ms": before_ms,
                "after_ms": after_ms,
            }
        )


class _FakeBuilder:
    """Records interaction builder calls and returns a marker interaction."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.instrument = _FakeInstrumentRecorder(self.calls)
        self.window = _FakeWindowRecorder(self.calls)
        self.observe = _FakeObserveRecorder(self.calls)

    def run(self) -> dict[str, Any]:
        return {"interaction": True, "calls": list(self.calls)}


class _FakeRuns:
    """Configurable runs.load double."""

    def __init__(
        self,
        packages: Mapping[str, _FakePackage] | None = None,
        *,
        error: BaseException | None = None,
    ) -> None:
        self._packages = dict(packages) if packages is not None else {}
        self._error = error
        self.loaded_ids: list[str] = []

    def load(self, run_id: str) -> _FakePackage:
        self.loaded_ids.append(run_id)
        if self._error is not None:
            raise self._error
        return self._packages[run_id]


class _FakeWindowFacade:
    """No-op window.focus double that records focused session IDs."""

    def __init__(self) -> None:
        self.focused: list[str] = []

    def focus(self, session_id: str) -> None:
        self.focused.append(session_id)


class _FakeTurn:
    """Configurable TakeTurn facade double."""

    def __init__(
        self,
        results: list[_FakeResult | BaseException],
        packages: Mapping[str, _FakePackage] | None = None,
        *,
        load_error: BaseException | None = None,
    ) -> None:
        self._results = list(results)
        self.runs = _FakeRuns(packages, error=load_error)
        self.window = _FakeWindowFacade()
        self.interact_calls: list[dict[str, Any]] = []
        self.builders: list[_FakeBuilder] = []

    def interact(
        self,
        session_id: str,
        *,
        max_steps: int = 64,
        max_runtime_ms: int = 60_000,
        evidence: Any = None,
        recording: Any = None,
    ) -> _FakeBuilder:
        self.interact_calls.append(
            {
                "session_id": session_id,
                "max_steps": max_steps,
                "max_runtime_ms": max_runtime_ms,
                "evidence": evidence,
                "recording": recording,
            }
        )
        builder = _FakeBuilder()
        self.builders.append(builder)
        return builder

    def execute(self, interaction: Any) -> _FakeResult:
        item = self._results.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class _FakeLaunch:
    """Context-manager launch double recording (config, mode, seed)."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, Any, int | None]] = []
        self.procs: list[SimpleNamespace] = []

    def __call__(self, config: Any, mode: Any, *, seed: int | None = None) -> Any:
        self.calls.append((config, mode, seed))
        proc = SimpleNamespace(pid=1000 + len(self.procs), mode=mode, seed=seed)
        self.procs.append(proc)

        class _Ctx:
            def __enter__(self_inner) -> SimpleNamespace:
                return proc

            def __exit__(
                self_inner,
                exc_type: type[BaseException] | None,
                exc: BaseException | None,
                tb: TracebackType | None,
            ) -> bool:
                return False

        return _Ctx()


def _fake_attach(turn: Any, proc: Any) -> str:
    return "session-1"


def _fake_bind(turn: Any, session_id: str, *, instrument_id: str, game: Any) -> SimpleNamespace:
    return SimpleNamespace(instrument_id=instrument_id)


class _FakeTeardown:
    """Records bounded_teardown invocations."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, list[Any], list[Any]]] = []

    def __call__(self, turn: Any, sessions: list[Any], games: list[Any]) -> None:
        self.calls.append((turn, list(sessions), list(games)))


def _fake_library_version() -> str:
    return "test-version"


class _FakeContext:
    """Minimal ScriptContext double; intentionally omits recording_policy."""

    def __init__(self, turn: _FakeTurn) -> None:
        self.turn = turn
        self.steps: list[str] = []
        self.runs: list[Any] = []
        self.failed_message: str | None = None
        self.fail_count: int = 0

    def record_step(self, label: str) -> str:
        self.steps.append(label)
        return label

    def set_run(self, result: Any) -> None:
        self.runs.append(result)

    def fail(self, message: str) -> None:
        self.failed_message = message
        self.fail_count += 1


class _CodedError(Exception):
    """Exception carrying a TakeTurn-style error code attribute."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _make_steps_with_post_state(post_index: int, value: Any) -> tuple[_FakeStep, ...]:
    """Build a tuple of _FakeStep entries with an instrument/call step at post_index."""
    steps: list[_FakeStep] = []
    for idx in range(post_index + 1):
        if idx == post_index:
            steps.append(
                _FakeStep(
                    operation_id=f"op-{idx}",
                    index=idx,
                    family="instrument",
                    verb="call",
                    status="ok",
                    value=value,
                )
            )
        else:
            steps.append(
                _FakeStep(
                    operation_id=f"op-{idx}",
                    index=idx,
                    family="window",
                    verb="key",
                    status="ok",
                    value=None,
                )
            )
    return tuple(steps)


@pytest.fixture
def config(tmp_path: Path) -> SimpleNamespace:
    """Minimal HarnessConfig-shaped fixture rooted at tmp_path."""
    return SimpleNamespace(platform="windows", storage_root=tmp_path)


# ---------------------------------------------------------------------------
# Unit tests — catalogue (scripts/_regression_scenarios.py)
# ---------------------------------------------------------------------------


def test_catalogue_modules_unique_and_patch_targets_distinct() -> None:
    """AC-3: catalogue defines three scenarios with unique modules and distinct patch targets."""
    # Arrange
    from scripts._regression_scenarios import SCENARIO_NAMES, SCENARIOS

    # Act
    modules = [scenario.module for scenario in SCENARIOS]
    catches = [scenario.catches for scenario in SCENARIOS]

    # Assert
    assert len(SCENARIOS) == 3, f"Expected 3 scenarios, got {len(SCENARIOS)}"
    assert len(set(modules)) == 3, f"Duplicate scenario modules: {modules!r}"
    assert set(catches) == {
        "patch-1",
        "patch-2",
        "patch-3",
    }, f"Unexpected patch targets: {catches!r}"
    assert SCENARIO_NAMES == ("double_merge", "undo_score", "achievement")


def test_no_assertion_selects_high_score() -> None:
    """AC-3: no scenario assertion selects /high_score or any /high_score/* sub-pointer."""
    # Arrange
    from scripts._regression_scenarios import SCENARIOS

    # Act
    pointers = [assertion.pointer for scenario in SCENARIOS for assertion in scenario.assertions]

    # Assert
    assert pointers, "Expected at least one assertion across scenarios"
    for pointer in pointers:
        assert pointer != "/high_score" and not pointer.startswith(
            "/high_score/"
        ), f"Forbidden /high_score pointer found: {pointer!r}"


def test_assertion_rejects_high_score_at_construction() -> None:
    """ScenarioAssertion rejects /high_score at construction time."""
    # Arrange
    from scripts._regression_scenarios import ScenarioAssertion

    # Act & Assert
    with pytest.raises(ValueError):
        ScenarioAssertion(step_index=1, pointer="/high_score", equals=0)


def test_assertion_rejects_both_equals_and_contains() -> None:
    """ScenarioAssertion rejects setting both equals and contains."""
    # Arrange
    from scripts._regression_scenarios import ScenarioAssertion

    # Act & Assert
    with pytest.raises(ValueError):
        ScenarioAssertion(step_index=1, pointer="/score", equals=0, contains=0)


def test_each_scenario_loads_board_before_first_key_and_reads_state_after_last_key() -> None:
    """Every scenario loads the board before the first physical key, reads state after the last key, and ends with a screenshot."""
    # Arrange
    from scripts._regression_scenarios import SCENARIOS

    # Act & Assert
    for scenario in SCENARIOS:
        load_indices = [
            idx
            for idx, step in enumerate(scenario.steps)
            if step.kind == "instrument_call" and step.name == "load_board"
        ]
        key_indices = [idx for idx, step in enumerate(scenario.steps) if step.kind == "window_key"]
        state_indices = [
            idx
            for idx, step in enumerate(scenario.steps)
            if step.kind == "instrument_call" and step.name == "get_state"
        ]
        assert load_indices, f"{scenario.name}: missing load_board step"
        assert key_indices, f"{scenario.name}: missing window_key step"
        assert state_indices, f"{scenario.name}: missing get_state step"
        assert (
            load_indices[0] < key_indices[0]
        ), f"{scenario.name}: load_board must precede first key"
        assert any(
            idx > key_indices[-1] for idx in state_indices
        ), f"{scenario.name}: get_state must follow last key"
        assert (
            scenario.steps[-1].kind == "screenshot"
        ), f"{scenario.name}: last step must be screenshot"


def test_double_merge_board_row_exercises_single_merge_next_to_4() -> None:
    """double_merge board starts with [2, 2, 4, 0] and asserts the merged pair, score, and move_count 0->1."""
    # Arrange
    from scripts._regression_scenarios import scenario_for

    # Act
    scenario = scenario_for("double_merge")
    by_step_ptr = {(a.step_index, a.pointer): a for a in scenario.assertions}

    # Assert
    assert tuple(scenario.board[0]) == (2, 2, 4, 0)
    assert by_step_ptr[(3, "/board/0/0")].equals == 4
    assert by_step_ptr[(3, "/board/0/1")].equals == 4
    assert by_step_ptr[(3, "/score")].equals == 4
    assert by_step_ptr[(3, "/move_count")].equals == 1
    assert by_step_ptr[(1, "/move_count")].equals == 0


def test_undo_score_and_achievement_assertions_match_design() -> None:
    """undo_score and achievement scenarios carry the designed boards, keys, and assertions."""
    # Arrange
    from scripts._regression_scenarios import scenario_for

    # Act
    undo = scenario_for("undo_score")
    ach = scenario_for("achievement")
    undo_by_ptr = {a.pointer: a for a in undo.assertions}
    ach_by_ptr = {a.pointer: a for a in ach.assertions}
    undo_keys = [step.name for step in undo.steps if step.kind == "window_key"]

    # Assert
    assert undo_by_ptr["/score"].equals == 0
    assert undo_by_ptr["/board"].equals == [list(row) for row in SEEDED_BOARD]
    assert undo_by_ptr["/history_depth"].equals == 0
    assert "u" in undo_keys
    assert ach_by_ptr["/achievements_unlocked"].contains == TARGET_ACHIEVEMENT
    assert [list(row) for row in ach.board] == [list(row) for row in NEAR_UNLOCK_BOARD]


def test_select_scenarios_rejects_unknown_name() -> None:
    """select_scenarios raises KeyError for an unknown scenario selector."""
    # Arrange
    from scripts._regression_scenarios import select_scenarios

    # Act & Assert
    with pytest.raises(KeyError):
        select_scenarios("nope")


def test_select_scenarios_all_returns_three_in_order() -> None:
    """select_scenarios('all') returns all three scenarios in canonical order."""
    # Arrange
    from scripts._regression_scenarios import select_scenarios

    # Act
    result = select_scenarios("all")

    # Assert
    assert tuple(s.name for s in result) == ("double_merge", "undo_score", "achievement")


# ---------------------------------------------------------------------------
# Unit tests — recorder (scripts/record_regression_sources.py)
# ---------------------------------------------------------------------------


def test_build_interaction_emits_steps_in_order_with_mcp_selector() -> None:
    """build_interaction emits scenario steps in order with instrument='mcp' and expected args."""
    # Arrange
    from scripts._regression_scenarios import scenario_for
    from scripts.record_regression_sources import build_interaction

    builder = _FakeBuilder()
    scenario = scenario_for("undo_score")

    # Act
    build_interaction(builder, scenario)

    # Assert
    summary = [(c["kind"], c.get("name") or c.get("label")) for c in builder.calls]
    assert summary == [
        ("instrument_call", "load_board"),
        ("instrument_call", "get_state"),
        ("window_key", "left"),
        ("window_key", "u"),
        ("instrument_call", "get_state"),
        ("screenshot", "final"),
    ]
    instrument_calls = [c for c in builder.calls if c["kind"] == "instrument_call"]
    assert all(c["instrument"] == "mcp" for c in instrument_calls)
    undo_call = next(c for c in builder.calls if c["kind"] == "window_key" and c["name"] == "u")
    assert undo_call["after_ms"] == MOVE_AFTER_MS
    assert instrument_calls[0]["arguments"] == load_board_args(list(SEEDED_BOARD), score=0)


def test_recorder_builds_no_frame_recording_policy_and_always_evidence(
    config: SimpleNamespace,
    tmp_path: Path,
) -> None:
    """AC-2, AC-4: recorder passes RecordingPolicy(frames=False, video='off') and EvidencePolicy(retention='always')."""
    # Arrange
    from scripts._regression_scenarios import scenario_for
    from scripts.record_regression_sources import record_scenario

    run_dir = tmp_path / "runs" / "run-1"
    run_dir.mkdir(parents=True)
    post_state = {
        "board": [[4, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
        "score": 4,
        "move_count": 1,
    }
    package = _FakePackage(
        run_id="run-1",
        status="completed",
        steps=_make_steps_with_post_state(3, post_state),
    )
    turn = _FakeTurn([_FakeResult(run_id="run-1", status="completed")], {"run-1": package})
    launch = _FakeLaunch()
    teardown = _FakeTeardown()

    # Act
    outcome = record_scenario(
        turn,
        config,
        scenario_for("double_merge"),
        launch=launch,
        attach=_fake_attach,
        bind=_fake_bind,
        teardown=teardown,
        stdout=io.StringIO(),
    )

    # Assert
    assert outcome.passed is True
    assert len(turn.interact_calls) == 1
    interact_kwargs = turn.interact_calls[0]
    assert interact_kwargs["recording"].frames is False
    assert interact_kwargs["recording"].video == "off"
    assert interact_kwargs["evidence"].retention == "always"


def test_successful_scenario_yields_pointer_check_and_passed_run_line(
    config: SimpleNamespace,
    tmp_path: Path,
) -> None:
    """AC-1, AC-2: successful recording yields loaded/resolved pointer_check and prints passed run lines."""
    # Arrange
    from scripts._regression_scenarios import scenario_for
    from scripts.record_regression_sources import record_scenario

    run_dir = tmp_path / "runs" / "run-1"
    run_dir.mkdir(parents=True)
    post_state = {
        "board": [[4, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
        "score": 4,
        "move_count": 1,
    }
    package = _FakePackage(
        run_id="run-1",
        status="completed",
        steps=_make_steps_with_post_state(3, post_state),
    )
    turn = _FakeTurn([_FakeResult(run_id="run-1", status="completed")], {"run-1": package})
    stdout = io.StringIO()

    # Act
    outcome = record_scenario(
        turn,
        config,
        scenario_for("double_merge"),
        launch=_FakeLaunch(),
        attach=_fake_attach,
        bind=_fake_bind,
        teardown=_FakeTeardown(),
        stdout=stdout,
    )

    # Assert
    assert outcome.passed is True
    assert outcome.pointer_check is not None
    assert outcome.pointer_check.loaded is True
    assert outcome.pointer_check.pointers_resolved is True
    assert outcome.pointer_check.missing_pointers == ()
    assert outcome.pointer_check.step_index == 3
    assert outcome.package_path == str(run_dir)
    output = stdout.getvalue()
    assert "SCENARIO=double_merge" in output
    assert "RUN_ID=run-1" in output
    assert "RUN_STATUS=passed" in output


def test_failed_interaction_exits_1_and_writes_no_index(
    config: SimpleNamespace,
    tmp_path: Path,
) -> None:
    """AC-4: failed interaction returns exit code 1 and does not write the source index."""
    # Arrange
    from scripts._regression_scenarios import select_scenarios
    from scripts.record_regression_sources import record_all

    turn = _FakeTurn([_FakeResult(run_id="run-1", status="failed", failing_operation_id="op-3")])
    ctx = _FakeContext(turn)
    index_path = tmp_path / "regression-sources.json"

    # Act
    outcomes, code = record_all(
        ctx,
        config,
        select_scenarios("all"),
        stdout=io.StringIO(),
        launch=_FakeLaunch(),
        attach=_fake_attach,
        bind=_fake_bind,
        teardown=_FakeTeardown(),
        index_path=index_path,
        library_version=_fake_library_version,
    )

    # Assert
    assert code == 1
    assert len(outcomes) == 1
    assert outcomes[0].passed is False
    assert index_path.exists() is False


def test_tt144_on_reload_marks_loaded_false_and_exits_1(
    config: SimpleNamespace,
    tmp_path: Path,
) -> None:
    """AC-2, AC-4: TT-144 on turn.runs.load marks loaded=False, pointers_resolved=False, and returns 1."""
    # Arrange
    from scripts._regression_scenarios import select_scenarios
    from scripts.record_regression_sources import record_all

    turn = _FakeTurn(
        [_FakeResult(run_id="run-1", status="completed")],
        load_error=_CodedError("TT-144", "corrupt or frames-only package"),
    )
    ctx = _FakeContext(turn)
    index_path = tmp_path / "regression-sources.json"

    # Act
    outcomes, code = record_all(
        ctx,
        config,
        select_scenarios("double_merge"),
        stdout=io.StringIO(),
        launch=_FakeLaunch(),
        attach=_fake_attach,
        bind=_fake_bind,
        teardown=_FakeTeardown(),
        index_path=index_path,
        library_version=_fake_library_version,
    )

    # Assert
    assert code == 1
    assert outcomes[0].pointer_check is not None
    assert outcomes[0].pointer_check.loaded is False
    assert outcomes[0].pointer_check.pointers_resolved is False
    assert index_path.exists() is False


def test_missing_pointer_yields_pointers_resolved_false_naming_pointer_and_exits_1(
    config: SimpleNamespace,
    tmp_path: Path,
) -> None:
    """AC-4: missing selected pointer sets pointers_resolved=False, names '/score', and returns 1."""
    # Arrange
    from scripts._regression_scenarios import select_scenarios
    from scripts.record_regression_sources import record_all

    (tmp_path / "runs" / "run-1").mkdir(parents=True)
    incomplete_state = {
        "board": [[4, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
        "move_count": 1,
    }
    package = _FakePackage(
        run_id="run-1",
        status="completed",
        steps=_make_steps_with_post_state(3, incomplete_state),
    )
    turn = _FakeTurn([_FakeResult(run_id="run-1", status="completed")], {"run-1": package})
    ctx = _FakeContext(turn)
    index_path = tmp_path / "regression-sources.json"

    # Act
    outcomes, code = record_all(
        ctx,
        config,
        select_scenarios("double_merge"),
        stdout=io.StringIO(),
        launch=_FakeLaunch(),
        attach=_fake_attach,
        bind=_fake_bind,
        teardown=_FakeTeardown(),
        index_path=index_path,
        library_version=_fake_library_version,
    )

    # Assert
    assert code == 1
    assert outcomes[0].passed is False
    assert outcomes[0].pointer_check is not None
    assert outcomes[0].pointer_check.pointers_resolved is False
    assert "/score" in outcomes[0].pointer_check.missing_pointers
    assert index_path.exists() is False


def test_post_step_not_instrument_call_yields_pointers_resolved_false() -> None:
    """AC-2: check_pointer_resolution fails when the post-read step is not an instrument/call."""
    # Arrange
    from scripts._regression_scenarios import scenario_for
    from scripts.record_regression_sources import check_pointer_resolution

    steps = tuple(
        _FakeStep(
            operation_id=f"op-{idx}",
            index=idx,
            family="window",
            verb="key",
            status="ok",
            value=None,
        )
        for idx in range(4)
    )
    package = _FakePackage(run_id="run-1", status="completed", steps=steps)

    # Act
    check = check_pointer_resolution(package, scenario_for("double_merge"))

    # Assert
    assert check.loaded is True
    assert check.pointers_resolved is False
    assert set(check.missing_pointers) == {"/board/0/0", "/board/0/1", "/score", "/move_count"}


def test_post_step_index_beyond_steps_yields_pointers_resolved_false() -> None:
    """AC-2: check_pointer_resolution fails when the post-read index exceeds len(package.steps)."""
    # Arrange
    from scripts._regression_scenarios import scenario_for
    from scripts.record_regression_sources import check_pointer_resolution

    package = _FakePackage(run_id="run-1", status="completed", steps=())

    # Act
    check = check_pointer_resolution(package, scenario_for("double_merge"))

    # Assert
    assert check.pointers_resolved is False
    assert check.step_index == 3


def test_all_scenarios_succeed_and_index_written_atomically(
    config: SimpleNamespace,
    tmp_path: Path,
) -> None:
    """AC-1, AC-2: all three scenarios succeed and regression-sources.json is written atomically."""
    # Arrange
    from scripts._regression_scenarios import select_scenarios
    from scripts.record_regression_sources import SOURCE_INDEX_SCHEMA, record_all

    for run_id in ("run-dm", "run-undo", "run-ach"):
        (tmp_path / "runs" / run_id).mkdir(parents=True)

    packages = {
        "run-dm": _FakePackage(
            run_id="run-dm",
            status="completed",
            steps=_make_steps_with_post_state(
                3,
                {
                    "board": [[4, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
                    "score": 4,
                    "move_count": 1,
                },
            ),
        ),
        "run-undo": _FakePackage(
            run_id="run-undo",
            status="completed",
            steps=_make_steps_with_post_state(
                4,
                {
                    "score": 0,
                    "board": [list(row) for row in SEEDED_BOARD],
                    "history_depth": 0,
                },
            ),
        ),
        "run-ach": _FakePackage(
            run_id="run-ach",
            status="completed",
            steps=_make_steps_with_post_state(
                3,
                {"achievements_unlocked": [TARGET_ACHIEVEMENT]},
            ),
        ),
    }
    results = [
        _FakeResult(run_id="run-dm", status="completed"),
        _FakeResult(run_id="run-undo", status="completed"),
        _FakeResult(run_id="run-ach", status="completed"),
    ]
    turn = _FakeTurn(results, packages)
    ctx = _FakeContext(turn)
    index_path = tmp_path / "regression-sources.json"

    # Act
    outcomes, code = record_all(
        ctx,
        config,
        select_scenarios("all"),
        stdout=io.StringIO(),
        launch=_FakeLaunch(),
        attach=_fake_attach,
        bind=_fake_bind,
        teardown=_FakeTeardown(),
        utc_now=lambda: "2026-12-18T00:00:00Z",
        index_path=index_path,
        library_version=_fake_library_version,
    )

    # Assert
    assert code == 0
    assert len(outcomes) == 3
    assert index_path.exists()
    data = json.loads(index_path.read_text(encoding="utf-8"))
    assert data["schema"] == SOURCE_INDEX_SCHEMA
    assert data["platform"] == config.platform
    assert data["recorded_utc"] == "2026-12-18T00:00:00Z"
    assert set(data["scenarios"]) == {"double_merge", "undo_score", "achievement"}
    for name in ("double_merge", "undo_score", "achievement"):
        entry = data["scenarios"][name]
        assert entry["run_id"]
        assert entry["package_path"]
        assert entry["game_seed"] == DEFAULT_SEED
        assert entry["taketurn_version"] == "test-version"
        assert entry["pointer_check"]["loaded"] is True
        assert entry["pointer_check"]["pointers_resolved"] is True
    assert list(tmp_path.glob("*.tmp*")) == []


def test_second_failing_scenario_leaves_existing_index_untouched(
    config: SimpleNamespace,
    tmp_path: Path,
) -> None:
    """AC-4: a second failing scenario returns 1 and leaves a pre-existing index byte-identical."""
    # Arrange
    from scripts._regression_scenarios import select_scenarios
    from scripts.record_regression_sources import record_all

    (tmp_path / "runs" / "run-dm").mkdir(parents=True)
    index_path = tmp_path / "regression-sources.json"
    original_bytes = b'{"schema": "taketurn-demo/regression-sources/1", "scenarios": {}}\n'
    index_path.write_bytes(original_bytes)

    dm_pkg = _FakePackage(
        run_id="run-dm",
        status="completed",
        steps=_make_steps_with_post_state(
            3,
            {
                "board": [[4, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
                "score": 4,
                "move_count": 1,
            },
        ),
    )
    results = [
        _FakeResult(run_id="run-dm", status="completed"),
        _FakeResult(run_id="run-undo", status="failed", failing_operation_id="op-2"),
    ]
    turn = _FakeTurn(results, {"run-dm": dm_pkg})
    ctx = _FakeContext(turn)

    # Act
    outcomes, code = record_all(
        ctx,
        config,
        select_scenarios("all"),
        stdout=io.StringIO(),
        launch=_FakeLaunch(),
        attach=_fake_attach,
        bind=_fake_bind,
        teardown=_FakeTeardown(),
        index_path=index_path,
        library_version=_fake_library_version,
    )

    # Assert
    assert code == 1
    assert len(outcomes) == 2
    assert outcomes[0].passed is True
    assert outcomes[1].passed is False
    assert index_path.read_bytes() == original_bytes


def test_seed_override_applies_to_launch_and_index(
    config: SimpleNamespace,
    tmp_path: Path,
) -> None:
    """AC-1: explicit --seed overrides both launch_game seed and index game_seed."""
    # Arrange
    from scripts._regression_scenarios import select_scenarios
    from scripts.record_regression_sources import record_all

    (tmp_path / "runs" / "run-dm").mkdir(parents=True)
    dm_pkg = _FakePackage(
        run_id="run-dm",
        status="completed",
        steps=_make_steps_with_post_state(
            3,
            {
                "board": [[4, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
                "score": 4,
                "move_count": 1,
            },
        ),
    )
    turn = _FakeTurn([_FakeResult(run_id="run-dm", status="completed")], {"run-dm": dm_pkg})
    ctx = _FakeContext(turn)
    launch = _FakeLaunch()
    index_path = tmp_path / "index.json"

    # Act
    outcomes, code = record_all(
        ctx,
        config,
        select_scenarios("double_merge"),
        seed=7,
        stdout=io.StringIO(),
        launch=launch,
        attach=_fake_attach,
        bind=_fake_bind,
        teardown=_FakeTeardown(),
        index_path=index_path,
        library_version=_fake_library_version,
    )

    # Assert
    assert code == 0
    assert outcomes[0].passed is True
    assert launch.calls[0][2] == 7
    data = json.loads(index_path.read_text(encoding="utf-8"))
    assert data["scenarios"]["double_merge"]["game_seed"] == 7


def test_write_index_atomic_removes_temp_on_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """write_index_atomic cleans up its temporary file when os.replace fails."""
    # Arrange
    from scripts.record_regression_sources import write_index_atomic

    target = tmp_path / "index.json"

    def _boom(src: Any, dst: Any) -> None:
        raise OSError("simulated replace failure")

    monkeypatch.setattr(os, "replace", _boom)

    # Act & Assert
    with pytest.raises(OSError, match="simulated replace failure"):
        write_index_atomic(target, {"schema": "test"})
    assert target.exists() is False
    assert list(tmp_path.glob("*.tmp*")) == []


def test_teardown_always_called_on_scenario_failure(config: SimpleNamespace) -> None:
    """AC-4: bounded_teardown is always called when turn.execute raises."""
    # Arrange
    from scripts._regression_scenarios import scenario_for
    from scripts.record_regression_sources import record_scenario

    turn = _FakeTurn([_CodedError("TT-125", "step failed")])
    launch = _FakeLaunch()
    teardown = _FakeTeardown()

    # Act & Assert
    with pytest.raises(_CodedError, match="step failed"):
        record_scenario(
            turn,
            config,
            scenario_for("double_merge"),
            launch=launch,
            attach=_fake_attach,
            bind=_fake_bind,
            teardown=teardown,
            stdout=io.StringIO(),
        )
    assert len(teardown.calls) == 1
    td_turn, td_sessions, td_games = teardown.calls[0]
    assert td_turn is turn
    assert td_sessions == ["session-1"]
    assert td_games == [launch.procs[0]]


def test_missing_package_directory_fails_scenario(
    config: SimpleNamespace,
    tmp_path: Path,
) -> None:
    """AC-1: missing runs/<run_id> directory fails the scenario with detail='package_path unresolved'."""
    # Arrange
    from scripts._regression_scenarios import scenario_for
    from scripts.record_regression_sources import record_scenario

    post_state = {
        "board": [[4, 4, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
        "score": 4,
        "move_count": 1,
    }
    package = _FakePackage(
        run_id="run-1",
        status="completed",
        steps=_make_steps_with_post_state(3, post_state),
    )
    turn = _FakeTurn([_FakeResult(run_id="run-1", status="completed")], {"run-1": package})

    # Act
    outcome = record_scenario(
        turn,
        config,
        scenario_for("double_merge"),
        launch=_FakeLaunch(),
        attach=_fake_attach,
        bind=_fake_bind,
        teardown=_FakeTeardown(),
        stdout=io.StringIO(),
    )

    # Assert
    assert outcome.passed is False
    assert outcome.package_path is None
    assert outcome.detail == "package_path unresolved"


def test_teardown_scenario_sessions_logs_warning_and_skips_shutdown(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """T15 (AC-6): _teardown_scenario_sessions logs failures at WARNING and does not call shutdown."""
    # Arrange
    import logging

    from scripts import record_regression_sources

    class _NoopInstrument:
        def detach(self, sid: str) -> None:
            del sid

    class _FailingSessions:
        def close(self, sid: str) -> None:
            raise RuntimeError(f"close-boom-{sid}")

        def list(self) -> list[object]:
            return []

    class _SpyTurn:
        def __init__(self) -> None:
            self.instrument = _NoopInstrument()
            self.sessions = _FailingSessions()
            self.shutdown_calls = 0

        def shutdown(self, **_kwargs: object) -> None:
            self.shutdown_calls += 1

    fake_turn = _SpyTurn()

    # Act
    with caplog.at_level(logging.WARNING, logger="scripts.record_regression_sources"):
        record_regression_sources._teardown_scenario_sessions(fake_turn, ["s1"], [])

    # Assert
    assert fake_turn.shutdown_calls == 0
    assert any("sessions.close(s1)" in rec.getMessage() for rec in caplog.records)

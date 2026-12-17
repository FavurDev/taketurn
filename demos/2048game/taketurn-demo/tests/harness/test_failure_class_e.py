"""Headless failure-class (e) tests for harness.script (Phase 4 Sprint 2 Task 4).

Stdlib + pytest only; no taketurn import, no display, no subprocess, no socket.
"""

from __future__ import annotations

import ast
import io
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import harness
import pytest
from harness.config import HarnessConfig
from harness.errors import AttachError, HarnessError, InstrumentError, LaunchError
from harness.script import (
    LABEL_ACHIEVEMENT,
    LABEL_FINAL,
    LABEL_GAME_OVER,
    LABEL_SETUP,
    LABEL_START,
    AssertionFailure,
    ScriptContext,
    build_parser,
    label_move,
    label_undo,
    parse_args,
    run_script,
)


@dataclass
class FakeVideo:
    """Minimal VideoOutcome double."""

    status: str = "recorded"


@dataclass
class FakeResult:
    """Minimal SequenceResult double."""

    run_id: str
    frames_captured: int = 0
    video: FakeVideo | None = None
    failing_operation_id: str | None = None
    seed: int | None = None


@dataclass
class FakeRunSummary:
    """Minimal run catalog summary double."""

    run_id: str
    package_path: str


class FakeRuns:
    """Minimal runs facade double."""

    def __init__(self, entries: list[FakeRunSummary] | None = None) -> None:
        self._entries = entries or []

    def list(self) -> list[FakeRunSummary]:
        return list(self._entries)


class FakeTurn:
    """Minimal TakeTurn facade double."""

    def __init__(
        self,
        storage_root: Path | str = "",
        entries: list[FakeRunSummary] | None = None,
    ) -> None:
        self.storage_root = Path(storage_root) if storage_root else Path(".")
        self.runs = FakeRuns(entries)
        self.shutdown_calls: list[float] = []

    def get_library_version(self) -> str:
        return "0.0.test"

    def shutdown(self, timeout_s: float = 5.0) -> None:
        self.shutdown_calls.append(timeout_s)


class FakeTurnFactory:
    """Callable turn factory double that returns a FakeTurn or raises a scripted error."""

    def __init__(self, turn: FakeTurn | None = None, error: Exception | None = None) -> None:
        self._turn = turn
        self._error = error
        self.calls: list[Path | str] = []

    def __call__(self, *, storage_root: Path | str) -> FakeTurn:
        self.calls.append(storage_root)
        if self._error is not None:
            raise self._error
        if self._turn is not None:
            return self._turn
        return FakeTurn(storage_root=storage_root)


class FakeTT125(Exception):
    """Minimal TT-125 SequenceStepError double (duck-typed, no taketurn import)."""

    code: str = "TT-125"

    def __init__(
        self,
        message: str = "step failed",
        *,
        operation_id: str = "op_1",
        index: int = 0,
        result: FakeResult | None = None,
    ) -> None:
        super().__init__(message)
        self.operation_id = operation_id
        self.index = index
        self.result = result


class FakeExit:
    """Exit seam double recording every exit code without raising SystemExit."""

    def __init__(self) -> None:
        self.codes: list[int] = []

    def __call__(self, code: int) -> None:
        self.codes.append(code)


def make_config(tmp_path: Path, *, platform: str = "windows") -> HarnessConfig:
    """Build a HarnessConfig rooted at tmp_path."""
    return HarnessConfig(
        game_root=tmp_path / "game",
        game_python=tmp_path / "python",
        storage_root=tmp_path,
        window_title="Favur 2048",
        launch_timeout_s=60.0,
        teardown_budget_s=10.0,
        platform=platform,
    )


def _read_record(tmp_path: Path, run_id: str) -> dict[str, Any]:
    path = tmp_path / "harness-records" / f"{run_id}.json"
    return json.loads(path.read_text(encoding="utf-8"))


# --- Success path (AC-1 baseline) ---


def test_success_prints_passed_run_lines_writes_record_and_exits_0(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Arrange
    config = make_config(tmp_path, platform="windows")
    turn_factory = FakeTurnFactory(FakeTurn(storage_root=tmp_path))
    exit_seam = FakeExit()
    stdout = io.StringIO()
    run_id = "run_00000000000000aa"

    # Act
    with run_script(
        "clip_01_black_box_play",
        "01",
        config,
        turn_factory=turn_factory,
        exit=exit_seam,
        stdout=stdout,
    ) as ctx:
        ctx.record_step("move-00001")
        ctx.set_run(FakeResult(run_id=run_id, frames_captured=4, video=FakeVideo("recorded")))

    # Assert
    expected_pkg = str(tmp_path / "runs" / run_id)
    lines = stdout.getvalue().splitlines()
    assert lines[-3:] == [
        f"RUN_ID={run_id}",
        f"RUN_PACKAGE={expected_pkg}",
        "RUN_STATUS=passed",
    ]
    assert exit_seam.codes == [0]
    record = _read_record(tmp_path, run_id)
    assert record["status"] == "passed"
    assert record["exit_code"] == 0
    assert record["failure"] is None
    assert record["recording"] == {"requested": "video", "used": "video", "frame_count": 4}
    assert record["platform"] == "windows"
    assert record["started_utc"].endswith("Z")
    assert record["finished_utc"].endswith("Z")
    assert capsys.readouterr().err == ""


# --- Forced failure (AC-1) ---


def test_force_failure_stops_at_first_error_prints_failed_run_lines_and_exits_1(
    tmp_path: Path,
) -> None:
    # Arrange
    config = make_config(tmp_path)
    turn_factory = FakeTurnFactory(FakeTurn(storage_root=tmp_path))
    exit_seam = FakeExit()
    stdout = io.StringIO()
    run_id = "run_00000000000000a1"

    # Act
    with run_script(
        "clip_01_black_box_play",
        "01",
        config,
        force_failure=True,
        turn_factory=turn_factory,
        exit=exit_seam,
        stdout=stdout,
    ) as ctx:
        ctx.record_step("move-00001")
        ctx.set_run(FakeResult(run_id=run_id, frames_captured=3, video=FakeVideo("recorded")))

    # Assert
    expected_pkg = str(tmp_path / "runs" / run_id)
    assert stdout.getvalue().splitlines()[-3:] == [
        f"RUN_ID={run_id}",
        f"RUN_PACKAGE={expected_pkg}",
        "RUN_STATUS=failed",
    ]
    assert exit_seam.codes == [1]
    record = _read_record(tmp_path, run_id)
    assert record["status"] == "failed"
    assert record["exit_code"] == 1
    assert record["failure"] == {
        "step": "move-00001",
        "error_type": "AssertionFailure",
        "message": "forced failure (--force-failure)",
    }


def test_force_failure_does_not_overwrite_an_earlier_failure(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Arrange
    config = make_config(tmp_path)
    turn_factory = FakeTurnFactory(FakeTurn(storage_root=tmp_path))
    exit_seam = FakeExit()
    stdout = io.StringIO()
    run_id = "run_00000000000000a2"

    # Act
    with run_script(
        "clip_01_black_box_play",
        "01",
        config,
        force_failure=True,
        turn_factory=turn_factory,
        exit=exit_seam,
        stdout=stdout,
    ) as ctx:
        ctx.fail("first assertion failed")
        ctx.set_run(FakeResult(run_id=run_id, frames_captured=1, video=FakeVideo("unavailable")))

    # Assert
    record = _read_record(tmp_path, run_id)
    assert record["status"] == "failed"
    assert record["failure"]["message"] == "first assertion failed"
    assert exit_seam.codes == [1]
    err = capsys.readouterr().err
    assert "forced failure (--force-failure)" not in stdout.getvalue()
    assert "forced failure (--force-failure)" not in err
    assert "forced failure (--force-failure)" not in json.dumps(record)


# --- TT-125 partial capture ---


def test_tt125_step_failure_captures_partial_result_and_exits_1(tmp_path: Path) -> None:
    # Arrange
    config = make_config(tmp_path)
    turn_factory = FakeTurnFactory(FakeTurn(storage_root=tmp_path))
    exit_seam = FakeExit()
    stdout = io.StringIO()
    run_id = "run_00000000000000bb"

    # Act
    with run_script(
        "clip_02_mcp_play",
        "02",
        config,
        turn_factory=turn_factory,
        exit=exit_seam,
        stdout=stdout,
    ) as ctx:
        ctx.record_step("move-00007")
        raise FakeTT125(
            "step op_7 failed",
            operation_id="op_7",
            index=6,
            result=FakeResult(run_id=run_id, frames_captured=2, video=FakeVideo("unavailable")),
        )

    # Assert
    expected_pkg = str(tmp_path / "runs" / run_id)
    assert stdout.getvalue().splitlines()[-3:] == [
        f"RUN_ID={run_id}",
        f"RUN_PACKAGE={expected_pkg}",
        "RUN_STATUS=failed",
    ]
    assert exit_seam.codes == [1]
    record = _read_record(tmp_path, run_id)
    assert record["status"] == "failed"
    assert record["failure"]["error_type"] == "SequenceStepError"
    assert record["recording"] == {"requested": "video", "used": "frames", "frame_count": 2}


def test_tt125_without_result_prints_none_run_lines_and_exits_1(tmp_path: Path) -> None:
    # Arrange
    config = make_config(tmp_path)
    turn_factory = FakeTurnFactory(FakeTurn(storage_root=tmp_path))
    exit_seam = FakeExit()
    stdout = io.StringIO()

    # Act
    with run_script(
        "clip_02_mcp_play",
        "02",
        config,
        turn_factory=turn_factory,
        exit=exit_seam,
        stdout=stdout,
    ):
        raise FakeTT125("step op_1 failed", operation_id="op_1", result=None)

    # Assert
    assert stdout.getvalue().splitlines() == [
        "RUN_ID=none",
        "RUN_PACKAGE=none",
        "RUN_STATUS=failed",
    ]
    assert exit_seam.codes == [1]
    records_dir = tmp_path / "harness-records"
    assert not records_dir.exists() or list(records_dir.iterdir()) == []


# --- Setup failure before any run id (AC-2) ---


def test_setup_error_before_run_id_prints_none_and_exits_2(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Arrange
    config = make_config(tmp_path)
    turn_factory = FakeTurnFactory(error=LaunchError("child exited", reason="early_exit"))
    exit_seam = FakeExit()
    stdout = io.StringIO()

    # Act
    with run_script(
        "clip_01_black_box_play",
        "01",
        config,
        turn_factory=turn_factory,
        exit=exit_seam,
        stdout=stdout,
    ) as ctx:
        _ = ctx.turn

    # Assert
    assert stdout.getvalue().splitlines() == [
        "RUN_ID=none",
        "RUN_PACKAGE=none",
        "RUN_STATUS=failed",
    ]
    assert exit_seam.codes == [2]
    records_dir = tmp_path / "harness-records"
    assert not records_dir.exists() or list(records_dir.iterdir()) == []
    err_lines = capsys.readouterr().err.splitlines()
    assert len(err_lines) == 1
    assert err_lines[0].startswith("harness: LaunchError(early_exit)")
    assert "child exited" in err_lines[0]


def test_body_harness_error_before_run_id_exits_2(tmp_path: Path) -> None:
    # Arrange
    config = make_config(tmp_path)
    turn_factory = FakeTurnFactory(FakeTurn(storage_root=tmp_path))
    exit_seam = FakeExit()
    stdout = io.StringIO()

    # Act
    with run_script(
        "clip_01_black_box_play",
        "01",
        config,
        turn_factory=turn_factory,
        exit=exit_seam,
        stdout=stdout,
    ):
        raise AttachError("window not found", reason="window_not_found")

    # Assert
    assert stdout.getvalue().splitlines() == [
        "RUN_ID=none",
        "RUN_PACKAGE=none",
        "RUN_STATUS=failed",
    ]
    assert exit_seam.codes == [2]
    records_dir = tmp_path / "harness-records"
    assert not records_dir.exists() or list(records_dir.iterdir()) == []


def test_harness_error_after_run_id_exits_1(tmp_path: Path) -> None:
    # Arrange
    config = make_config(tmp_path)
    turn_factory = FakeTurnFactory(FakeTurn(storage_root=tmp_path))
    exit_seam = FakeExit()
    stdout = io.StringIO()
    run_id = "run_00000000000000c1"

    # Act
    with run_script(
        "clip_03_ttic_play",
        "03",
        config,
        turn_factory=turn_factory,
        exit=exit_seam,
        stdout=stdout,
    ) as ctx:
        ctx.set_run(FakeResult(run_id=run_id, frames_captured=1, video=FakeVideo("recorded")))
        raise InstrumentError("bind failed", reason="bind_failed")

    # Assert
    expected_pkg = str(tmp_path / "runs" / run_id)
    assert stdout.getvalue().splitlines()[-3:] == [
        f"RUN_ID={run_id}",
        f"RUN_PACKAGE={expected_pkg}",
        "RUN_STATUS=failed",
    ]
    assert exit_seam.codes == [1]
    record = _read_record(tmp_path, run_id)
    assert record["status"] == "failed"
    assert record["exit_code"] == 1
    assert record["failure"]["error_type"] == "InstrumentError"


# --- Unhandled exceptions and redaction ---


def test_unhandled_exception_yields_one_redacted_stderr_line_without_debug(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Arrange
    config = make_config(tmp_path)
    turn_factory = FakeTurnFactory(FakeTurn(storage_root=tmp_path))
    exit_seam = FakeExit()
    stdout = io.StringIO()
    run_id = "run_00000000000000d1"

    def redact(text: str) -> str:
        return text.replace("SECRET", "***")

    # Act
    with run_script(
        "clip_01_black_box_play",
        "01",
        config,
        turn_factory=turn_factory,
        exit=exit_seam,
        stdout=stdout,
        redact=redact,
    ) as ctx:
        ctx.set_run(FakeResult(run_id=run_id, frames_captured=1, video=FakeVideo("recorded")))
        raise RuntimeError("boom SECRET")

    # Assert
    err = capsys.readouterr().err
    err_lines = err.splitlines()
    assert len(err_lines) == 1
    assert err_lines[0].startswith("harness: RuntimeError:")
    assert "boom ***" in err_lines[0]
    assert "Traceback" not in err
    assert "SECRET" not in err
    record = _read_record(tmp_path, run_id)
    assert record["failure"]["message"] == "boom ***"
    assert exit_seam.codes == [1]


def test_unhandled_exception_with_debug_includes_traceback(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Arrange
    config = make_config(tmp_path)
    turn_factory = FakeTurnFactory(FakeTurn(storage_root=tmp_path))
    exit_seam = FakeExit()
    stdout = io.StringIO()
    run_id = "run_00000000000000d2"

    # Act
    with run_script(
        "clip_01_black_box_play",
        "01",
        config,
        turn_factory=turn_factory,
        exit=exit_seam,
        stdout=stdout,
        debug=True,
    ) as ctx:
        ctx.set_run(FakeResult(run_id=run_id, frames_captured=1, video=FakeVideo("recorded")))
        raise RuntimeError("debug boom")

    # Assert
    err = capsys.readouterr().err
    assert "Traceback (most recent call last)" in err
    assert "harness: RuntimeError" in err
    assert exit_seam.codes == [1]


def test_unhandled_exception_before_run_id_exits_2(tmp_path: Path) -> None:
    # Arrange
    config = make_config(tmp_path)
    turn_factory = FakeTurnFactory(FakeTurn(storage_root=tmp_path))
    exit_seam = FakeExit()
    stdout = io.StringIO()

    # Act
    with run_script(
        "clip_01_black_box_play",
        "01",
        config,
        turn_factory=turn_factory,
        exit=exit_seam,
        stdout=stdout,
    ):
        raise RuntimeError("boom")

    # Assert
    assert stdout.getvalue().splitlines() == [
        "RUN_ID=none",
        "RUN_PACKAGE=none",
        "RUN_STATUS=failed",
    ]
    assert exit_seam.codes == [2]
    records_dir = tmp_path / "harness-records"
    assert not records_dir.exists() or list(records_dir.iterdir()) == []


# --- Never relabel (AC-3) ---


def test_later_attempt_to_mark_failed_run_passed_leaves_status_failed(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Arrange
    config = make_config(tmp_path)
    run_id = "run_00000000000000cc"
    exit_first = FakeExit()
    exit_second = FakeExit()

    # Act
    with run_script(
        "clip_01_black_box_play",
        "01",
        config,
        force_failure=True,
        turn_factory=FakeTurnFactory(FakeTurn(storage_root=tmp_path)),
        exit=exit_first,
        stdout=io.StringIO(),
    ) as ctx:
        ctx.set_run(FakeResult(run_id=run_id, frames_captured=1, video=FakeVideo("recorded")))

    capsys.readouterr()  # clear first run stderr

    with run_script(
        "clip_01_black_box_play",
        "01",
        config,
        turn_factory=FakeTurnFactory(FakeTurn(storage_root=tmp_path)),
        exit=exit_second,
        stdout=io.StringIO(),
    ) as ctx:
        ctx.set_run(FakeResult(run_id=run_id, frames_captured=1, video=FakeVideo("recorded")))

    # Assert
    record = _read_record(tmp_path, run_id)
    assert record["status"] == "failed"
    assert exit_first.codes == [1]
    assert exit_second.codes == [1]
    err = capsys.readouterr().err
    assert "harness: HarnessError(status_immutable)" in err


def test_set_run_after_fail_does_not_clear_failure(tmp_path: Path) -> None:
    # Arrange
    config = make_config(tmp_path)
    exit_seam = FakeExit()
    run_id = "run_00000000000000c2"

    # Act
    with run_script(
        "clip_01_black_box_play",
        "01",
        config,
        turn_factory=FakeTurnFactory(FakeTurn(storage_root=tmp_path)),
        exit=exit_seam,
        stdout=io.StringIO(),
    ) as ctx:
        ctx.fail("x")
        ctx.set_run(FakeResult(run_id=run_id, frames_captured=1, video=FakeVideo("recorded")))
        failure_after_set_run = ctx.failure

    # Assert
    assert failure_after_set_run is not None
    record = _read_record(tmp_path, run_id)
    assert record["status"] == "failed"
    assert exit_seam.codes == [1]


def test_fail_called_twice_keeps_first_message(tmp_path: Path) -> None:
    # Arrange
    config = make_config(tmp_path)
    exit_seam = FakeExit()
    run_id = "run_00000000000000c3"

    # Act
    with run_script(
        "clip_01_black_box_play",
        "01",
        config,
        turn_factory=FakeTurnFactory(FakeTurn(storage_root=tmp_path)),
        exit=exit_seam,
        stdout=io.StringIO(),
    ) as ctx:
        ctx.set_run(FakeResult(run_id=run_id, frames_captured=1, video=FakeVideo("recorded")))
        ctx.fail("first")
        ctx.fail("second")

    # Assert
    record = _read_record(tmp_path, run_id)
    assert record["failure"]["message"] == "first"
    assert exit_seam.codes == [1]


# --- Parser, labels, exports, import hygiene ---


def test_parse_args_accepts_all_flags_and_defaults() -> None:
    # Arrange
    full_argv = ["--platform", "linux", "--seed", "7", "--force-failure", "--debug"]

    # Act
    full = parse_args(full_argv)
    defaults = parse_args([])
    zero_seed = parse_args(["--seed", "0"])

    # Assert
    assert full.platform == "linux"
    assert full.seed == 7
    assert full.force_failure is True
    assert full.debug is True
    assert defaults.platform is None
    assert defaults.seed is None
    assert defaults.force_failure is False
    assert defaults.debug is False
    assert zero_seed.seed == 0


def test_parse_args_rejects_unknown_platform() -> None:
    # Arrange
    argv = ["--platform", "macos"]

    # Act / Assert
    with pytest.raises(SystemExit) as exc_info:
        parse_args(argv)
    assert exc_info.value.code == 2


def test_label_helpers_produce_frozen_vocabulary() -> None:
    # Arrange / Act / Assert
    assert LABEL_START == "start"
    assert LABEL_SETUP == "setup"
    assert LABEL_ACHIEVEMENT == "achievement"
    assert LABEL_GAME_OVER == "game-over"
    assert LABEL_FINAL == "final"
    assert label_move(1) == "move-00001"
    assert label_move(12) == "move-00012"
    assert label_undo(3) == "undo-00003"
    with pytest.raises(HarnessError) as exc_info:
        label_move(0)
    assert exc_info.value.reason == "invalid_label"


def test_harness_package_exports_scaffold_names_and_no_static_taketurn_import() -> None:
    # Arrange
    expected = {
        "run_script",
        "ScriptContext",
        "AssertionFailure",
        "build_parser",
        "parse_args",
        "label_move",
        "label_undo",
        "LABEL_START",
        "LABEL_SETUP",
        "LABEL_ACHIEVEMENT",
        "LABEL_GAME_OVER",
        "LABEL_FINAL",
    }
    script_path = Path(harness.__file__).resolve().parent / "script.py"

    # Act
    exported = set(harness.__all__)
    tree = ast.parse(script_path.read_text(encoding="utf-8"))
    taketurn_imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "taketurn" or alias.name.startswith("taketurn."):
                    taketurn_imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod == "taketurn" or mod.startswith("taketurn."):
                taketurn_imports.append(mod)

    # Assert
    assert expected.issubset(exported)
    for name in expected:
        assert hasattr(harness, name), f"harness missing attribute {name}"
    assert taketurn_imports == []
    assert isinstance(build_parser(), object)
    assert issubclass(AssertionFailure, HarnessError)
    assert ScriptContext is harness.ScriptContext

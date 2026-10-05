"""Unit suite for the Phase 9 lifecycle engine (UT-9.1.1..UT-9.1.9).

Green suite covering model invariants, serializer round-trips, and engine
verdict semantics (PASS, ENVIRONMENT_LIMITED, FAIL paths) with headless
 injected fakes (FakeLauncher, FakeClient, ManualClock); no real subprocesses.
"""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 2: Created lifecycle engine unit suite.
from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, cast

from taketurn.regression.lifecycle_engine import FixtureError, run_lifecycle
from taketurn.regression.lifecycle_models import (
    STATUS_ENVIRONMENT_LIMITED,
    STATUS_FAIL,
    STATUS_PASS,
    STEP_NAMES,
    LifecycleOutcome,
    LifecycleRow,
    StepVerdict,
)
from taketurn.regression.lifecycle_spec import LIFECYCLE_ROWS


class ManualClock:
    """Deterministic clock double exposing now() seconds."""

    def __init__(self) -> None:
        self._now = 0.0

    def now(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


class FakeLaunchedProcess:
    """In-memory launched fixture process double."""

    def __init__(self, pid: int = 1, poll_value: int | None = 0) -> None:
        self.pid = pid
        self.returncode: int | None = poll_value
        self._poll_value = poll_value
        self.terminate_calls = 0
        self.kill_calls = 0
        self.wait_calls = 0

    def poll(self) -> int | None:
        return self._poll_value

    def terminate(self) -> None:
        self.terminate_calls += 1

    def kill(self) -> None:
        self.kill_calls += 1

    def wait(self, timeout: float | None = None) -> int:
        self.wait_calls += 1
        return 0


class FakeClient:
    """Protocol-based client double; failure injection lives here, not in the engine."""

    def __init__(
        self,
        tools: list[str] | None = None,
        result: Any = 5,
        error_code: int | None = -32602,
        fail_list_timeout: bool = False,
        fail_call_timeout: bool = False,
        alive: bool = True,
    ) -> None:
        self._tools = tools if tools is not None else ["echo", "add"]
        self._result = result
        self._error_code = error_code
        self._fail_list_timeout = fail_list_timeout
        self._fail_call_timeout = fail_call_timeout
        self._alive = alive
        self.close_calls = 0

    def list_tools(self) -> list[str]:
        if self._fail_list_timeout:
            raise TimeoutError("list timeout")
        return list(self._tools)

    def call_tool(self, tool: str, args: Mapping[str, Any], timeout_s: float) -> Any:
        if self._fail_call_timeout:
            raise TimeoutError(f"timeout after {timeout_s}s")
        if args == {"a": "x"} or (
            self._error_code is not None and tool == "add" and args.get("a") == "x"
        ):
            raise FixtureError(
                self._error_code if self._error_code is not None else -32602, "invalid params"
            )
        return self._result

    def close(self) -> None:
        self.close_calls += 1

    def is_alive(self) -> bool:
        return self._alive


class FakeSession:
    """Session double pairing a FakeClient with a FakeLaunchedProcess."""

    def __init__(self, client: FakeClient, process: FakeLaunchedProcess) -> None:
        self._client = client
        self._process = process

    @property
    def client(self) -> FakeClient:
        return self._client

    @property
    def process(self) -> FakeLaunchedProcess:
        return self._process


class FakeLauncher:
    """In-memory launcher returning protocol sessions; injects failures via client/process doubles."""

    def __init__(
        self,
        process: FakeLaunchedProcess | None = None,
        client: FakeClient | None = None,
        auth_process: FakeLaunchedProcess | None = None,
    ) -> None:
        self.process = process or FakeLaunchedProcess()
        self.client = client or FakeClient()
        self.auth_process = auth_process or FakeLaunchedProcess(poll_value=0)
        self.launch_calls: list[dict[str, Any]] = []
        self.reap_calls = 0
        self.fail_with: BaseException | None = None
        self.reap_error: Exception | None = None

    def launch(
        self, cmd: tuple[str, ...], cwd: Path | None = None, *, bad_token: bool = False
    ) -> FakeSession:
        self.launch_calls.append({"cmd": cmd, "cwd": cwd, "bad_token": bad_token})
        if self.fail_with is not None and (bad_token or len(self.launch_calls) > 1):
            raise self.fail_with
        if bad_token:
            return FakeSession(FakeClient(), self.auth_process)
        return FakeSession(self.client, self.process)

    def reap(self, proc: FakeLaunchedProcess, timeout: float = 5.0) -> None:
        self.reap_calls += 1
        if self.reap_error is not None:
            raise self.reap_error


class FakeProbe:
    """Callable probe double recording toolchain queries."""

    def __init__(self, available: bool = True) -> None:
        self.available = available
        self.queries: list[str] = []

    def __call__(self, toolchain: str) -> bool:
        self.queries.append(toolchain)
        return self.available


def _row_kwargs_for_dict(row: dict[str, object]) -> dict[str, Any]:
    assert isinstance(row, dict)
    launch = tuple(str(c) for c in cast(tuple[object, ...], row["launch"]))
    return {
        "language": str(row["language"]),
        "fixture_dir": Path(str(row["fixture_dir"])),
        "launch": launch,
        "toolchain": str(row["toolchain"]),
        "tools_expected": frozenset({"echo", "add"}),
        "valid_call": (str(row["valid_tool"]), dict(cast(dict[str, Any], row["valid_args"])), 5),
        "invalid_call": (str(row["invalid_tool"]), dict(cast(dict[str, Any], row["invalid_args"]))),
        "expected_error_code": int(cast(int, row["expected_error_code"])),
    }


def _row_kwargs(language: str = "python") -> dict[str, Any]:
    for row in LIFECYCLE_ROWS:
        assert isinstance(row, dict)
        if row.get("language") == language:
            return _row_kwargs_for_dict(row)
    raise AssertionError(f"no row for {language}")


def _ok_steps() -> tuple[StepVerdict, ...]:
    return tuple(StepVerdict(name=n, ok=True, detail="ok", elapsed_s=0.01) for n in STEP_NAMES)


def _probe_true(toolchain: str) -> bool:
    return True


def _probe_false(toolchain: str) -> bool:
    return False


_FALSE_PROBE: Callable[[str], bool] = _probe_false


# Arrange-Act-Assert tests below.


def test_lifecycle_row_empty_launch_rejected() -> None:
    # Arrange
    kwargs = _row_kwargs()
    kwargs["launch"] = ()
    # Act / Assert
    try:
        LifecycleRow(**kwargs)
    except ValueError as exc:
        assert "launch" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_lifecycle_row_insufficient_tools_rejected() -> None:
    # Arrange
    kwargs = _row_kwargs()
    kwargs["tools_expected"] = frozenset({"echo"})
    # Act / Assert
    try:
        LifecycleRow(**kwargs)
    except ValueError as exc:
        assert "tools_expected" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_lifecycle_outcome_pass_invariant() -> None:
    # Arrange case C valid
    valid = LifecycleOutcome(
        language="python", status=STATUS_PASS, steps=_ok_steps(), reason="all 7 steps passed"
    )
    # Act / Assert
    assert valid.status == STATUS_PASS
    for steps in (
        _ok_steps()[:6],
        tuple(StepVerdict(name=n, ok=(n != "list"), detail="x", elapsed_s=0.0) for n in STEP_NAMES),
    ):
        try:
            LifecycleOutcome(language="python", status=STATUS_PASS, steps=steps, reason="x")
        except ValueError:
            pass
        else:
            raise AssertionError("expected ValueError for bad PASS")


def test_step_verdict_roundtrip_serialization() -> None:
    # Arrange
    verdict = StepVerdict(name="call_ok", ok=True, detail="success", elapsed_s=0.125)
    # Act
    restored = StepVerdict.from_dict(verdict.to_dict())
    # Assert
    assert restored == verdict


def test_lifecycle_outcome_roundtrip_serialization() -> None:
    # Arrange
    outcome = LifecycleOutcome(
        language="python", status=STATUS_PASS, steps=_ok_steps(), reason="all 7 steps passed"
    )
    # Act
    restored = LifecycleOutcome.from_dict(outcome.to_dict())
    # Assert
    assert restored == outcome
    assert len(restored.steps) == 7


def test_all_lifecycle_rows_constructible() -> None:
    # Arrange: all 7 table rows
    # Act
    rows = [LifecycleRow(**_row_kwargs_for_dict(r)) for r in LIFECYCLE_ROWS]
    # Assert
    assert len(rows) == 7


def test_run_lifecycle_environment_limited_when_toolchain_absent() -> None:
    # Arrange
    row = LifecycleRow(**_row_kwargs())
    launcher = FakeLauncher()
    # Act
    outcome = run_lifecycle(row, launcher=launcher, probe=_FALSE_PROBE, clock=ManualClock())
    # Assert
    assert outcome.status == STATUS_ENVIRONMENT_LIMITED
    assert outcome.reason == "toolchain 'python' not found"
    assert len(outcome.steps) == 0
    assert len(launcher.launch_calls) == 0


def test_run_lifecycle_python_row_success() -> None:
    # Arrange
    row = LifecycleRow(**_row_kwargs())
    launcher = FakeLauncher()
    # Act
    outcome = run_lifecycle(row, launcher=launcher, probe=_probe_true, clock=ManualClock())
    # Assert
    assert outcome.status == STATUS_PASS
    assert len(outcome.steps) == 7
    assert all(s.ok for s in outcome.steps)
    assert [s.name for s in outcome.steps] == list(STEP_NAMES)


def test_run_lifecycle_timeout_on_call_ok() -> None:
    # Arrange
    row = LifecycleRow(**_row_kwargs())
    launcher = FakeLauncher(client=FakeClient(fail_call_timeout=True))
    # Act
    outcome = run_lifecycle(row, launcher=launcher, probe=_probe_true, clock=ManualClock())
    # Assert
    assert outcome.status == STATUS_FAIL
    by_name = {s.name: s for s in outcome.steps}
    assert by_name["call_ok"].ok is False
    assert "timeout after 5.0s" in by_name["call_ok"].detail
    for name in ("call_error", "disconnect", "reap"):
        assert by_name[name].detail == "not reached"
    assert launcher.reap_calls >= 1


def test_run_lifecycle_auth_reject_failure_when_process_survives() -> None:
    # Arrange
    row = LifecycleRow(**_row_kwargs())
    launcher = FakeLauncher(auth_process=FakeLaunchedProcess(poll_value=None))
    # Act
    outcome = run_lifecycle(row, launcher=launcher, probe=_probe_true, clock=ManualClock())
    # Assert
    assert outcome.status == STATUS_FAIL
    by_name = {s.name: s for s in outcome.steps}
    assert by_name["auth_reject"].ok is False
    assert launcher.reap_calls >= 1


def test_run_lifecycle_wrong_error_code_on_call_error() -> None:
    # Arrange
    row = LifecycleRow(**_row_kwargs())
    launcher = FakeLauncher(client=FakeClient(error_code=-32603))
    # Act
    outcome = run_lifecycle(row, launcher=launcher, probe=_probe_true, clock=ManualClock())
    # Assert
    by_name = {s.name: s for s in outcome.steps}
    assert by_name["call_error"].ok is False
    assert "-32602" in by_name["call_error"].detail
    assert "-32603" in by_name["call_error"].detail
    assert outcome.status == STATUS_FAIL


def test_run_lifecycle_reap_failure_detected() -> None:
    # Arrange
    row = LifecycleRow(**_row_kwargs())
    launcher = FakeLauncher(process=FakeLaunchedProcess(poll_value=None))
    # Act
    outcome = run_lifecycle(row, launcher=launcher, probe=_probe_true, clock=ManualClock())
    # Assert
    by_name = {s.name: s for s in outcome.steps}
    assert by_name["reap"].ok is False
    assert outcome.status == STATUS_FAIL


def test_run_lifecycle_internal_exception_propagates_and_reaps() -> None:
    # Arrange
    row = LifecycleRow(**_row_kwargs())
    launcher = FakeLauncher()
    launcher.fail_with = RuntimeError("simulated internal bug")
    # Act / Assert
    try:
        run_lifecycle(row, launcher=launcher, probe=_probe_true, clock=ManualClock())
    except RuntimeError:
        pass
    else:
        raise AssertionError("expected RuntimeError")
    assert launcher.reap_calls >= 1

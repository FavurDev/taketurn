"""Window dispatch allowlist/schema tests (Gauntlet d21023f6 AC-2, red phase).

Exercises the real OperationDispatcher.dispatch seam with a recording
execute_async double. Valid builder verbs/args (surface derived from
src/taketurn/sequence/builder.py WindowRecorder: key, key_down, key_up,
type_text, hotkey, click, double_click, move, pointer_down, pointer_up,
drag, scroll) must reach execute_async; unmapped verbs, extra arg keys,
and wrong arg types must raise InvalidOperationError (TT-124) before
execute_async is invoked. AAA-structured, headless, deterministic.
"""

from __future__ import annotations

import pytest

from taketurn.errors import InvalidOperationError
from taketurn.sequence.dispatch import OperationDispatcher, RunContext
from taketurn.sequence.model import Operation
from taketurn.timing import OperationTiming


class _RecordingSessions:
    """Test double recording execute_async invocations without side effects."""

    def __init__(self) -> None:
        self.calls: list[tuple[object, str, dict]] = []

    async def execute_async(
        self, session_id: object, target_op: str, payload: dict, timeout: object
    ) -> dict:
        self.calls.append((session_id, target_op, dict(payload)))
        return {"status": "ok"}


def _make_op(
    verb: str,
    args: dict | None = None,
    operation_id: str = "op_0001",
    family: str = "window",
) -> Operation:
    # Arrange helper: build a real Operation through the public constructor.
    return Operation(
        operation_id=operation_id,
        position=1,
        family=family,  # type: ignore[arg-type]
        verb=verb,  # type: ignore[arg-type]
        args=args or {},
    )


def _make_raw_op(verb: str, args: dict) -> Operation:
    # Arrange helper: build an Operation bypassing __post_init__ closure so the
    # unmapped verb reaches OperationDispatcher._dispatch_window (the model
    # itself rejects unknown verbs with ValueError at construction).
    # IMPLEMENTATION DECISION: object.__new__ + object.__setattr__ bypass.
    # Rationale: exercises the real dispatch seam for verbs the model closes.
    # Alternatives: mock op (loses realism), construct invalid Operation (impossible).
    op = object.__new__(Operation)
    object.__setattr__(op, "operation_id", "op_0001")
    object.__setattr__(op, "position", 1)
    object.__setattr__(op, "family", "window")
    object.__setattr__(op, "verb", verb)
    object.__setattr__(op, "args", dict(args))
    object.__setattr__(op, "timing", OperationTiming())
    object.__setattr__(op, "label", None)
    object.__setattr__(op, "origin", "direct")
    return op


def _make_ctx(session_id: object = "sess-test") -> RunContext:
    # Arrange helper: build a minimal run context for dispatch tests.
    return RunContext(session_id=session_id, run_id="run-test", results={})  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_window_dispatch_valid_click_reaches_execute_async() -> None:
    # Arrange
    sessions = _RecordingSessions()
    dispatcher = OperationDispatcher(sessions)  # type: ignore[arg-type]
    op = _make_op("click", {"x": 10, "y": 20, "button": "left"})
    # Act
    outcome = await dispatcher.dispatch(op, _make_ctx())
    # Assert
    assert outcome.value == {"status": "ok"}
    assert len(sessions.calls) == 1


@pytest.mark.asyncio
async def test_window_dispatch_valid_type_text_reaches_execute_async() -> None:
    # Arrange
    sessions = _RecordingSessions()
    dispatcher = OperationDispatcher(sessions)  # type: ignore[arg-type]
    op = _make_op("type_text", {"text": "hello"})
    # Act
    outcome = await dispatcher.dispatch(op, _make_ctx())
    # Assert
    assert outcome.value == {"status": "ok"}
    assert len(sessions.calls) == 1


@pytest.mark.asyncio
async def test_window_dispatch_valid_key_reaches_execute_async() -> None:
    # Arrange
    sessions = _RecordingSessions()
    dispatcher = OperationDispatcher(sessions)  # type: ignore[arg-type]
    op = _make_op("key", {"key": "Enter"})
    # Act
    outcome = await dispatcher.dispatch(op, _make_ctx())
    # Assert
    assert outcome.value == {"status": "ok"}
    assert len(sessions.calls) == 1


@pytest.mark.asyncio
async def test_window_dispatch_rejects_unmapped_verb() -> None:
    # Arrange
    sessions = _RecordingSessions()
    dispatcher = OperationDispatcher(sessions)  # type: ignore[arg-type]
    op = _make_raw_op("raw_shell_exec", {"cmd": "whoami"})
    # Act / Assert
    with pytest.raises(InvalidOperationError) as exc_info:
        await dispatcher.dispatch(op, _make_ctx())
    # Assert
    assert exc_info.value.code == "TT-124"
    assert sessions.calls == []


@pytest.mark.asyncio
async def test_window_dispatch_rejects_extra_args() -> None:
    # Arrange
    sessions = _RecordingSessions()
    dispatcher = OperationDispatcher(sessions)  # type: ignore[arg-type]
    op = _make_op("click", {"x": 1, "y": 2, "button": "left", "cmd": "whoami"})
    # Act / Assert
    with pytest.raises(InvalidOperationError) as exc_info:
        await dispatcher.dispatch(op, _make_ctx())
    # Assert
    assert exc_info.value.code == "TT-124"
    assert sessions.calls == []


@pytest.mark.asyncio
async def test_window_dispatch_rejects_extra_args_on_type_text() -> None:
    # Arrange
    sessions = _RecordingSessions()
    dispatcher = OperationDispatcher(sessions)  # type: ignore[arg-type]
    op = _make_op("type_text", {"text": "hello", "cmd": "whoami"})
    # Act / Assert
    with pytest.raises(InvalidOperationError) as exc_info:
        await dispatcher.dispatch(op, _make_ctx())
    # Assert
    assert exc_info.value.code == "TT-124"
    assert sessions.calls == []


@pytest.mark.asyncio
async def test_window_dispatch_rejects_invalid_arg_types() -> None:
    # Arrange
    sessions = _RecordingSessions()
    dispatcher = OperationDispatcher(sessions)  # type: ignore[arg-type]
    op = _make_op("click", {"x": "not-an-int", "y": 2, "button": "left"})
    # Act / Assert
    with pytest.raises(InvalidOperationError) as exc_info:
        await dispatcher.dispatch(op, _make_ctx())
    # Assert
    assert exc_info.value.code == "TT-124"
    assert sessions.calls == []

"""Tests of what sessions and sequences do on a desktop with one keyboard for all windows."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import taketurn
from taketurn.errors import (
    CapabilityUnavailableError,
    InputDeliveryUncertainError,
    QueueWaitTimeoutError,
    SequenceStepError,
    WindowOwnershipError,
)
from taketurn.window.adapters.base import WindowPlatformAdapter
from tests.helpers.selkies_model import ModelDesktop

MINE, OTHER = 100, 200


@pytest.fixture
def desktop() -> ModelDesktop:
    model = ModelDesktop()
    model.add(MINE, "mine")
    model.add(OTHER, "other")
    return model


@pytest.fixture
def turns(tmp_path: Path) -> Iterator[Any]:
    """Give out TakeTurn instances with a storage folder of their own each."""
    made: list[taketurn.TakeTurn] = []

    def make(**options: Any) -> taketurn.TakeTurn:
        made.append(taketurn.TakeTurn(tmp_path / f"storage-{len(made)}", **options))
        return made[-1]

    yield make
    for one in made:
        one.shutdown()


def attach(turn: taketurn.TakeTurn, adapter: Any, pid: int) -> taketurn.SessionId:
    handle = next(w.handle for w in adapter.enumerate_windows() if w.process_id == pid)
    return turn.window.attach(
        platform="linux", pid=pid, handle=handle, adapter=adapter, required_caps=frozenset()
    )


def test_a_session_gets_a_window_only_together_with_its_process(
    desktop: ModelDesktop, turns: Any, tmp_path: Path
) -> None:
    adapter = desktop.adapter(tmp_path / "seat")
    theirs = next(w.handle for w in adapter.enumerate_windows() if w.process_id == OTHER)
    with pytest.raises(WindowOwnershipError):
        turns().window.attach(
            platform="linux", pid=MINE, handle=theirs, adapter=adapter, required_caps=frozenset()
        )


def test_every_input_result_says_who_received_it(
    desktop: ModelDesktop, turns: Any, tmp_path: Path
) -> None:
    turn = turns()
    session = attach(turn, desktop.adapter(tmp_path / "seat"), MINE)
    for op, payload in (
        ("type_text", {"text": "Ab1!"}),
        ("hotkey", {"keys": ["ctrl", "c"]}),
        ("click", {"x": 5, "y": 5}),
        ("drag", {"start_x": 1, "start_y": 1, "end_x": 9, "end_y": 9}),
    ):
        delivery = turn._sessions.execute(session, op, payload)["delivery"]
        assert isinstance(delivery, dict)
        assert (delivery["status"], delivery["recipient_pid"]) == ("delivered", MINE), op
    assert "delivery" not in turn._sessions.execute(session, "get_bounds", {})
    assert desktop.keys_of(MINE).startswith("Ab1!")
    assert desktop.down == set() and desktop.buttons == 0


def test_closing_a_session_lets_go_of_what_it_holds(
    desktop: ModelDesktop, turns: Any, tmp_path: Path
) -> None:
    turn = turns()
    session = attach(turn, desktop.adapter(tmp_path / "seat"), MINE)
    turn._sessions.execute(session, "key_down", {"key": "shift"})
    assert desktop.down
    turn.sessions.close(session)
    assert desktop.down == set()
    second = turns()
    other = attach(second, desktop.adapter(tmp_path / "seat", seat_timeout_s=1.0), OTHER)
    second._sessions.execute(other, "key_press", {"key": "a"})
    assert desktop.keys_of(OTHER) == "a"


def test_whole_sequences_of_two_sessions_never_mix(
    desktop: ModelDesktop, turns: Any, tmp_path: Path
) -> None:
    problems: list[BaseException] = []

    def work(turn: taketurn.TakeTurn, session: taketurn.SessionId, text: str) -> None:
        try:
            for _ in range(5):
                builder = turn.interact(session)
                builder.window.type_text(text)
                builder.wait(5)
                builder.window.type_text(text.upper())
                assert turn.execute(builder.run()).status == "completed"
        except BaseException as exc:
            problems.append(exc)

    threads = []
    for pid, text in ((MINE, "ab"), (OTHER, "xy")):
        turn = turns()
        session = attach(turn, desktop.adapter(tmp_path / "seat"), pid)
        threads.append(threading.Thread(target=work, args=(turn, session, text)))
    for one in threads:
        one.start()
    for one in threads:
        one.join(60)
    assert problems == []
    assert desktop.keys_of(MINE) == "abAB" * 5
    assert desktop.keys_of(OTHER) == "xyXY" * 5
    both = "".join(str(what) for _pid, kind, what in desktop.received if kind == "key")
    assert {both[i : i + 4] for i in range(0, 40, 4)} == {"abAB", "xyXY"}


def test_a_sequence_that_never_gets_the_seat_did_nothing(
    desktop: ModelDesktop, turns: Any, tmp_path: Path
) -> None:
    holder, waiter = turns(), turns()
    first = attach(holder, desktop.adapter(tmp_path / "seat"), MINE)
    second = attach(waiter, desktop.adapter(tmp_path / "seat"), OTHER)
    holder._sessions.execute(first, "key_down", {"key": "shift"})
    builder = waiter.interact(second, max_runtime_ms=100)
    builder.window.type_text("late")
    with pytest.raises(QueueWaitTimeoutError) as caught:
        waiter.execute(builder.run())
    assert [step.status for step in caught.value.result.steps] == ["not_executed"]
    assert desktop.keys_of(OTHER) == ""
    holder._sessions.execute(first, "key_up", {"key": "shift"})
    again = waiter.interact(second)
    again.window.type_text("now")
    assert waiter.execute(again.run()).status == "completed"
    assert desktop.keys_of(OTHER) == "now"


def test_a_misdelivery_stops_the_sequence_and_is_named_in_it(
    desktop: ModelDesktop, turns: Any, tmp_path: Path
) -> None:
    turn = turns()
    session = attach(turn, desktop.adapter(tmp_path / "seat"), MINE)
    thief = desktop.windows[1].xid
    desktop.before = lambda what: desktop.raise_window(thief) if what == "key_down" else None
    builder = turn.interact(session)
    builder.window.type_text("a")
    builder.window.type_text("b")
    with pytest.raises(SequenceStepError) as caught:
        turn.execute(builder.run())
    steps = caught.value.result.steps
    assert [step.status for step in steps] == ["failed", "not_executed"]
    assert steps[0].error_code == "TT-017"
    cause = caught.value.__cause__
    assert isinstance(cause, InputDeliveryUncertainError) and cause.status == "misdelivered"


class Wrapper:
    """A program's own wrapper that forwards only what version 1.0.0 knew."""

    def __init__(self, adapter: Any) -> None:
        self._adapter = adapter

    def __getattr__(self, name: str) -> Any:
        if name in dir(WindowPlatformAdapter):
            return getattr(self._adapter, name)
        raise AttributeError(name)


def test_a_wrapper_that_hides_the_seat_gets_a_clear_refusal_for_several_steps(
    desktop: ModelDesktop, turns: Any, tmp_path: Path
) -> None:
    turn = turns()
    session = attach(turn, Wrapper(desktop.adapter(tmp_path / "seat")), MINE)
    turn._sessions.execute(session, "key_press", {"key": "a"})  # one step is still checked whole
    with pytest.raises(CapabilityUnavailableError) as caught:
        turn._sessions.execute(session, "type_text", {"text": "bc"})
    assert "Forward seat_sequence" in caught.value.recovery_hint
    builder = turn.interact(session)
    builder.window.key("b")
    with pytest.raises(CapabilityUnavailableError):
        turn.execute(builder.run())
    assert desktop.keys_of(MINE) == "a"


def test_the_contract_can_be_read_through_the_facade(
    desktop: ModelDesktop, turns: Any, tmp_path: Path
) -> None:
    contract = turns().window.capability_contract(desktop.adapter(tmp_path / "seat"))
    assert contract is not None and contract["backend"] == "selkies-wayland"


@pytest.mark.skipif(
    sys.platform == "win32", reason="ENVIRONMENT_LIMITED:platform - Windows has no fork"
)
def test_a_forked_copy_of_the_process_does_not_keep_the_seat(tmp_path: Path) -> None:
    code = (
        "import os,sys,time; from pathlib import Path; "
        "from taketurn.window.adapters.selkies_seat import Seat; "
        "make=lambda: Seat(Path(sys.argv[1]),lambda: False,lambda: None,timeout_s=0.5); "
        "first=make(); hold=first.action(); hold.__enter__(); pid=os.fork(); "
        "pid or (time.sleep(20), os._exit(0)); hold.__exit__(None,None,None); "
        "ok=True\ntry:\n  with make().action(): pass\nexcept Exception as e: ok=repr(e)\n"
        "os.kill(pid,9); os.waitpid(pid,0); print(ok)"
    )
    done = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path / "seat")],
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)},
    )
    assert done.stdout.strip() == "True", done.stdout + done.stderr

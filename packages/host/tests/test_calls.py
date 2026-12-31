"""What an agent predicts, and who says if it came true."""

import pytest

from taketurn_host.calls import Calls
from taketurn_host.project import HostError


def call(state, turn=(1, "plan"), **args):
    calls = Calls()
    return calls, calls.make({"text": "Mark my words", **args}, state, turn, 0.0)


@pytest.mark.parametrize("test, value, now, right", [
    ("above", 4, 5, True), ("above", 5, 5, False), ("below", 4, 3, True), ("is", 3, 3, True), ("is", 3, 5, False), ("not", 3, 5, True),
    ("rises", None, 4, True), ("rises", 3, 5, False), ("falls", 1, 2, True), ("falls", None, 3, False), ("is", True, 1, False)])
def test_the_host_settles_a_call_when_the_next_turn_comes(test, value, now, right):
    _, one = call({"sap": 3}, path="sap", test=test, value=value)
    assert not one.judge({"sap": now}, (1, "plan"), 9, False), "the turn is not over yet"
    assert one.judge({"sap": now}, (2, "plan"), 10, False) and (one.state == "right") is right
    assert one.how == (f"sap: 3, then {now}" if now != 3 else "sap: still 3")


def test_a_call_for_any_time_the_end_and_some_seconds():
    _, soon = call({"hp": 3}, path="hp", test="is", value=1, any_time=True, until="end")
    assert soon.judge({"hp": 1}, None, 1, False) and soon.state == "right"
    _, end = call({"hp": 3}, path="hp", test="above", value=0, until="end")
    assert not end.judge({"hp": 3}, (5, "plan"), 99, False) and end.judge({"hp": 0}, (5, "plan"), 99, True) and end.state == "wrong"
    _, timed = call({"hp": 3}, path="hp", test="is", value=3, until=5)
    assert not timed.judge({"hp": 3}, None, 4.9, False) and timed.judge({"hp": 3}, None, 5, False)
    _, without_turns = call({"hp": 3}, turn=None, path="hp", test="falls")
    assert without_turns.until == "end"


def test_a_call_without_a_check_stays_an_open_question():
    calls, one = call({"sap": 3})
    assert not one.judge({"sap": 9}, (2, "plan"), 9, False) and one.due((2, "plan"), False) and not one.due((1, "plan"), False)
    calls.settle({"how": "Fern took the corner", "right": True})
    assert one.says() == {"text": "Mark my words", "state": "right", "how": "Fern took the corner"} and calls.score() == {"right": 1, "of": 1}
    with pytest.raises(HostError, match="No call of yours"):
        calls.settle({"how": "again"})


@pytest.mark.parametrize("args, why", [
    ({"text": ""}, "one line"), ({"text": "x" * 281}, "one line"), ({"path": "sap"}, "a path and a test"), ({"path": "gone", "test": "is"}, 'no "gone"'),
    ({"path": "sap", "test": "above"}, "needs a number"), ({"path": "name", "test": "rises"}, "is no number"), ({"until": "soon"}, "until is"),
    ({"path": "sap", "test": "eval"}, "test is one of"), ({"path": "__class__", "test": "is"}, "no \"__class__\"")])
def test_a_call_that_cannot_be_checked_is_refused(args, why):
    with pytest.raises(HostError, match=why):
        call({"sap": 3, "name": "Ada"}, **args)


def test_only_a_few_calls_at_a_time():
    calls, _ = call({"sap": 3})
    for _ in range(2):
        calls.make({"text": "More"}, {}, None, 0)
    with pytest.raises(HostError, match="3 calls are open"):
        calls.make({"text": "And more"}, {}, None, 0)

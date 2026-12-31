"""What a run comparison makes of the marks that the MCP protocol puts on an answer."""

from __future__ import annotations

from taketurn.sequence.replay import _answer_of

SERVER = "io.modelcontextprotocol/serverInfo"


def test_the_stamp_of_the_protocol_is_not_part_of_the_answer() -> None:
    answer = {"structured": {"score": 3}}
    assert _answer_of({**answer, "_meta": {SERVER: {"name": "game", "version": "2"}}}) == answer
    assert _answer_of({**answer, "_meta": {SERVER: {}, "my.game/level": 4}}) == {
        **answer,
        "_meta": {"my.game/level": 4},
    }


def test_other_values_stay_as_they_are() -> None:
    for value in (None, 3, "text", [1], {"score": 3}, {"_meta": None}, {"_meta": {"level": 4}}):
        assert _answer_of(value) == value

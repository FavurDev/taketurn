"""The engine with our two games in real Chrome, in short fights. The long checks are in tools/checks.py.

    uv run pytest -q -m chrome tests/test_chrome_engine.py -s
"""

import time

import pytest

from tools.checks import WALK, down, outs, pulled
from tools.stage import Stage, until

pytestmark = pytest.mark.chrome


def test_a_fight_with_saves_a_change_of_acts_and_a_script_that_takes_over(capsys):
    """Checks D, E and G in one short fight."""
    with capsys.disabled(), Stage("colossus") as stage:
        good = stage.script.read_text(encoding="utf-8")
        stage.say("run", live=True, seed=1)
        fight = stage.engine.fight
        for i in range(6):
            stage.script.write_text(good + ("1 / 0\n" if i % 3 == 2 else f"# save {i}\n"), encoding="utf-8")
            time.sleep(0.4)
        for acts in ("keys", "driver"):
            stage.say("acts", acts=acts)
            time.sleep(0.8)
        assert not down() and stage.engine.fight is fight
        stage.script.write_text(WALK, encoding="utf-8")  # it does not dodge, so the fight ends soon
        until(lambda: not stage.engine.fight, 40)
        one = stage.engine.shelf.list()[-1]
        kinds = [line["kind"] for line in stage.log(1)]
        print(f"\n{one['result']} at {one['seconds']} s by {one['acts']}, {kinds.count('script')} saves went in, "
              f"{kinds.count('bad save')} refused")
        assert kinds.count("script") == 5 and kinds.count("bad save") == 2 and kinds.count("plugged") == 0
        assert one["acts"] == ["driver", "keys"] and stage.same_ending(1)[1]
        joined = stage.fight(**{"from": 1}, at=2, fast=True)
        print(f"joined at 2 s: {joined['result']} at {joined['seconds']} s")
        assert joined["from"] == {"attempt": 1, "at": 2} and stage.same_ending(joined["n"])[1]


def test_the_spike_rules_play(capsys):
    with capsys.disabled(), Stage("spike") as stage:
        stage.say("run", live=True, seed=1)
        read = stage.say("measure", what="reads", count=1000)
        print(f"\n1000 reads: {read['readMs']}. From tick to tick, ms: {read['tickMs']}")
        assert read["readMs"]["middle"] < 8.3 and 8 < read["tickMs"]["middle"] < 9
        stage.say("stop")
        assert stage.engine.shelf.list()[-1]["result"] == "stopped"


@pytest.mark.parametrize("check", [outs, pulled])
def test_no_key_stays_down(check, capsys):
    """Real keys go down here, in the game's window and only while it is in front."""
    with capsys.disabled():
        print()
        check()

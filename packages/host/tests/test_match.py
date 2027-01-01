"""A match that an agent plays live: the way it hears of each turn, and what a package tells it before the first."""

import json
import threading
import time

import pytest

from taketurn_host.cli import ask, main
from taketurn_host.packages import read
from tests.stub_match import FILES, KIT, Plots, zipped
from tests.test_connector import use
from tests.test_engine import WALK, play  # noqa: F401
from tools.stage import until


@pytest.fixture
def match(host):
    """The host with a match plugged in, as `open` leaves it."""
    (host.folder / "taketurn.json").write_text('{"name": "Plots", "wait": 5}')
    made = []

    def match(**options):
        page = options.pop("made", Plots)(host.host.port, **options)
        made.append(page)
        until(lambda: host.link.game and host.link.game.page.id == page.id)
        page.host, page.opened = host, host.run("open")["data"]
        return page

    yield match
    for page in made:
        page.close()


def test_a_new_agent_can_play_from_one_describe(match):
    page = match()
    assert (page.opened["mode"], page.opened["package"]["id"]) == ("live", "plots")
    ((text, failed),) = use(("describe", {}))
    told = json.loads(text)
    assert not failed and told["play"].startswith("live: ") and "wait_for_turn" in told["play"]
    its = told["fromTheGame"]
    assert "What the player asks for goes first" in its["note"] and its["package"] == "Plots 1.0"
    assert (its["start"], its["rules"]) == (FILES["guide/start.md"], FILES["guide/rules.md"])
    assert its["playbook"]["words"][0]["say"] == "sap, like map"
    assert "rules" not in told and "seeds" not in told, "words on scripts are of no use here"


def test_each_turn_is_told_once_and_then_the_end(match):
    page = match()
    first = page.host.run("wait")["data"]
    assert (first["why"], first["turn"], first["left"], first["state"]["sap"]) == ("your turn", 1, 8.0, 5)
    again = page.host.run("wait", seconds=0.3)["data"]
    assert again["why"] == "still your turn" and "took your action" in again["next"], "a refused plan must not read as nothing to decide"
    answers = []
    waiting = threading.Thread(target=lambda: answers.append(page.host.run("wait")["data"]))
    waiting.start()
    page.phase = "grow"
    time.sleep(0.3)
    assert not answers, "nothing can be decided while the gardens grow"
    page.grow(you=2)
    waiting.join(3)
    assert (answers[0]["why"], answers[0]["turn"], answers[0]["state"]["owns"]["you"]) == ("your turn", 2, 4)
    page.turn, page.phase = 4, "over"
    assert page.host.run("wait")["data"]["why"] == "the match is over"
    page.turn, page.phase = 1, "plan"
    assert page.host.run("wait")["data"]["turn"] == 1, "a new match starts afresh"


@pytest.mark.flaky(reruns=3)
@pytest.mark.exact
def test_other_commands_have_their_turn_while_an_agent_waits(match):
    page = match()
    page.host.run("wait")
    waiting = threading.Thread(target=ask, args=("wait", {"seconds": 5}))
    waiting.start()
    time.sleep(0.2)
    began = time.monotonic()
    assert ask("state", {})["ok"] and time.monotonic() - began < 3
    waiting.join(15)


def test_a_game_that_never_said_what_a_turn_is(match):
    kit = {key: one for key, one in KIT.items() if key != "turn"}
    page = match(kit=kit)
    assert page.host.run("wait", seconds=0.2)["data"]["why"] == "nothing yet"


def test_the_player_decides_how_a_game_is_played(match):
    page = match()
    (page.host.folder / "taketurn.json").write_text('{"mode": "script"}')
    assert page.host.run("open")["data"]["mode"] == "script"
    told = page.host.run("describe")["data"]
    assert told["play"].startswith("script: ") and told["rules"], "the package only suggests"
    (page.host.folder / "taketurn.json").write_text('{"mode": "alive"}')
    assert "mode is" in page.host.run("open")["error"]


def test_a_game_with_no_package_is_told_as_before(match):
    page = match(kit=None)
    assert page.opened["mode"] == "script"
    told = page.host.run("describe")["data"]
    assert not {"play", "fromTheGame"} & told.keys() and told["rules"]


def test_the_introduction_names_both_ways_and_first_the_one_this_game_wants(match):
    from taketurn_host.connector import about

    assert about().index("script: you write") < about().index("live: you stay")
    match()
    assert about().index("live: you stay") < about().index("script: you write"), "it was opened live the last time"
    assert "What the player asks for goes first" in about() and "Plots" not in about(), "no word of a game is in here"


@pytest.mark.parametrize("part, wrong, why", [
    ("mode", "alive", "mode must be one of"), ("turn", {"left": "left"}, "turn needs number"),
    ("turn", {"number": "a b"}, "must name a value"), ("turn", {"number": "turn", "decide": {"path": "x"}}, "one of: is, above, below"),
    ("guide", {"start": "nowhere.md"}, "there is no such file"), ("guide", {"begin": "guide/start.md"}, "guide has no begin"),
    ("playbook", {"voice": "x" * 700}, "600 is the most"), ("playbook", "loud", "must be an object")])
def test_a_mistake_in_one_part_leaves_out_that_part(part, wrong, why):
    made = read(zipped(KIT | {part: wrong}, FILES))
    assert part not in made.parts and len(made.parts) == 3 and why in made.notes[0]


# What the agent calls and says, and what the window shows of it

SHOW = {"look": {"accent": "#ff8fb1", "backdrop": "petals"}, "panel": {"title": "The garden", "widgets": [
    {"kind": "clock", "path": "left", "scale": 0.1, "max": 10}, {"kind": "standings", "path": "owns", "me": "me", "wide": True}]},
    "moments": [{"path": "owns.you", "rises": True, "say": "You own {owns.you} plots", "tone": "good"}]}


def window(page):
    """What a window that opens now is told, by kind."""
    kept = page.host.host.feed.kept
    return {kind: {key: one for key, one in what.items() if key != "type"} for kind, what in kept.items()}


def test_of_two_things_at_once_the_agent_hears_the_one_named_first(match):
    lead = {"path": "owns.Fern", "falls": True, "say": "Fern lost ground"}
    page = match(kit=KIT | {"moments": [lead, *SHOW["moments"]]})
    page.host.run("wait")
    page.grow(you=2, Fern=-1)
    assert page.host.run("wait")["data"]["news"]["happened"] == "Fern lost ground" == window(page)["moment"]["text"]


def test_another_commentary_is_said_where_no_agent_can_miss_it(match):
    page = match()
    assert "player wants" not in page.host.run("wait")["data"]["next"]
    page.host.run("commentary", style="streamer", language="Spanish")
    page.grow(you=1)
    assert "The player wants another commentary now: streamer, in Spanish." in page.host.run("wait")["data"]["next"]
    page.grow(you=1)
    assert "player wants" not in page.host.run("wait")["data"]["next"], "once is enough"


def test_a_call_is_pinned_settled_and_told_once(match):
    page = match(kit=KIT | SHOW)
    (first, call), = [use(("wait_for_turn", {}), ("predict", {"text": "We pass Fern", "path": "owns.you", "test": "above", "value": 3}))]
    assert json.loads(first[0])["news"]["commentary"]["style"] == "coach"
    assert json.loads(call[0]) == {"text": "We pass Fern", "state": "open", "checked": "by the host"}
    assert (window(page)["call"]["text"], window(page)["call"]["until"]) == ("We pass Fern", "until the next turn")
    page.grow(you=2)
    (turn, state, said), = [use(("wait_for_turn", {}), ("get_state", {}), ("comment", {"line": "Four plots, and Fern feels it."}))]
    news = json.loads(turn[0])["news"]
    assert news == {"happened": "You own 4 plots", "yourCall": {"text": "We pass Fern", "state": "right", "how": "you: 2, then 4", "right": 1, "of": 1}}
    assert "yourCall" not in state[0], "it was told already"
    told = window(page)
    assert (told["call"]["state"], told["call"]["of"], told["said"]["text"]) == ("right", 1, "Four plots, and Fern feels it.")
    assert (told["moment"]["text"], told["moment"]["tone"]) == ("You own 4 plots", "good")
    assert told["look"]["look"]["colors"]["accent"] == "#ff8fb1" and told["look"]["live"] and not said[1]
    page.host.run("wait", seconds=0.2)
    assert [row["name"] for row in window(page)["panel"]["widgets"][1]["rows"]] == ["you", "Fern", "Moss"]


def test_an_open_question_comes_back_until_it_is_answered(match):
    page = match(kit=KIT | SHOW)
    page.host.run("wait")
    page.host.run("predict", text="Moss will be brave")
    page.grow()
    for command in ("wait", "state"):
        answer = page.host.run(command)
        news = answer["data"]["news"] if command == "wait" else answer["news"]
        assert "Moss will be brave" in news["question"]
    assert page.host.run("resolve", how="Moss stayed home", right=False)["data"]["state"] == "wrong"
    assert "news" not in page.host.run("state")


def test_the_player_changes_the_style_and_the_language_in_the_middle(match):
    page = match(kit=KIT | SHOW)
    page.host.run("wait")
    assert "news" not in page.host.run("state")
    import urllib.request

    def press(**args):  # as the window's buttons do it, with the window's own token
        request = urllib.request.Request(f"http://127.0.0.1:{page.host.host.port}/api/commentary", json.dumps({"project": ".", "args": args}).encode(),
                                         {"Authorization": f"Bearer {page.host.host.view}", "Content-Type": "application/json"})
        return json.load(urllib.request.urlopen(request))

    assert press(style="streamer")["ok"] and press(language="Spanish")["ok"]
    news = page.host.run("state")["news"]["commentary"]
    assert (news["style"], news["language"]) == ("streamer", "Spanish") and "lively" in news["how"]
    assert window(page)["commentary"] == {"style": "streamer", "language": "Spanish"}
    assert not press(style="shouting")["ok"] and not press(language="</script>")["ok"]
    assert page.host.run("describe")["data"]["commentary"]["style"] == "streamer"


def test_a_comment_reaches_a_game_that_shows_such_lines(match):
    class Talks(Plots):
        actions = Plots.actions | {"say": {"about": "Show a line", "args": {"line": {"type": "string"}}}}

    kit = KIT | {"playbook": KIT["playbook"] | {"speak": {"action": "say", "arg": "line"}}}
    page = match(kit=kit, made=Talks)
    assert "speak" not in page.host.run("describe")["data"]["fromTheGame"]["playbook"]
    page.host.run("comment", line="Hello, gardens")
    until(lambda: "say" in page.calls)


def test_a_plain_game_has_calls_too_and_nothing_else_changes(match):
    page = match(kit=None)
    assert "news" not in page.host.run("state") and window(page)["look"] == {"look": None, "panel": False, "live": False}
    page.host.run("predict", text="We will win", until="end")
    assert page.host.run("state")["news"]["yourCall"]["state"] == "open"


def test_a_call_in_the_first_instant_of_a_run_sees_the_game(play):  # noqa: F811
    play.open(ends=40, result="won")
    play.save(WALK)
    play.say("run", live=True)
    play.engine.fight.state = {}
    assert play.say("predict", text="We win this one", path="player.x", test="above", value=0)["state"] == "open"


def test_a_script_that_plays_is_watched_too_and_a_replay_says_it_again(play):  # noqa: F811
    play.open(ends=40, result="won")
    match = play.host.host.match
    play.save(WALK)
    play.say("predict", text="We win this one", path="won", test="is", value=True, until="end")
    play.say("run", live=True)
    until(lambda: play.fight and play.fight.started)
    play.say("comment", line="Off we go")
    until(lambda: not play.fight)
    n = play.engine.shelf.numbers()[-1]
    assert [line["text"] for line in play.log("said", n)] == ["Off we go"]
    assert [line["state"] for line in play.log("call", n)][-1] == "right" and match.calls.score() == {"right": 1, "of": 1}
    told = play.say("attempts", n=n, timeline=True)["timeline"]
    assert any("Off we go" in str(one) for one in told)


def test_a_terminal_is_told_the_names_it_can_type(match, capsys):
    page = match(kit=KIT)
    page.host.run("wait")
    assert main(["predict", "Fern keeps its word"]) == 0
    page.grow()
    assert main(["wait"]) == 0
    assert main(["describe"]) == 0
    said = capsys.readouterr().out
    assert "taketurn-host resolve" in said and "taketurn-host wait" in said
    assert "resolve_call" not in said and "wait_for_turn" not in said

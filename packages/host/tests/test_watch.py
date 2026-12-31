"""`test watch` on the stub game: a round after each change, and what an agent gets.

The files are real and so is the watching. What a change does to the game is the stub's: slow_from is a changed number.
"""

import asyncio
import json
import threading
import time
from dataclasses import replace

import pytest
from mcp import Client
from watchfiles import Change

from taketurn_host import cli, system
from taketurn_host.cli import main, words
from taketurn_host.connector import connector
from taketurn_host.watch import Ours, _old
from tests.stub_game import StubGame
from tests.test_engine import WALK, play  # noqa: F401
from tools.stage import until

SETTLE = 0.3
PNG = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
def game(play):  # noqa: F811
    """A game with source files and one won run of 2.5 s, saved as the test `dodge`."""
    play.host.host.waits = replace(play.host.host.waits, settle=SETTLE)
    play.stub = play.open(ends=150)
    play.stub.result = "won"
    play.save(WALK)
    play.record = play.say("run", seed=7)
    play.say("test", words=["save", "dodge"])
    play.src = play.folder / "src"
    play.src.mkdir()
    (play.src / "rules.ts").write_text("const DASH = 5;")
    yield play
    play.host.host.watcher.off()


def change(game, text="const DASH = 4;", file="rules.ts"):
    (game.src / file).write_text(text)


def after(game, n, **more):
    return game.say("results", after=n, wait_s=10, **more)


def test_green_then_red_at_the_step_then_green(game):
    ending = game.record["hash"]
    first = game.say("watch", on=True)
    assert (first["on"], first["watching"], first["tests"]) == (True, ["game"], ["dodge"])
    assert (first["round"], first["passed"], first["failed"]) == (1, 1, 0)
    assert words("watch", {"data": first}) == f"PASSED test_dodge, {ending}"

    game.stub.slow_from = 70
    change(game)
    red = after(game, 1)
    one = red["results"][0]
    assert (red["round"], red["passed"], red["failed"]) == (2, 0, 1)
    assert (one["test"], one["step"], one["changed"], one["round"]) == ("test_dodge", 70, ["src/rules.ts"], 2)
    assert [value["path"] for value in one["state"]["differs"]] == ["player.x"]
    kept = json.loads((game.folder / ".taketurn/tests/dodge/failure.json").read_text())
    assert kept == json.loads(json.dumps(one)), "an agent and the file say the same"
    said = words("results", {"data": red}).splitlines()
    assert said[0] == "FAILED test_dodge, step 70" and said[-1] == "  Changed since the last green round: src/rules.ts"
    assert game.say("test")["tests"][0]["step"] == 70, "the step that `test` finds"

    game.stub.slow_from = None
    change(game, "const DASH = 5;")
    green = after(game, 2)
    assert words("results", {"data": green}) == f"PASSED test_dodge, {ending}"
    assert not (game.folder / ".taketurn/tests/dodge/failure.json").exists()


def test_ten_files_in_a_second_are_one_round(game):
    game.say("watch", on=True)
    for n in range(10):
        change(game, file=f"part{n}.ts")
        time.sleep(0.09)
    assert after(game, 1)["round"] == 2
    time.sleep(SETTLE * 3)
    assert game.host.host.watcher.last == 2


def test_what_is_not_the_game_starts_no_round(game):
    game.say("watch", on=True)
    for file in ("node_modules/three/a.js", "dist/index.js", ".git/HEAD", "taketurn/script2.py", ".taketurn/x.json"):
        (game.folder / file).parent.mkdir(parents=True, exist_ok=True)
        (game.folder / file).write_text("x")
    assert game.say("results", after=1, wait_s=SETTLE * 3) == {"round": None}
    # An editor writes beside the file and moves it there
    game.stub.slow_from = 70
    (game.src / "rules.ts.tmp").write_text("const DASH = 6;")
    (game.src / "rules.ts.tmp").replace(game.src / "rules.ts")
    assert after(game, 1)["results"][0]["changed"] == ["src/rules.ts"]


def test_a_save_from_before_is_no_news(tmp_path, monkeypatch):
    """macOS tells of what was saved just before somebody began to watch."""
    file = tmp_path / "rules.ts"
    file.write_text("x")
    monkeypatch.setattr(system, "MAC", True)
    saved_at = file.stat().st_ctime
    assert _old(str(file), saved_at + 1) and not _old(str(file), saved_at - 1)
    assert not _old(str(tmp_path / "gone.ts"), saved_at + 1), "a file that is gone is news"


def test_a_watched_folder_may_lie_below_a_folder_with_a_dot(tmp_path):
    src = tmp_path / ".claude" / "worktrees" / "mine" / "src"
    (src / ".cache").mkdir(parents=True)
    ours = Ours([src])
    assert ours(Change.modified, str(src / "rules.ts"))
    assert not ours(Change.modified, str(src / ".cache" / "rules.ts"))
    assert not ours(Change.modified, str(src.parent / "other.ts"))


def test_a_build_that_does_not_load_has_its_own_line_and_the_next_good_one_passes(game, monkeypatch):
    game.say("watch", on=True)
    game.stub.loads = False
    change(game, "const DASH = ;")
    red = after(game, 1)
    one = red["results"][0]
    assert (red["failed"], one["loaded"], one["test"]) == (1, False, None) and "picture" not in one
    assert words("results", {"data": red}).splitlines()[0] == "FAILED to load, after src/rules.ts changed"

    opened = []

    def open_again(folder, url, who=None):  # Chrome, in a real host
        opened.append(folder)
        game.game = StubGame(game.host.host.port, ends=150, result="won")
        until(lambda: game.host.link.game and game.host.link.game.page.id == game.game.id)

    monkeypatch.setattr(game.host.host, "open", open_again)
    change(game, "const DASH = 5;")
    assert after(game, 2)["passed"] == 1 and opened == [game.folder]


def test_what_the_dev_server_says_is_the_reason(game):
    game.say("watch", on=True)
    game.stub.loads = False
    with (game.host.link.project.data / "start.log").open("a") as log:
        log.write("10:00 [vite] \x1b[31mInternal server error: Unexpected token\x1b[39m\n  Plugin: vite:esbuild\n  File: src/rules.ts:1:14\n")
    change(game, "const DASH = ;")
    why = after(game, 1)["results"][0]["failures"]
    assert why == ["[vite] Internal server error: Unexpected token File: src/rules.ts:1:14"]


def test_results_wait_for_the_round_of_the_last_save(game):
    game.say("watch", on=True)
    answers = []
    waiting = threading.Thread(target=lambda: answers.append(after(game, 1)))
    waiting.start()
    time.sleep(0.7)
    assert not answers, "nothing was saved yet"
    change(game)
    waiting.join(10)
    assert answers[0]["round"] == 2
    assert after(game, 99)["round"] == 2, "a number from a host that is gone"


def test_run_tests_needs_no_change_and_no_watcher(game):
    game.stub.slow_from = 70
    answer = game.say("round", name="dodge")
    assert (answer["round"], answer["failed"], answer["results"][0]["step"]) == (1, 1, 70)


def test_once_ends_with_0_or_1(game, capsys):
    assert main(["test", "watch", "--once"]) == 0
    assert capsys.readouterr().out == f"PASSED test_dodge, {game.record['hash']}\n"
    game.stub.slow_from = 70
    assert main(["test", "watch", "--once", "--name", "dodge"]) == 1
    assert capsys.readouterr().out.startswith("FAILED test_dodge, step 70\n")


def test_the_command_prints_each_round_until_ctrl_c(game, capsys, monkeypatch):
    real, asked = cli._wait, []

    def wait(command, given):
        asked.append(command)
        if asked.count("results") == 1:
            game.stub.slow_from = 70
            change(game)
        if asked.count("results") == 2:
            raise KeyboardInterrupt
        return real(command, given)

    monkeypatch.setattr(cli, "_wait", wait)
    assert main(["test", "watch"]) == 0
    said = capsys.readouterr().out.splitlines()
    assert said[:3] == ["Watching game, with 1 test. Ctrl+C stops it.", f"PASSED test_dodge, {game.record['hash']}",
                        "FAILED test_dodge, step 70"]
    assert not game.host.host.watcher.on


def test_an_agent_gets_the_failure_and_its_picture(game, monkeypatch):
    class Picture:
        image_bytes = PNG

    monkeypatch.setattr(game.host.link.tt.observe, "capture", lambda *_, **__: Picture)

    async def session():
        async with Client(connector()) as host:
            await host.call_tool("watch_tests", {})
            game.stub.slow_from = 70
            change(game)
            red = await host.call_tool("test_results", {})
            game.stub.slow_from = None
            change(game, "const DASH = 5;")
            green = await host.call_tool("test_results", {"after": json.loads(red.content[0].text)["round"]})
            return red.content, green.content, await host.call_tool("watch_tests", {"on": False})

    red, green, off = asyncio.run(session())
    found = json.loads(red[0].text)
    assert (found["round"], found["results"][0]["step"]) == (2, 70) and "failures" not in found["results"][0]
    assert [part.type for part in red] == ["text", "image"] and red[1].mime_type == "image/png"
    assert json.loads(green[0].text)["passed"] == 1 and len(green) == 1
    assert json.loads(off.content[0].text) == {"on": False}


@pytest.mark.parametrize("command, args, error", [
    ("results", {"wait_s": 0}, "Nobody watches the game's files."),
    ("watch", {"name": "jump"}, 'There is no test called "jump". There are: dodge.'),
])
def test_what_it_says_when_it_cannot(game, command, args, error):
    assert game.host.run(command, **args)["error"] == error


def test_a_folder_to_watch_that_is_not_there(game):
    file = game.folder / "taketurn.json"
    file.write_text(json.dumps(json.loads(file.read_text()) | {"watch": ["source"]}))
    assert game.host.run("watch")["error"] == "taketurn.json says to watch source, and it is not there."
    file.write_text(json.dumps(json.loads(file.read_text()) | {"watch": ["src"]}))
    assert game.say("watch")["watching"] == ["src"]


def test_watch_is_no_name_for_a_test(game):
    assert "cannot be the name" in game.host.run("test", words=["save", "watch"])["error"]


def test_a_program_started_by_hand_cannot_load_its_new_build(game):
    """It has no reload, and nothing says how to start it. Its old build must not pass for the new one."""
    game.host.host.link.game.tools.discard("reload")
    game.say("watch", on=True)
    change(game)
    red = after(game, 1)
    assert red["failed"] == 1 and 'add "url" to taketurn.json' in json.dumps(red).replace('\\"', '"')

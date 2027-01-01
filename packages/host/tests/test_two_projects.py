"""Two projects on one computer: the second one gets a host of its own while the first one's game is in use, and a script reads its own files."""

import json
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

from taketurn_host import cli, host, system
from taketurn_host.cli import main
from taketurn_host.connector import answer_of
from taketurn_host.host import LATELY, same_server
from taketurn_host.project import HostError, own_host
from tests.stub_game import StubGame
from tests.stub_match import KIT
from tests.test_commands import say, site  # noqa: F401
from tests.test_engine import FAST, IMPORT, WALK, play  # noqa: F401
from tests.test_match import match  # noqa: F401
from tests.test_soak import soaks  # noqa: F401
from tools.stage import Running, until

READS = IMPORT + "from pathlib import Path\nMINE = Path(__file__).with_name('points.py').read_text()\n"
URL = "http://localhost:5199"


@pytest.fixture
def other(tmp_path):
    """A second project, with a script and a points.py of its own."""
    made = (tmp_path / "other").resolve()
    (made / "taketurn").mkdir(parents=True)
    (made / "taketurn.json").write_text('{"name": "Other"}')
    return made


@pytest.fixture
def second(home, other, windows, monkeypatch):
    """The host that open starts for the other project, in this process and with a game in it."""
    made = []

    def start_host(own=False):
        if own:
            (place := own_host(other, home)).mkdir(parents=True)
            made.append(Running(home, other, FAST, place))
            made[0].game = None
            threading.Timer(0.3, lambda: setattr(made[0], "game", StubGame(made[0].host.port))).start()

    monkeypatch.setattr(cli, "start_host", start_host)
    monkeypatch.setattr(system, "find_chrome", lambda: sys.executable)
    yield made
    for one in made:
        if one.game:
            one.game.close()
        one.stop()


def stays(host, other, doing: str, **args) -> None:
    """`open` in the other project does not take the host, and is told to start another one."""
    answer = host.host.run("open", other, {"url": URL, **args})
    assert answer.get("beside") == str(host.folder), answer
    assert doing in answer["error"] and host.host.link.project.folder == host.folder


def switches(play, other) -> None:  # noqa: F811
    """`open` in the other project takes the host, as it does when nobody uses it."""
    play.game.close()
    play.host.host.used -= LATELY
    play.engine.played -= LATELY
    threading.Timer(0.3, lambda: setattr(play, "game", StubGame(play.host.host.port))).start()
    answer = play.host.host.run("open", other, {})
    assert answer["ok"] and answer["data"]["switchedFrom"] == str(play.folder), answer
    play.host.host._use(play.folder, switch=True)  # for the end of the test


def test_two_projects_play_at_once(play, other, second, say, site, home, monkeypatch):  # noqa: F811
    play.open()
    play.live(WALK)
    fight = play.fight
    (other / "taketurn" / "script.py").write_text(WALK)
    monkeypatch.chdir(other)
    code, words = say("open", site)
    assert code == 0 and words.startswith(f"The game of {play.folder} is open too, so this one has a host of its own.\nConnected to Stub."), words
    assert say("run", "--live")[0] == 0
    (one,) = second
    assert one.host.port != play.host.host.port and one.host.home == home, "sign-ins and settings are the same"
    until(lambda: one.host.engine.fight)
    assert play.fight is fight and fight.lost_at is None, "the first one never noticed"
    assert not say("open", site)[1].startswith("The game of"), "it has its host now"
    assert say("stop")[0] == 0 and play.fight is fight
    monkeypatch.chdir(play.folder)
    assert "Attempt 1 is playing." in say("state")[1], "each project's commands go to its own host"
    monkeypatch.chdir(other)
    assert say("shutdown")[0] == 0
    assert cli.place() == home and play.fight is fight, "and the first host goes on"


def test_an_agent_with_the_connector_gets_a_host_of_its_own_too(play, other, second, site, monkeypatch):  # noqa: F811
    play.open()
    play.live(WALK)
    monkeypatch.chdir(other)
    assert answer_of("open", url=site)["data"]["beside"] == str(play.folder)
    assert play.fight and answer_of("state")["ok"] and second[0].host.link.project.folder == other


def test_a_run_stays(play, other):  # noqa: F811
    play.open()
    play.live(WALK)
    stays(play.host, other, "attempt 1 plays")
    play.say("stop")
    switches(play, other)


def test_a_game_that_was_used_a_moment_ago_stays(play, other):  # noqa: F811
    """Its agent thinks between two runs, and comes back to it."""
    play.open()
    play.say("state")
    stays(play.host, other, "it is in use.")
    switches(play, other)


def test_a_long_run_that_just_ended_stays(play, other):  # noqa: F811
    """It began long ago, and nobody asked for anything since. Its agent is about to read how it went."""
    play.open(ends=30)
    play.live(WALK)
    play.host.host.used -= LATELY
    until(lambda: not play.fight)
    stays(play.host, other, "it is in use.")
    switches(play, other)


def test_a_computer_that_was_just_started_knows_no_game_that_was_played(play, monkeypatch):  # noqa: F811
    """The clock counts from there, so nothing may count as played at 0."""
    play.open()
    with monkeypatch.context() as early:
        early.setattr(host, "time", SimpleNamespace(monotonic=lambda: 30.0))
        play.host.host.used = 30.0 - LATELY
        assert not play.host.host._lately()


def test_a_window_to_sign_in_closes_no_other_game(play, other, monkeypatch):  # noqa: F811
    monkeypatch.setattr(system, "find_chrome", lambda: sys.executable)
    (other / "taketurn.json").write_text('{"link": "field"}')
    play.open()
    play.live(WALK)
    stays(play.host, other, "attempt 1 plays", sign_in=True)
    assert play.fight


def test_a_list_of_runs_stays_between_two_attempts(play, other):  # noqa: F811
    play.open(ends=20)
    play.engine.waits = play.engine.waits.__class__(**{**vars(play.engine.waits), "again": 30})
    play.live(WALK, keep=True, times=2)
    until(lambda: play.engine.again_at is not None)
    stays(play.host, other, "the next attempt starts in a moment")


@pytest.mark.parametrize("fast", [False, True])
def test_a_replay_stays(play, other, fast):  # noqa: F811
    play.save(WALK)
    play.open(ends=90)
    play.say("run")
    wait = play.host.host._begin("replay", play.folder, {"n": 1, "fast": fast})
    stays(play.host, other, "attempt 1 is played again")
    ended = wait()
    assert ended["hash"] == ended["was"]
    switches(play, other)


def test_a_replay_that_was_stopped_holds_nobody_up(play, other):  # noqa: F811
    play.save(WALK)
    play.open(ends=90)
    play.say("run")
    play.host.host._begin("replay", play.folder, {"n": 1})
    play.say("stop")
    switches(play, other)


def test_a_video_stays(play, other):  # noqa: F811
    play.open()
    with play.host.host.recording:
        stays(play.host, other, "a video is being made")
    switches(play, other)


def test_a_live_match_stays(match, other):  # noqa: F811
    page = match(kit=KIT)
    page.host.run("wait")
    page.host.host.used -= LATELY
    stays(page.host, other, "an agent plays a match live")
    page.close()  # nobody plays in a window that is gone
    until(lambda: not page.host.host.link.game)
    assert page.host.host._busy() is None and not page.host.host._lately()


def test_a_soak_stays(soaks, other):  # noqa: F811
    soaks.ends = 10_000
    soaks.say(seeds=2, sessions=1)
    stays(soaks.host, other, "a soak is running")
    assert "A soak is running" in soaks.host.run("open")["error"], "in its own project it says what to do there"


# When two cannot be open at once


def test_two_games_need_two_addresses(play, other):  # noqa: F811
    """Else the second project would open the game of the first one, and nobody would know."""
    play.open()
    play.host.link.url = "http://localhost:5173/?late=0"
    play.live(WALK)
    answer = play.host.host.run("open", other, {"url": "http://127.0.0.1:5173"})
    assert answer["error"] == f"http://127.0.0.1:5173 is the address of the game of {play.folder}, and that one is open."
    assert "another port" in answer["try"] and "beside" not in answer and play.fight
    play.say("stop")
    assert not play.host.host._apart(other, URL, None, [play.host.host._where()])


def test_the_same_server():
    assert same_server("http://localhost:5173/a", "http://127.0.0.1:5173") and same_server("http://localhost", "http://localhost:80")
    assert not same_server("http://localhost:5173", "http://localhost:5174")
    assert not same_server("https://a.example/one", "https://a.example/two"), "a site has many games"


def test_a_game_with_no_address_could_join_the_wrong_host(play, other):  # noqa: F811
    play.open()
    play.live(WALK)
    answer = play.host.host.run("open", other, {})
    assert "that you start by hand could join that one's host" in answer["error"] and play.fight


def test_an_endpoint_from_before_two_hosts(play, other):  # noqa: F811
    play.open()
    play.live(WALK)
    (other / "taketurn-endpoint.js").write_text("// TakeTurn endpoint")
    answer = play.host.host.run("open", other, {"url": URL})
    assert answer["try"] == f"taketurn-host add-endpoint {other}, then the same once more" and play.fight
    (other / "taketurn-endpoint.js").write_text("// TakeTurn endpoint, taketurn_port")
    stays(play.host, other, "attempt 1 plays")


def test_real_keys_are_for_one_game_at_a_time(play, other, second, say, site, monkeypatch):  # noqa: F811
    play.open()
    play.live(WALK)
    monkeypatch.chdir(other)
    assert say("open", site)[0] == 0
    (one,) = second
    (other / "taketurn.json").write_text((play.folder / "taketurn.json").read_text())
    (other / "taketurn" / "script.py").write_text(WALK)
    play.say("acts", acts="keys")
    until(lambda: play.fight.acts == "keys")
    code, words = say("run", "--live", "--acts", "keys")
    assert code == 1 and words.startswith(f"The game of {play.folder} is played with real keys now, and they go to the window in front.")
    code, words = say("open", site)
    assert code == 1 and "a second game would stop it" in words
    assert say("run", "--live")[0] == 0, "with the game's own controls both play"
    until(lambda: one.host.engine.fight)
    assert play.fight.lost_at is None


# The host of one project, as a process


def program(folder, *words):
    done = subprocess.run([sys.executable, "-m", "taketurn_host", *words], cwd=folder, capture_output=True, text=True, timeout=60)
    return done.returncode, done.stdout + done.stderr


def test_a_host_of_its_own_is_found_from_its_project_alone(home, folder, other, monkeypatch):
    monkeypatch.chdir(other)
    try:
        cli.start_host(own=True)
        mine = json.loads((own_host(other, home) / "host.json").read_text())
        cli.start_host(own=True)
        assert json.loads((own_host(other, home) / "host.json").read_text()) == mine, "one is enough"
        assert program(other / "taketurn", "state") == (1, "No game plugged in.\nTry: taketurn-host open\n")
        assert not (home / "host.json").exists(), "that one answered"
        assert program(folder, "state")[0] == 1 and json.loads((home / "host.json").read_text())["port"] != mine["port"]
        assert program(other, "shutdown") == (0, "Unplugged.\n")
        assert (home / "host.json").exists() and not (own_host(other, home) / "host.json").exists()
        cli.start_host(own=True)
    finally:
        assert program(folder, "shutdown", "--all") == (0, "Unplugged 2 hosts.\n")
    assert not (home / "host.json").exists() and not (own_host(other, home) / "host.json").exists()


def test_a_host_of_its_own_that_crashed_is_forgotten(home, other, monkeypatch):
    monkeypatch.chdir(other)
    (place := own_host(other, home)).mkdir(parents=True)
    ended = subprocess.Popen([sys.executable, "-c", ""])
    ended.wait()
    (place / "host.json").write_text(json.dumps({"pid": ended.pid, "port": 1, "token": "x"}))
    assert cli.place() == home


# A script and the files beside it


def points(play, other, monkeypatch) -> None:  # noqa: F811
    """Each project has a points.py, and the host was started in the other one."""
    (play.folder / "taketurn" / "points.py").write_text("mine")
    (other / "taketurn" / "points.py").write_text("theirs")
    (other / "points.py").write_text("theirs")
    monkeypatch.chdir(other)


def test_a_script_reads_the_file_beside_it(play, other, monkeypatch):  # noqa: F811
    points(play, other, monkeypatch)
    play.open(ends=30)
    rule = "@rule(MINE)\ndef walk(s): return do.move(1, 0)\n"
    play.save(READS + rule)
    record = play.say("run")
    assert [one.text for one in play.engine.script.rules] == ["mine"]
    assert record["scriptFile"] == "taketurn/script.py", "and its attempt names it as before"
    play.say("replay", n=1)  # from the saved version, which lies in another folder
    assert play.say("run", seeds=[1, 2])["result"] == "done"
    assert play.say("write", text=READS + rule)["rules"] == ["mine"]


def test_a_save_in_the_middle_of_a_run_reads_it_too(play, other, monkeypatch):  # noqa: F811
    points(play, other, monkeypatch)
    play.open()
    play.live(WALK)
    play.save(READS + "@rule(MINE + ' again')\ndef walk(s): return do.move(1, 0)\n")
    until(lambda: [one.text for one in play.engine.script.rules] == ["mine again"])
    assert play.engine.script_error is None


def test_try_reads_it_from_any_folder_of_the_project(play, monkeypatch, capsys):  # noqa: F811
    (play.folder / "taketurn" / "points.py").write_text("mine")
    play.save(READS + "@rule(MINE)\ndef walk(s): return do.move(1, 0)\n")
    monkeypatch.chdir(play.folder / "taketurn")
    assert main(["try", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["data"]["rules"] == ["mine"]


def test_a_soak_reads_it_although_it_plays_a_copy(soaks, monkeypatch, tmp_path):  # noqa: F811
    folder = soaks.host.folder / "taketurn"
    (folder / "points.py").write_text("mine")
    (folder / "script.py").write_text(READS + "@rule(MINE)\ndef walk(s): return do.move(1, 0)\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    soaks.say(seeds=2, sessions=1)
    done = soaks.end()
    assert done["runs"] == 2 and not done["problems"], done


def test_a_mistake_names_the_script_as_before(play):  # noqa: F811
    play.open()
    play.save(IMPORT + "x = 1\nx.y\n")
    answer = play.host.run("run")
    assert answer["error"] == "taketurn/script.py does not work yet. Line 3: 'int' object has no attribute 'y'."


def test_a_host_from_before_an_update_is_not_used(home, folder, monkeypatch):
    monkeypatch.chdir(folder)
    try:
        cli.start_host()
        cli.start_host()
        monkeypatch.setattr(cli, "__version__", "9.0.0")
        with pytest.raises(HostError) as told:
            cli.start_host()
        assert "still version" in told.value.answer["error"] and "9.0.0" in told.value.answer["error"]
        assert told.value.answer["try"].startswith("taketurn-host shutdown")
        monkeypatch.setattr(cli, "__version__", "0.9.0")
        cli.start_host()  # a connector that began before the update goes on with the new host
    finally:
        assert program(folder, "shutdown", "--all")[0] == 0

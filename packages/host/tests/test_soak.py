"""`soak` against small games with no picture, one for each window. Real sockets, real time."""

import asyncio
import json
import time

import pytest

from taketurn_host import soak, system
from taketurn_host.cli import words
from taketurn_host.connector import connector
from taketurn_host.project import HostError
from tests.stub_game import StubGame
from tests.test_connector import use
from tests.test_engine import FAST, WALK
from tools.stage import Stage, until


class Fight(StubGame):
    """An odd seed wins and an even one loses. Its steps run by `ends`, as in the stub."""

    def _new(self, seed, level):
        super()._new(seed, level)
        self.result = "died" if seed % 2 == 0 else "won"


class Chrome:
    """Stands in for the program of one window."""

    def __init__(self, pid, page):
        self.pid, self.page, self.gone = pid, page, False

    def poll(self):
        return 0 if self.gone else None

    def kill(self):
        self.gone = True
        self.page.close()


class Here(soak.Player):
    """The player of a window in this process, where a test can look inside."""

    def end(self):
        pass


class Soaking:
    def __init__(self, host, folder):
        self.host, self.folder, self.opened = host, folder, []

    def say(self, **args):
        answer = self.host.run("soak", **args)
        assert answer["ok"], answer
        return answer["data"]

    def end(self):
        until(lambda: self.host.host.soak.done.is_set(), 30)
        return json.loads((self.place / "soak.json").read_text())

    @property
    def place(self):
        return self.host.host.soak.place

    def lines(self):
        return [json.loads(line) for line in (self.place / "runs.jsonl").read_text().splitlines()]

    def names(self, folder):
        return sorted(int(file.name.split(".")[0]) for file in (self.place / folder).iterdir())


@pytest.fixture
def soaks(start, windows, folder, monkeypatch):
    windows.clear()
    host = start(FAST)
    made = Soaking(host, folder)
    made.ends, made.says, made.levels = 20, True, False

    def start_game(link, url, *more, program=None):
        number = len(made.opened) + 1
        windows[str(number)] = "Stub"  # every window has the same title
        agent = next(flag for flag in more if "TakeTurnSoak" in flag)
        who = {"pid": 4000 + number * made.says} if program else {"agent": agent}
        made.opened.append(Chrome(4000 + number, Fight(host.host.port, ends=made.ends, levels=made.levels, **who)))
        made.url = url
        return made.opened[-1]

    monkeypatch.setattr(soak, "start_game", start_game)
    monkeypatch.setattr(soak, "Apart", Here)
    monkeypatch.setattr(soak, "PAUSE", 60_000)  # a busy PC must not change what these tests count
    monkeypatch.setattr(host.host, "_wait_for_address", lambda *_: None)
    monkeypatch.setattr(system, "stop", lambda program: program.kill())
    (folder / "taketurn").mkdir()
    (folder / "taketurn" / "script.py").write_text(WALK, encoding="utf-8")
    (folder / "taketurn.json").write_text(json.dumps({
        "name": "Stub", "url": "http://localhost:5173/?late=0",
        "soak": {"stage": "player.health", "place": ["player.x", "player.z"], "switches": "look=low"}}))
    return made


def test_a_soak_adds_up(soaks):
    begun = soaks.say(seeds=10, sessions=3)
    assert begun["running"] and begun["sessions"] == 3
    done = soaks.end()
    assert (done["runs"], done["won"], done["died"], done["left"]) == (10, 5, 5, 0)
    lines = soaks.lines()
    assert sorted(one["seed"] for one in lines) == soaks.names("tapes") == list(range(1, 11))
    assert soaks.names("lost") == [2, 4, 6, 8, 10]
    assert done["fights"] == lines, "in the order they ended"
    assert {one["session"] for one in lines} == {1, 2, 3} and len(soaks.opened) == 3
    assert done["byCause"] == {"ring": 5} and done["byStage"] == {"80": 5}
    assert done["address"] == "?late=0&look=low" and "look=low" in soaks.url
    assert done["ended"] >= done["started"] and done["level"] == 1 and done["game"] == "stub"
    for one in lines:  # the tape is of that very fight
        assert json.loads((soaks.place / "tapes" / f"{one['seed']}.json").read_text())["seed"] == one["seed"]
    assert soaks.say(report="last")["runs"] == 10
    assert all(chrome.gone for chrome in soaks.opened), "every window it opened is closed"


def test_a_soak_makes_no_attempt(soaks):
    soaks.say(seeds=2, sessions=1)
    soaks.end()
    assert soaks.host.run("attempts")["data"] == []
    assert not (soaks.folder / ".taketurn" / "attempts").exists() or not list((soaks.folder / ".taketurn" / "attempts").iterdir())


def test_stop_lets_the_fights_end_and_resume_plays_the_rest_once(soaks):
    soaks.ends = 40
    begun = soaks.say(seeds=9, sessions=2)
    until(lambda: len(soaks.host.host.soak.fights) >= 2)
    said = soaks.host.run("stop")
    assert said["data"] == {"soak": begun["id"], "playing": 2} and "--resume" in words("stop", said)
    half = soaks.end()
    assert 2 < half["runs"] < 9 and half["left"] == 9 - half["runs"]
    first = {one["seed"] for one in soaks.lines()}
    (soaks.folder / "taketurn" / "script.py").write_text("broken(", encoding="utf-8")  # it plays the script it began with
    with (soaks.place / "runs.jsonl").open("a") as file:
        file.write('{"seed": 9, "wo')  # as if the PC went off in the middle of a line
    assert soaks.say(resume=begun["id"])["left"] == half["left"]
    done = soaks.end()
    assert sorted(one["seed"] for one in soaks.lines()) == list(range(1, 10)) and first < set(range(1, 10))
    assert (done["runs"], done["left"], done["id"]) == (9, 0, begun["id"])
    assert "was played" in soaks.host.run("soak", resume=begun["id"])["error"]


def test_a_window_that_dies_gives_its_seed_back(soaks):
    soaks.ends = 40
    soaks.say(seeds=6, sessions=2)
    until(lambda: len(soaks.host.host.soak.playing) == 2 and len(soaks.opened) == 2)
    time.sleep(0.2)
    soaks.opened[1].kill()
    done = soaks.end()
    assert sorted(one["seed"] for one in soaks.lines()) == [1, 2, 3, 4, 5, 6] and done["problems"] == []
    assert len(soaks.opened) == 3, "it opened again"


def test_a_player_apart_answers_and_ends_with_its_line(folder, home):
    apart = soak.Apart(folder, home / "soak" / "1", FAST)
    assert apart.ask("page", "Stub", "http://localhost:5173", 1, False) == (503, {"error": "starting"})
    with pytest.raises(HostError, match="AttributeError"):  # nothing is open, so there is nothing to play
        apart.play("script.py", 1, None)
    apart.process.kill()
    with pytest.raises(HostError, match="own process stopped"):
        until(lambda: apart.ask("page", "Stub", "http://localhost:5173", 1, False)[0] != 503)
    apart.end()


def test_a_page_that_loads_again_says_why(soaks, monkeypatch):
    monkeypatch.setattr(soak, "GIVE_UP", 1)
    soaks.ends = 100_000
    soaks.say(seeds=1, sessions=1)
    host = soaks.host.host
    until(lambda: (fight := host.soak.windows[0].player.engine.fight) and fight.t > 0.1)
    first = soaks.opened[0]
    again = Fight(host.port, ends=100_000, agent=first.page.headers["User-Agent"])  # what a dev server does after a save
    found = soaks.end()
    again.close()
    assert found["problems"] == ["Window 1 stopped. The game's page loaded again in the middle of a fight."]
    said = soak.words(found | {"running": False})
    assert "A dev server does that when a file is saved." in said and "hmr: false" in said


def test_a_page_that_loads_again_in_the_first_moment_says_why_too(soaks, monkeypatch):
    """Between the first read of the fight and the question when it began."""
    monkeypatch.setattr(soak, "GIVE_UP", 1)
    start, again = soak.Fighter._write_start, []

    def late(self, fight):
        if not again:
            again.append(Fight(soaks.host.host.port, ends=100_000, agent=soaks.opened[0].page.headers["User-Agent"]))
            until(lambda: self.link.game and self.link.game is not fight.game)
        return start(self, fight)

    monkeypatch.setattr(soak.Fighter, "_write_start", late)
    soaks.ends = 100_000
    soaks.say(seeds=1, sessions=1)
    found = soaks.end()
    again[0].close()
    assert found["problems"] == ["Window 1 stopped. The game's page loaded again in the middle of a fight."]


def test_a_page_that_leaves_as_the_fight_begins_says_why_too(soaks, monkeypatch):
    monkeypatch.setattr(soak, "GIVE_UP", 1)
    begin = soak.Fighter.run

    def run(self, args):
        begin(self, args)
        soaks.opened[0].page.close()
        until(lambda: not self.link.game)

    monkeypatch.setattr(soak.Fighter, "run", run)
    soaks.ends = 100_000
    soaks.say(seeds=1, sessions=1)
    assert soaks.end()["problems"] == ["Window 1 stopped. The game's page closed, or lost its connection."]


def test_a_window_that_never_comes_back_is_given_up(soaks, monkeypatch):
    soaks.say(seeds=3, sessions=1)
    soaks.end()
    monkeypatch.setattr(soak.Player, "play", lambda *_: 1 / 0)
    soaks.say(seeds=3, sessions=1)
    done = soaks.end()
    assert done["runs"] == 0 and done["left"] == 3 and done["problems"] == ["Window 1 stopped. Something broke in the host: ZeroDivisionError."]


@pytest.mark.exact
def test_a_slow_fight_is_played_again_and_counts_on_the_last_window(soaks, monkeypatch):
    slow, tried = {2: 1, 3: 9}, []  # seed 2 is slow once, seed 3 every time
    timed = soak.Fighter._timed_read

    def slower(self, fight, ms):
        timed(self, fight, ms)
        if len(fight.reads) == 5:
            tried.append(fight.seed)
            slow[fight.seed] = slow.get(fight.seed, 0) - 1
            if slow[fight.seed] >= 0 and fight.seed == 2:
                fight.ticks.append(soak.PAUSE + 1)  # the PC stood still once
            elif slow[fight.seed] >= 0:
                fight.slow_reads = True

    monkeypatch.setattr(soak.Fighter, "_timed_read", slower)
    soaks.say(seeds=4, sessions=2)
    done = soaks.end()
    assert sorted(one["seed"] for one in soaks.lines()) == soaks.names("tapes") == [1, 2, 3, 4], "a soak gets to its end"
    assert 3 in done["slow"] and done["left"] == 0 and done["again"] == len(tried) - 4 >= 1
    assert "as with taketurn-host run" in soak.words(done | {"running": False})


def test_a_soak_on_a_slow_pc_goes_down_to_one_window(soaks, monkeypatch):
    """Every read is slow, on any number of windows. It said "0 fights" before, however long it ran."""
    monkeypatch.setattr(soak, "PAUSE", -1)
    soaks.say(seeds=6, sessions=4)
    done = soaks.end()
    assert (done["runs"], done["left"], done["fewest"]) == (6, 0, 1) and done["slow"] and done["again"] >= 3
    said = soak.words(done | {"running": False, "stood": 168})
    monkeypatch.setattr(soak, "PAUSE", 100)
    said = soak.words(done | {"running": False, "stood": 168, "late": 0})
    assert "It stood still for 168 ms, and 100 is the most." in said and '"rate"' not in said
    assert "So I went down from 4 windows to 1. Next time: --sessions 1" in said


def test_a_report_in_the_middle_has_what_ended_so_far(soaks):
    soaks.ends = 60
    soaks.say(seeds=8, sessions=2)
    until(lambda: len(soaks.host.host.soak.fights) >= 2)
    now = soaks.say(report="last")
    assert now["runs"] >= 2 and now["running"] and f"SOAK: {now['runs']} of 8. " in soak.progress(now) and "in play." in soak.progress(now)
    busy = soaks.host.run("soak", seeds=3)
    assert "soak --report last" in busy["try"] and "taketurn-host stop" in busy["try"]
    soaks.host.run("stop")
    soaks.end()


def test_the_script_is_tried_on_the_level_of_the_soak(soaks, monkeypatch):
    soaks.levels, usual = True, Fight._state
    monkeypatch.setattr(Fight, "_state", lambda game: {**usual(game), "packs": [{"x": 3}] if game.level > 1 else []})
    (soaks.folder / "taketurn" / "script.py").write_text(WALK.replace("return", "min(one.x for one in s.packs); return"), encoding="utf-8")
    assert "does not work yet" in soaks.host.run("soak", seeds=2, sessions=1)["error"]
    soaks.say(seeds=2, sessions=1, level=2)
    assert soaks.end()["runs"] == 2


def test_what_is_refused(soaks):
    def refused(**args):
        answer = soaks.host.run("soak", **args)
        assert not answer["ok"]
        return answer["error"]

    assert "How many seeds" in refused()
    assert "1 to 16 windows" in refused(seeds=3, sessions=17)
    assert "There is no nothing.py" in refused(seeds=3, script="nothing.py")
    assert "no soak yet" in refused(report="last")
    (soaks.folder / "taketurn" / "script.py").write_text("broken(", encoding="utf-8")
    assert "does not work yet" in refused(seeds=3) and all(chrome.gone for chrome in soaks.opened)
    assert not (soaks.folder / ".taketurn" / "soaks").exists(), "a soak that never began leaves nothing"
    (soaks.folder / "taketurn" / "script.py").write_text(WALK, encoding="utf-8")
    soaks.say(seeds=4, sessions=1)
    assert "A soak is running: SOAK: " in refused(seeds=3)
    assert "A soak is running" in soaks.host.run("run")["error"]
    soaks.end()


def test_the_host_can_close_in_the_middle(soaks):
    soaks.ends = 5000
    soaks.say(seeds=6, sessions=2)
    until(lambda: len(soaks.host.host.soak.playing) == 2)
    place = soaks.place
    soaks.host.stop()
    left = json.loads((place / "soak.json").read_text())
    assert left["ended"] and left["left"] == 6 and all(chrome.gone for chrome in soaks.opened)


def test_an_agent_soaks_through_the_connector(soaks):
    (begun, failed), = use(("soak", {"seeds": 2, "sessions": 1}))
    assert not failed, begun
    soaks.end()
    (text, failed), = use(("soak_report", {}))
    assert not failed and json.loads(text)["runs"] == 2 and "fights" not in json.loads(text)
    assert {"soak", "soak_report"} <= {one.name for one in asyncio.run(connector().list_tools())}


HEAD = {"soak": 1, "id": "2026-12-24-01", "game": "colossus", "seeds": {"from": 1, "count": 40}, "sessions": 4, "hours": 0.2,
        "again": 0, "slow": [], "problems": []}


def lost(x, z, seconds=61.0, **more):
    return {"seed": 1, "won": False, "result": "died", "seconds": seconds, "killedBy": "foot", "stage": 2, "end": [x, z],
            "readsASecond": 119.9, **more}


def test_the_worst_spot_and_the_report():
    heap = [lost(3, -8), lost(3.5, -8.5), lost(4, -8, killedBy="ring"), lost(2, -8), lost(3, -7, 63.0)]
    away = [lost(20, 0), lost(4.6, -8), lost(-9, 9, stage=1)]
    found = soak.summary(HEAD, [*away, *heap, {**lost(3, -8), "won": True, "result": "won", "killedBy": None}])
    assert found["worst"] == {"at": [3, -8], "within": 1.5, "count": 5, "share": 0.556, "killedBy": "foot", "stage": 2, "seconds": 61.0}
    assert found["byStage"] == {"1": 1, "2": 7} and found["byCause"] == {"foot": 7, "ring": 1}
    assert soak.words(found | {"running": False}) == (
        "9 fights on 4 windows in 12 min. Won 1. Lost 8.\n"
        "5 ended on one spot: 56% of all fights. Foot, phase 2, about 61 s in.\n"
        "31 seeds left. Go on: taketurn-host soak --resume 2026-12-24-01")
    few = soak.summary(HEAD | {"seeds": {"from": 1, "count": 3}}, [lost(0, 0), lost(9, 9), lost(20, 0, readsASecond=70.0)])
    assert "No one spot stands out." in soak.words(few | {"running": False})


def test_a_game_that_names_no_place_gets_no_spot():
    one = {"seed": 1, "won": False, "result": "died", "seconds": 4, "killedBy": None}
    found = soak.summary(HEAD | {"seeds": {"from": 1, "count": 1}}, [one])
    assert "worst" not in found and "byStage" not in found
    assert soak.words(found | {"running": False}) == "1 fight on 4 windows in 12 min. Won 0. Lost 1."


def test_fights_that_are_the_same_fight():
    def tape(*inputs):
        return [[step, action, []] for step, action in inputs]

    kinds = soak.Kinds()
    assert kinds.like(1, tape((10, "trace"), (60, "print"))) == 1
    assert kinds.like(2, tape((11, "trace"), (58, "print"))) == 1, "one hand is never as quick as another"
    assert kinds.like(3, tape((10, "trace"), (90, "print"))) == 3, "later is another fight"
    assert kinds.like(4, tape((10, "trace"), (60, "loop"))) == 4 and kinds.like(5, tape((10, "trace"))) == 5

    def played(likes):
        one = {"won": True, "result": "won", "seconds": 4, "killedBy": None}
        return soak.summary(HEAD | {"seeds": {"from": 1, "count": len(likes)}}, [{**one, "seed": 1 + n, "like": like} for n, like in enumerate(likes)])

    few = played([1, 2] * 10)
    assert few["different"] == 2
    assert "Only 2 of these 20 fights were different." in soak.words(few | {"running": False})
    many = played(list(range(1, 21)))
    assert many["different"] == 20 and "different" not in soak.words(many | {"running": False})
    assert "different" not in soak.words(played([1, 1, 1]) | {"running": False}), "three fights say nothing"


def test_half_a_last_line_is_no_fight(tmp_path):
    (tmp_path / "soak.json").write_text(json.dumps(HEAD))
    (tmp_path / "runs.jsonl").write_text(json.dumps(lost(1, 1)) + '\n{"seed": 2, "wo')
    assert len(soak.read(tmp_path)[1]) == 1


@pytest.mark.chrome
def test_two_windows_of_colossus_at_once(capsys):
    """Two real windows, four short fights. The script only walks, so each ends soon."""
    with capsys.disabled(), Stage("colossus") as stage:
        stage.script.write_text(WALK, encoding="utf-8")
        stage.say("soak", seeds=4, sessions=2)
        one = stage.host.host.soak
        until(one.done.is_set, 120)
        done = json.loads((one.place / "soak.json").read_text(encoding="utf-8"))
        print(f"\n{soak.words(done | {'running': False})}\nreads a second {done['readsASecond']}")
        assert done["runs"] + len(done["slow"]) == 4 and {line["session"] for line in done["fights"]} == {1, 2}
        assert len(list((one.place / "tapes").iterdir())) == done["runs"]
        assert all(line["hash"] and len(line["end"]) == 2 for line in done["fights"])




def a_program(soaks, program_file):
    program_file(soaks.folder / "game.exe")
    config = json.loads((soaks.folder / "taketurn.json").read_text())
    (soaks.folder / "taketurn.json").write_text(json.dumps(config | {"url": "game.exe", "rate": 60}))


def test_a_soak_of_a_program(soaks, program_file, monkeypatch):
    """It has no page to carry a mark, so each window is known by its own number."""
    a_program(soaks, program_file)
    monkeypatch.setattr("taketurn_host.link.program_name", lambda pid: "game.exe")
    soaks.say(seeds=6, sessions=3)
    done = soaks.end()
    assert (done["runs"], done["won"], done["died"]) == (6, 3, 3) and soaks.url == "game.exe"
    assert {one["session"] for one in soaks.lines()} == {1, 2, 3} and done["address"] == ""


def test_a_program_that_does_not_say_its_number(soaks, program_file):
    a_program(soaks, program_file)
    soaks.says = False  # they all say the same one, and it is nobody's
    answer = soaks.host.run("soak", seeds=2, sessions=1)
    assert "must add its process id to /connect, as pid" in answer["error"]


def test_the_words_about_speed():
    data = {"runs": 1, "hours": 0, "sessions": 1, "won": 1, "died": 0, "crashed": 0, "stopped": 0, "again": 0,
            "problems": [], "left": 0, "running": False, "readsASecond": {"middle": 59.0}, "id": "x"}
    assert "This PC held 59 reads a second on 1 window, not 120." in soak.words(data)
    assert "Try fewer" not in soak.words(data) and "reads" not in soak.words(data | {"rate": 60})
    assert "Try fewer: --sessions 4" in soak.words(data | {"sessions": 8})
    assert '"rate": 60' in soak.words(data | {"again": 3}) and '"rate": 60' not in soak.words(data | {"again": 3, "rate": 60})

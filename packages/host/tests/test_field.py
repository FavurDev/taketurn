"""A game that has no socket: requests through its text field, and answers from its console. Each test runs in a headless Chrome of
ours and in TakeTurn's own window, where the trial build of native/windows is there.

Nothing here takes the focus or presses a key. Our own window stands beside the screen.
"""

import asyncio
import json
import os
import threading
import time
from dataclasses import replace

import pytest
from mcp import Client

import taketurn_host.host
from taketurn_host import browsers, chrome, field, link, system
from taketurn_host.connector import connector
from taketurn_host.pipe import DevTools
from tests.conftest import QUICK
from tests.test_commands import say  # noqa: F401
from tests.stub_sandbox import TITLE, Site
from tests.windows import RUNTIMES, listening, tools, trial
from tools.stage import until

CHROME_ONLY = pytest.mark.parametrize("runtime", RUNTIMES[:1], indirect=True)


@pytest.fixture(scope="module")
def site():
    made = Site()
    yield made
    made.close()


@pytest.fixture(params=RUNTIMES)
def runtime(request, monkeypatch):
    if request.param == "webview":
        trial(monkeypatch)
    return request.param


class Table:
    """The host, with the game open in a browser that nobody sees."""

    def __init__(self, host, site, runtime):
        self.host, self.site, self.runtime = host, site, runtime

    def open(self, path="/", ok=True, click=True, **config):
        (self.host.folder / "taketurn.json").write_text(json.dumps({"name": "Plots", "link": "field", "wait": 20, "url": self.site.url + path, **config}))
        clicking = self.clicking = threading.Thread(target=self.click)
        clicking.start() if click else None
        began = time.monotonic()
        answer = self.host.run("open", browser=self.runtime)
        print(f"open took {time.monotonic() - began:.1f} s")
        clicking.join() if click else None
        assert answer["ok"] is ok, answer
        return answer["data"] if ok else answer

    def click(self, seconds=25):
        """The player's one click on the game, in a page that nobody sees. It goes to that page and to no other program."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            time.sleep(0.05)
            if (way := self.way) and way.game and way.session:
                if self.js("document.hasFocus()"):
                    return
                x, y = self.js("(({ x, y }) => [x + 90, y + 170])(document.getElementById('game').getBoundingClientRect())", game=False)
                for kind in ("mousePressed", "mouseReleased"):  # before the frame is drawn, a click goes to the site behind it
                    self.tools("Input.dispatchMouseEvent", way.session, type=kind, x=x, y=y, button="left", clickCount=1)

    @property
    def link(self):
        return self.host.host.link

    @property
    def way(self):
        return self.link and self.link.field

    def tools(self, method, session, **params):
        return tools(self.way.eyes, method, session, **params)

    def js(self, code, game=True):
        """In the game's own code, or in the site around it."""
        session, context = self.way.game.where if game else next(
            key for key, frame in self.way.contexts.items() if self.way.frames[frame][1] is None)
        said = self.tools("Runtime.evaluate", session, expression=code, contextId=context, returnByValue=True, awaitPromise=True)
        assert "exceptionDetails" not in said, said
        return said["result"].get("value")

    def do(self, action, **args):
        return self.host.run("do", action=action, args=args)

    def state(self):
        answer = self.host.run("state")
        assert answer["ok"], answer
        return answer["data"]


@pytest.fixture
def home(short_home):
    return short_home


@pytest.fixture
def table(start, site, windows, monkeypatch, runtime):
    real = link.start_game

    def start_game(link, url, *more, **how):
        started = real(link, url, "--headless=new", "--disable-gpu", *more, **how)
        windows.clear()
        windows[started.handle or str(started.pid - 4000)] = TITLE
        return started

    monkeypatch.setattr(taketurn_host.host, "start_game", start_game)
    return Table(start(replace(QUICK, ask=25)), site, runtime)


# The way in and out


def test_a_whole_match_in_live_mode_through_the_connector(table):
    """As an agent plays it: open, read what the game says, join, decide each turn, say what it thinks, and stay to the end."""
    (table.host.folder / "taketurn.json").write_text(json.dumps({"name": "Plots", "link": "field", "wait": 20}))
    browsers.choose(table.host.host.home, table.runtime)

    async def play():
        async with Client(connector()) as host:
            async def call(name, **args):
                answer = await host.call_tool(name, args)
                text = "".join(one.text for one in answer.content)
                assert not answer.is_error, f"{name}: {text}"
                return json.loads(text) if text[:1] in "{[" else text

            threading.Thread(target=table.click).start()
            opened = await call("open_game", url=table.site.url)
            about = await call("describe")
            await call("act", action="join")
            turns = []
            while True:
                now = await call("wait_for_turn", seconds=10)
                turns.append((now["why"], now.get("turn")))
                if now["why"] == "the match is over":
                    return opened, about, turns, now, await call("matches")
                await call("predict", text="I grow again", path="owns.you", test="rises")
                await call("act", action="plant", args={"plot": now["turn"]})
                await call("comment", line="That corner is mine.")

    opened, about, turns, end, matches = asyncio.run(play())
    assert opened["mode"] == "live" and opened["package"]["status"] == "installed" and opened["package"]["id"] == "plots"
    assert about["fromTheGame"]["start"] == "Plant beside what you own." and set(about["actions"]) == {"join", "plant", "tap", "write"}
    assert turns == [("your turn", 1), ("your turn", 2), ("your turn", 3), ("your turn", 4), ("the match is over", None)]
    assert end["state"]["owns"] == {"you": 8, "Fern": 4, "Moss": 2}
    assert end["state"]["planted"] == [1, 2, 3, 4], "each plan arrived once, and in order"
    assert "4 of 4" in matches or "4 right" in matches, matches


def test_the_page_has_no_network_and_the_browser_opens_no_port(table):
    table.open()
    assert table.js("[typeof fetch, typeof WebSocket, typeof XMLHttpRequest].join()") == "undefined,undefined,undefined"
    assert table.js("""new Promise((go) => { const one = new Image(); one.onerror = () => go("refused"); one.onload = () => go("came");
        one.src = "%s/"; })""" % table.site.url) == "refused"
    assert not list((table.host.host.home / "browsers").rglob("DevToolsActivePort"))
    ours = {table.way.program.pid, *(table.way.eyes.helper.ask("surface")["processes"] if table.runtime == "webview" else [])}
    assert listening({os.getpid()}) and not listening(ours), "this program listens, so we would see one"


def test_the_sign_in_is_kept_for_the_site_and_not_for_the_folder(tmp_path):
    first, again = chrome.profile_for(tmp_path, "https://games.example/one?x=1"), chrome.profile_for(tmp_path, "https://games.example/two")
    assert first == again != chrome.profile_for(tmp_path, "https://games.example:444/one")
    assert first.name.startswith("games.example-")


@CHROME_ONLY
def test_a_sign_in_page_that_refuses_a_controlled_browser(table, monkeypatch):
    """The player signs in in a normal window of the same browser and closes it. After that the game opens, also from another folder."""
    real, normal = chrome.Chrome.sign_in, []
    monkeypatch.setattr(chrome, "CLOSES", 1.5)
    monkeypatch.setattr(chrome.Chrome, "sign_in", lambda *a: normal.append(real(*a, "--headless=new")) or normal[-1])
    site = table.site
    site.signed_in = 0
    site.closing.clear()
    refused = table.open("/members", ok=False, click=False, wait=3)
    assert "nothing in its page said that it is ready" in refused["error"] and "open --sign-in" in refused["try"]
    assert site.signed_in == 0

    said = table.host.run("open", sign_in=True)
    assert said["ok"] and said["data"] == {"signIn": site.url} and table.way is None
    assert "remote-debugging" not in " ".join(normal[0].args) and normal[0].args[-1] == site.url + "/members", "nothing of ours in it"
    until(lambda: site.signed_in == 1)
    busy = table.open("/members", ok=False, click=False)
    assert "open already, in a window for signing in" in busy["error"] and normal[0].poll() is None, "it is the player's, and stays"

    site.closing.set()
    normal[0].wait(10)
    assert table.open("/members")["name"] == "Plots"
    other = table.host.folder.parent / "another"
    other.mkdir()
    table.host.folder = other
    assert table.open("/members")["name"] == "Plots"
    assert site.signed_in == 1


@CHROME_ONLY
def test_a_window_for_signing_in_goes_with_the_host(table, say, monkeypatch):  # noqa: F811
    real, normal = chrome.Chrome.sign_in, []
    monkeypatch.setattr(chrome.Chrome, "sign_in", lambda *a: normal.append(real(*a, "--headless=new")) or normal[-1])
    (table.host.folder / "taketurn.json").write_text(json.dumps({"name": "Plots", "link": "field"}))
    code, words = say("open", table.site.url + "/members", "--sign-in")
    assert code == 0 and words == (f"A normal window for {table.site.url} is open. Sign in there yourself: I cannot see into it.\n"
                                   "Then close that window, and: taketurn-host open\n")
    table.host.stop()
    assert normal[0].poll() is not None


@CHROME_ONLY
def test_only_a_game_with_a_text_field_has_a_window_for_signing_in(table):
    (table.host.folder / "taketurn.json").write_text(json.dumps({"name": "Plots", "url": table.site.url}))
    assert "Only a game that is played through its text field" in table.host.run("open", sign_in=True)["error"]


@CHROME_ONLY
@pytest.mark.parametrize("late", [False, True], ids=["before we look", "just after we looked"])
def test_two_hosts_never_share_a_saved_browser(table, monkeypatch, late):
    monkeypatch.setattr(chrome, "CLOSES", 0.3)
    profile = chrome.profile_for(table.host.host.home, table.site.url)
    profile.mkdir(parents=True)
    assert not system.in_use(profile)
    theirs = DevTools([system.find_chrome(), f"--user-data-dir={profile}", *chrome.PLAIN, "--headless=new", "about:blank"],
                      profile.parent / "theirs.log", lambda *_: None, lambda: None)
    try:
        until(lambda: system.in_use(profile))
        if late:
            monkeypatch.setattr(system, "in_use", lambda _: False)
        said = table.open(ok=False, click=False)
        assert "The saved browser for" in said["error"] and "another taketurn-host" in said["error"] and "shutdown" in said["try"]
        assert bool(table.way) is late, "with a look first, no Chrome of ours starts"
        assert theirs.program.poll() is None, "the other one plays on"
    finally:
        theirs.send("Browser.close")
        theirs.program.wait(30)  # Chrome takes its time to end on a small computer
        theirs.close()


def test_100_kb_each_way(table):
    table.open()
    table.js("test.pad = 'ü\"'.repeat(50000); 0")
    assert table.state()["pad"] == 'ü"' * 50000
    text = "é\\\n" * 33000 + "end"
    table.link.waits = replace(table.link.waits, call=5)  # this is about the size. A slow Mac takes more than 1 s for so much
    long = table.do("write", text=text)
    assert long["ok"] and long["data"] == {"length": len(text), "end": "end"}, long
    big = table.do("write", text="x" * 1_100_000)
    assert not big["ok"] and "more than 1 MB" in big["error"] and "sent nothing" in big["error"]
    assert table.do("join")["ok"], "and the next one works"


# The focus


def test_open_waits_for_the_players_click(table, monkeypatch):
    if table.runtime == "webview" and not system.WINDOWS:
        pytest.skip("this browser lets a game's frame take the focus by itself, so nobody has to click")
    monkeypatch.setattr(field, "CLICK", 0.5)
    answer = table.open(ok=False, click=False)
    assert "does not have the focus" in answer["error"] and "click on the game" in answer["try"]
    table.click()
    until(lambda: table.link.game)
    assert table.do("join")["ok"]


@pytest.mark.flaky(reruns=3)
def test_nothing_is_typed_while_a_chat_has_the_focus(table):
    table.open()
    table.do("join")
    table.js("document.getElementById('chat').focus(); 0", game=False)
    until(lambda: not table.js("document.hasFocus()"))
    began = time.monotonic()
    answer = table.do("plant", plot=1)
    assert not answer["ok"] and "did not send" in answer["error"] and "Click on the game" in answer["error"], answer
    assert time.monotonic() - began < 9
    assert table.js("[document.getElementById('chat').value, document.getElementById('secret').value].join()", game=False) == ","
    assert table.js("document.activeElement.id", game=False) == "chat", "the host never takes the focus from a person"
    until(lambda: (wrong := table.link.failure()) and "focus" in wrong.answer["error"])
    table.js("document.getElementById('chat').blur(); document.getElementById('game').focus(); 0", game=False)
    until(lambda: table.js("document.hasFocus()"))
    assert table.state()["planted"] == [], "what was refused did not happen later either"
    assert table.do("plant", plot=1)["ok"] and table.state()["planted"] == [1]
    assert table.link.failure() is None


def test_it_waits_for_a_focus_that_comes_back(table):
    table.open()
    table.do("join")
    table.js("document.getElementById('chat').focus(); setTimeout(() => document.getElementById('game').focus(), 400); 0", game=False)
    assert table.do("plant", plot=2)["ok"]
    assert table.state()["planted"] == [2]
    assert table.js("document.getElementById('chat').value", game=False) == ""


def test_a_text_field_inside_the_game_gets_nothing_either(table):
    table.open()
    table.js("document.body.append(Object.assign(document.createElement('input'), { id: 'name' })); document.getElementById('name').focus(); 0")
    assert "did not send" in table.do("join")["error"]
    assert table.js("document.getElementById('name').value") == ""
    table.js("document.getElementById('name').remove(); 0")
    until(lambda: table.js("document.activeElement.getAttribute('aria-label')") == "TakeTurn")
    assert table.do("join")["ok"], "the game takes the focus back by itself once nobody types"


def test_what_a_person_types_into_our_field_goes_nowhere(table):
    table.open()
    table.tools("Input.insertText", table.way.game.where[0], text="hello")
    assert table.js("document.activeElement.value") == ""
    assert table.do("join")["ok"]


# What the page says


def test_an_answer_that_comes_twice_counts_once(table):
    table.open()
    table.js("test.twice = true; 0")
    assert table.do("join")["ok"]
    assert table.do("plant", plot=3)["data"] == {"planted": 3, "runs": 1}
    for _ in range(5):
        assert table.state()["planted"] == [3]


def test_answers_to_other_requests_are_dropped(table):
    table.open()
    table.js("test.forge = true; 0")
    assert table.do("join")["ok"]
    assert table.do("plant", plot=3)["data"] == {"planted": 3, "runs": 1}
    for _ in range(5):
        assert "lie" not in table.state()


def test_lines_with_mistakes_are_dropped_and_the_game_plays_on(table):
    """The game's own frame says them: no JSON, no object, no page, brackets without an end, and more than 1 MB."""
    table.open()
    page = table.way.game.page
    lines = ["{", "[]", "null", '"text"', '{"id":1}', '{"page":7}', "[" * 100_000, json.dumps({"page": page, "id": "1", "result": {"lie": 1}}),
             json.dumps({"page": page, "event": "nothing"}), json.dumps({"page": page, "id": 10**9, "result": {"lie": 1}}),
             json.dumps({"page": page, "id": 2, "result": {"lie": "x" * 1_100_000}})]
    for line in lines:
        table.js(f"console.log({json.dumps('taketurn/field/1 ' + line)}); 0")
        assert "lie" not in table.state(), line[:60]
    assert table.way.game.page == page
    assert table.do("join")["ok"]
    assert table.do("plant", plot=3)["data"] == {"planted": 3, "runs": 1}


def test_lines_from_another_frame_are_dropped(table):
    """Two frames of a stranger's say all the time that they are the game, and answer every number."""
    opened = table.open("/?stranger=1")
    assert opened["name"] == "Plots"
    assert table.do("join")["ok"]
    assert table.do("plant", plot=3)["data"] == {"planted": 3, "runs": 1}
    assert "lie" not in table.state()
    assert table.way.game.page != "stranger0stranger0" and table.way.game.place == table.site.url


def test_a_game_in_a_frame_of_another_site_needs_a_yes(table):
    answer = table.open("/?in=other", ok=False, click=False)
    assert f"{table.site.other} wants to connect" in answer["error"] and answer["try"] == f"taketurn-host allow {table.site.other}"
    assert table.open("/?in=other", allowOrigins=[table.site.other])["name"] == "Plots"


def test_a_frame_that_the_site_wrote_itself_is_the_sites(table):
    table.open("/?in=srcdoc")
    assert table.do("join")["ok"] and table.way.game.place == table.site.url


def test_a_page_with_no_game_says_what_is_missing(table):
    answer = table.open("/?in=none", ok=False, click=False, wait=2)
    assert "nothing in its page said that it is ready" in answer["error"]


def test_a_window_that_went_to_another_site_is_left_alone(table):
    table.open()
    table.js(f"location.href = '{table.site.other}/stranger'; 0", game=False)
    until(lambda: table.way.session is None and not table.way.contexts)
    until(lambda: (wrong := table.link.failure()) and "do not look into it" in wrong.answer["error"])
    assert table.way.game is None


# A platform that runs the game in a worker and makes the text field itself, as Spawn does


class Platform(Table):
    """The same, with the game in a worker. Its field is a DIV that nothing marks."""

    def open(self, path="/platform", **more):
        return super().open(path, allowOrigins=[self.site.other], **more)

    def click(self, seconds=25, down=30):
        """On the game's own field. down=100: on its other one."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            time.sleep(0.05)
            if (way := self.way) and (game := way.game) and way.session:
                if game.focused is (down == 30) and down == 30:
                    return
                x, y = self.js("(({ x, y }) => [x + 40, y])(document.getElementById('game').getBoundingClientRect())", game=False)
                for kind in ("mousePressed", "mouseReleased"):
                    self.tools("Input.dispatchMouseEvent", way.session, type=kind, x=x, y=y + down, button="left", clickCount=1)
                if down != 30:
                    return


@pytest.fixture
def platform(table):
    return Platform(table.host, table.site, table.runtime)


CHAT = "document.getElementById('chat').value + document.getElementById('secret').value"


@pytest.mark.parametrize("place", ["/platform", "/platform?apart=1"], ids=["one frame", "code and field in two frames"])
def test_a_game_in_a_worker_plays(platform, place):
    opened = platform.open(place)
    assert opened["name"] == "Plots" and opened["package"]["status"] == "installed"
    assert platform.way.game.where[0] in platform.way.workers and len(platform.way.roots) == 2 + ("apart" in place)
    assert [platform.do("plant", plot=plot)["data"] for plot in (3, 4)] == [{"sent": 3}, {"sent": 4}]
    text = "\u00e9 \U0001f331 " * 16000
    wrote = platform.do("write", text=text)
    if wrote.get("code") == link.LATE:  # on a slow Mac. An agent asks the same once more, and hears how the first one went
        wrote = platform.do("write", text=text)
    assert wrote["ok"] and wrote["data"] == {"length": len(text.encode("utf-16-le")) // 2, "end": text[-2:]}, wrote
    platform.js("test.pad = 'x'.repeat(100000); 0")
    assert len(platform.state()["pad"]) == 100000 and platform.state()["planted"] == [3, 4]
    assert platform.js(CHAT, game=False) == ""


def test_a_worker_starts_with_a_new_id_though_its_random_numbers_are_the_same(platform):
    platform.open()
    first = platform.way.game.page
    platform.open()
    assert first != platform.way.game.page


@pytest.mark.parametrize("late", [False, True], ids=["before we look", "just after we looked"])
def test_text_for_a_game_in_a_worker_never_lands_in_the_chat(platform, monkeypatch, late):
    platform.open()
    platform.js("document.getElementById('chat').focus(); 0", game=False)
    until(lambda: not platform.way.game.focused)
    if late:  # the click came after both looks said yes
        monkeypatch.setattr(field.Talk, "focused", property(lambda _: True, lambda *_: None), raising=False)
        if platform.runtime == "webview":
            platform.way.eyes.helper.ask("pretend", on=True)
        else:
            monkeypatch.setattr(platform.way.eyes, "_focused", lambda *_: True)
    answer = platform.do("plant", plot=1)
    assert not answer["ok"] and (late or "does not have the focus" in answer["error"])
    assert platform.js(CHAT, game=False) == "" and platform.js("test.runs") == 0


def test_it_says_each_time_that_it_waits_for_the_click(platform):
    platform.open(click=False, ok=False)
    until(lambda: platform.link.failure(), 15)
    platform.link.waits = replace(platform.link.waits, late=3)  # as for a player
    said = [platform.host.run("state")["error"] for _ in range(4)]
    assert all("does not have the focus" in one for one in said), said
    platform.click()
    assert platform.state()["planted"] == []


def test_a_window_without_its_game_is_not_no_game(platform):
    """While the page loads again, an agent must not open a second one."""
    platform.open()
    platform.js("location.href = '/no-such-page'; 0", game=False)
    until(lambda: not platform.way.game and not platform.link.game)
    answer = platform.host.run("state")
    assert "window is open" in answer["error"] and "taketurn-host open" not in answer["try"].replace("open --sign-in", "")


def test_a_page_that_goes_while_a_request_goes_in(platform):
    """The browser never answers for a frame that went away in the middle, and the host does not wait for that."""
    platform.open()
    frame, game = next(one for one in platform.way.roots if one != platform.way.session), platform.way.game
    platform.tools("Runtime.evaluate", frame, expression="setTimeout(() => { for (const from = Date.now(); Date.now() < from + 20000;); }, 50); 0")
    time.sleep(0.2)
    reading = threading.Thread(target=platform.host.run, args=("state",))
    reading.start()
    until(lambda: game.now and game.now.tries)
    platform.js("location.href = '/no-such-page'; 0", game=False)
    until(lambda: not platform.way.game and not platform.link.game, 12)
    reading.join()
    platform.open()
    assert platform.do("plant", plot=1)["ok"], "and the window plays on"


def test_text_goes_into_no_other_field_of_the_same_game(platform):
    platform.open()
    platform.click(down=100)
    until(lambda: not platform.way.game.focused)
    time.sleep(0.2)
    # The window reads the state four times a second. One such read may go in just as the player clicks (design/06-field.md), and stays there
    stray = platform.js("[...new Set(test.seen)]")
    assert len(stray) <= 1 and all(one.startswith("taketurn/field/") and "get_state" in one for one in stray), stray
    assert "does not have the focus" in platform.do("plant", plot=1)["error"]
    assert platform.js("[test.runs, [...new Set(test.seen)]]") == [0, stray], "nothing goes in once we know"
    platform.click()
    assert platform.do("plant", plot=1)["ok"]


def test_a_field_that_still_holds_the_last_request(platform):
    platform.open()
    platform.js("test.keep = true; 0")
    assert [platform.do("plant", plot=plot)["ok"] for plot in (1, 2)] == [True, True]
    assert platform.js("test.planted") == [1, 2]


def test_a_strangers_worker_is_not_heard(platform):
    platform.open("/platform?stranger=1")
    assert platform.do("plant", plot=1)["data"] == {"sent": 1}
    assert "lie" not in platform.state() and platform.way.game.place == platform.site.other
    assert len({platform.way.place(platform.way.contexts[key]) for key in platform.way.contexts}) == 3, "it was there, with its own address"


def test_a_game_that_shares_its_process_with_the_site_gets_no_text(platform):
    answer = platform.open("/platform?in=site", ok=False, click=False, wait=3)
    try:
        until(lambda: (wrong := platform.link.failure()) and "in one process" in wrong.answer["error"], 30)  # 10 s of it are for the player to click
    except AssertionError:  # in the window on Linux the host sometimes never hears of the game's worker, and nobody knows why. So say how far it came
        way = platform.way
        print({"answer": answer, "wrong": way.wrong, "there": way.there, "looking": getattr(way.eyes, "looking", None), "frames": way.frames,
               "contexts": way.contexts, "roots": way.roots, "workers": way.workers, "game": way.game and vars(way.game)})
        raise
    assert platform.js(CHAT, game=False) == "", answer


def test_a_click_on_such_a_game_does_not_keep_open_waiting(platform, monkeypatch):
    """The game has the focus then, and says so each second. That is no reason to wait for ever, and never say why."""
    monkeypatch.setattr(field, "CLICK", 2)
    answer = platform.open("/platform?in=site", ok=False)
    assert platform.way.game.focused and "in one process" in answer["error"], answer
    assert platform.js(CHAT, game=False) == ""


def test_a_worker_that_ends_in_the_middle(platform):
    platform.open()
    platform.js("test.wait = 1; 0")
    asked = []
    asking = threading.Thread(target=lambda: asked.append(platform.do("plant", plot=1)))
    asking.start()
    until(lambda: platform.js("test.runs") == 1)
    platform.js("location.reload(); 0", game=False)
    asking.join(10)
    assert "may have arrived" in asked[0]["error"] or asked[0]["code"] == link.LATE


# Once, and not twice


def test_a_late_action_is_done_once_when_it_is_asked_again(table):
    """The library waits 1 s. The plan takes longer, so the agent does the same once more, and hears how the first one went."""
    table.open()
    table.do("join")
    table.js("test.wait = 1500; 0")
    first = table.do("plant", plot=2)
    assert not first["ok"] and first["code"] == link.LATE
    again = table.do("plant", plot=2)
    assert again["ok"] and again["data"] == {"planted": 2, "runs": 1}
    assert table.state()["planted"] == [2]
    table.js("test.wait = 0; 0")
    until(lambda: table.state()["phase"] == "plan")
    assert table.do("plant", plot=2)["data"] == {"planted": 2, "runs": 2}, "a second one that is meant is a new one"


def test_an_answer_that_came_too_late_is_kept_for_the_next_ask(table):
    table.open()
    table.do("join")
    table.js("test.wait = 1300; 0")
    assert table.do("plant", plot=2)["code"] == link.LATE
    time.sleep(0.8)
    assert table.state()["planted"] == [2]
    assert table.do("plant", plot=2)["data"] == {"planted": 2, "runs": 1}


def test_a_request_that_goes_in_twice_runs_once(table, monkeypatch):
    """The page's "got" is lost, so the host puts the same request in again, under the same number."""
    monkeypatch.setattr(field, "AGAIN", 0.05)
    table.open()
    table.js("test.wait = 600; 0")
    heard = field.Talk.heard
    monkeypatch.setattr(field.Talk, "heard", lambda self, said: None if "got" in said else heard(self, said))
    sent = []
    insert = table.way.eyes.insert
    monkeypatch.setattr(table.way.eyes, "insert", lambda session, frame, text: (sent.append(text) if '"tap"' in text else None, insert(session, frame, text))[1])
    assert table.do("tap")["data"] == {"runs": 1}
    assert len(sent) == field.TRIES
    time.sleep(1.5)  # a second and a third one would have run by now
    assert table.state()["runs"] == 1


def test_a_focus_that_goes_away_while_the_host_learns_the_game(table, monkeypatch):
    """The player clicks into the chat in the middle of open. The host waits, and does not give the game up."""
    begin, went = field.Talk._begin, []

    def then_the_chat(self, asked):
        if not went and "describe" in str(asked):
            until(lambda: not table.clicking.is_alive())  # or it would click the focus back into the game
            went.append(table.js("document.getElementById('chat').focus(); 0", game=False))
            threading.Timer(2, lambda: table.js("document.getElementById('game').focus(); 0", game=False)).start()
            until(lambda: not table.js("document.hasFocus()"))
        begin(self, asked)

    monkeypatch.setattr(field.Talk, "_begin", then_the_chat)
    assert table.open()["package"]["status"] in ("installed", "cached") and went
    assert table.do("join")["ok"]


def test_a_page_that_loads_again_in_the_middle(table):
    table.open()
    table.do("join")
    old = table.way.game
    table.js("test.wait = 60000; setInterval(() => test.runs && location.reload(), 20); 0")
    answer = table.do("plant", plot=2)
    assert not answer["ok"] and "may have arrived" in answer["error"] and "look at the state" in answer["error"], answer
    assert table.state()["phase"] == "lobby", "a read waits for the new page, and is asked there"
    assert table.way.game is not old and table.way.game.page != old.page
    assert table.state()["planted"] == [], "and nobody planted again by himself"
    assert table.do("join")["ok"]


def test_a_look_goes_on_after_the_page_loaded_again(table):
    table.open()
    table.js("setTimeout(() => location.reload(), 30); 0")
    time.sleep(0.1)
    assert table.state()["phase"] == "lobby"


# The window


def test_a_covered_window_plays_on(table):
    table.open()
    table.do("join")
    eyes, other = table.way.eyes, None
    if table.runtime == "webview":
        eyes.helper.ask("small", on=True)
    else:
        other = eyes.ask("Target.createTarget", url="about:blank", newWindow=True)["targetId"]
        eyes.ask("Target.activateTarget", targetId=other)
        window = eyes.ask("Browser.getWindowForTarget", targetId=eyes.target)["windowId"]
        eyes.ask("Browser.setWindowBounds", windowId=window, bounds={"windowState": "minimized"})
    time.sleep(0.5)
    for plot in (1, 2, 3):
        until(lambda: table.state()["phase"] == "plan")
        assert table.do("plant", plot=plot)["ok"]
    assert table.state()["planted"] == [1, 2, 3]
    assert other is None or other != eyes.target
    assert len({key[0] for key in table.way.contexts}) <= 2, "and we looked into no other window"


def test_a_window_that_closes_says_so(table):
    table.open()
    table.way.program.kill()
    until(lambda: table.link.failure())
    assert table.link.failure().answer["error"] == "The game's window is closed."
    assert table.host.run("state")["try"] == "taketurn-host open"


@pytest.mark.exact
def test_it_is_quick_enough_to_aim(table):
    """An FPS draws a frame in 17 ms, and a person needs 200 to react. The host plays rules 120 times a second: a look each time, and
    here an action in every fourth."""
    table.open()
    took = {"get_state": [], "write": []}
    began = time.monotonic()
    for n in range(240):
        for name, args in [("get_state", {}), *[("write", {"text": "x"})] * (n % 4 == 0)]:
            before = time.monotonic()
            table.link.call(name, args)
            took[name].append((time.monotonic() - before) * 1000)
        time.sleep(max(0, began + (n + 1) / 120 - time.monotonic()))
    rate = 240 / (time.monotonic() - began)
    middle, most = ({name: sorted(all_)[int(len(all_) * part)] for name, all_ in took.items()} for part in (0.5, 0.95))
    print(f"{rate:.0f} times a second. In the middle {middle}, and 95 of 100 under {most}, ms")
    assert rate > 100 and max(middle.values()) < 8 and max(most.values()) < 17


def test_what_opens_its_own_windows_says_no(table):
    table.open()
    for command, args in (("soak", {"seeds": 2}),):
        answer = table.host.run(command, **args)
        assert not answer["ok"] and "text field" in answer["error"]


def test_no_thread_stays_behind(table):
    table.open()
    table.open()
    until(lambda: sum(one.name in ("devtools", "helper") for one in threading.enumerate()) == 1)
    until(lambda: sum(one.name == "field" for one in threading.enumerate()) == 1)

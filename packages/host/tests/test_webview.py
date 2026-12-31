"""TakeTurn's own window, in its trial build: real pages, real profiles, real pictures. The window stands beside the screen. It takes no
focus, and nothing here presses a key of this computer: what goes to our bar goes to that window alone.

How a game with no network is played there is in test_field.py, which runs in both browsers.
"""

import json
import os
import re
import shutil
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

import taketurn_host.host
from taketurn_host import record, system, webview
from taketurn_host.helper import VERSION, Helper
from taketurn_host.pipe import Refused
from taketurn_host.project import HostError, Waits
from tests import conftest
from tests.stub_home import Home
from tests.stub_page import ask
from tests.windows import ASIDE, HERE, HOSTED, TRIAL, cross, end, ended, front, key, listening, press, trial
from tools.stage import Running, until

pytestmark = pytest.mark.skipif(not HERE, reason="no trial build of TakeTurn's own window: native/README.md")
WINDOWS = pytest.mark.skipif(not system.WINDOWS, reason="only on Windows")
WAITS = Waits(ask=25, back=5, late=1, front=0.3, idle=0.4)


@pytest.fixture
def home(short_home):
    return short_home


@pytest.fixture(scope="module")
def home_site():
    made = Home()
    yield made
    made.close()


@pytest.fixture
def site(home_site):
    home_site.valid = {"me"}
    home_site.asked.clear()
    return home_site


class Window:
    """The host with a game open, and what a test wants to do in its window."""

    def __init__(self, host, site):
        self.host, self.site = host, site

    def open(self, path="/game", ok=True, url=None, **config):  # the first one on a fresh runner starts the browser from a cold disk
        (self.host.folder / "taketurn.json").write_text(json.dumps({"name": "Coins", "wait": 30 if os.environ.get("CI") else 10, **config}))
        answer = self.host.run("open", url=url or self.site.url + path, browser="webview")
        assert answer["ok"] is ok, answer
        return answer["data"] if ok else answer

    @property
    def surface(self):
        return self.host.host.surface

    @property
    def link(self):
        return self.host.host.link

    def tell(self, do, **more):
        return self.surface.helper.ask(do, **more)

    def page(self, method, session="root", **params):
        said = self.tell("devtools", method=method, session=session, params=json.dumps(params))
        return said["result"]

    def js(self, code, click=False):
        said = self.page("Runtime.evaluate", expression=code, returnByValue=True, awaitPromise=True, userGesture=click)
        assert "exceptionDetails" not in said, said
        return said["result"].get("value")

    def go(self, path):
        self.js(f"location.href = {json.dumps(path)}; 0")

    def bar(self):
        return self.tell("bar")["bar"]

    def press(self, name):
        press(self, name)

    def state(self):
        answer = self.host.run("state")
        assert answer["ok"], answer
        return answer["data"]

    def take(self):
        """One more coin. Answers how many the browser keeps now."""
        answer = self.host.run("do", action="take")
        assert answer["ok"], answer
        return answer["data"]["coins"]

    def no(self):
        """What the host says when it does not play."""
        answer = self.host.run("do", action="count")
        assert not answer["ok"], answer
        return answer["error"]


@pytest.fixture
def quiet(monkeypatch):
    trial(monkeypatch)
    monkeypatch.setattr(taketurn_host.host, "PORTS", conftest.PORTS)


@pytest.fixture
def begin(home, folder, quiet, site):
    """Starts a host. More than one, one after the other or at once, share the player's data."""
    if not HOSTED:
        pytest.skip("the host finds no window on Wayland alone")
    running = []

    def begin(folder=folder, home=home):
        running.append(Window(Running(home, folder, WAITS), site))
        return running[-1]

    yield begin
    for one in running:
        one.host.stop()


@pytest.fixture
def window(begin):
    return begin()


def family(window) -> set[int]:
    return {window.surface.pid, *window.tell("surface")["processes"]}


def alive(pids) -> set[int]:
    return {pid for pid in pids if system.program_name(pid).startswith(("msedgewebview2", Path(webview.PROGRAM).stem.lower())) and not ended(pid)}  # on Linux and macOS all of the browser is our program


# A guest plays


def test_a_guest_game_opens_straight_into_play_with_the_bar_below(window, site):
    before = front()
    opened = window.open()
    assert opened["name"] == "Coins" and opened["browser"]["name"] == "webview" and re.fullmatch(r"[\d.]+", opened["browser"]["version"])
    assert window.host.run("do", action="count")["data"] == {"sent": 1} and window.state()["who"] is None
    seen = window.tell("surface")
    (x, y, wide, high), (inside, whole) = seen["game"], seen["inside"]
    assert (x, y, wide) == (0, 0, inside) and 30 < whole - high < 120 and window.surface.foot == whole - high
    assert not window.bar()["open"] and not window.link.field, "no text field, so nothing looks into the page"
    assert front() == before
    assert window.open()["name"] == "Coins", "and once more"
    assert "/login" not in site.asked


def test_the_title_says_the_real_site_and_nothing_secret(window, site):
    window.open("/game?token=canary12345")
    titled = lambda: window.tell("surface")["window"]  # noqa: E731
    until(lambda: "Coins" in titled())
    assert titled() == f"TakeTurn | {site.url} | Coins"
    window.js("document.title = 'Coins canary12345'; 0")
    until(lambda: titled() == f"TakeTurn | {site.url}")
    window.js("document.title = 'A\\u202eB\\n' + 'x'.repeat(90); 0")
    until(lambda: titled().startswith(f"TakeTurn | {site.url} | A B xxx"))
    assert len(titled()) < 110
    window.go(site.other + "/plain")
    until(lambda: titled() == f"TakeTurn | {site.other} | plain")


def test_the_browser_says_honestly_what_it_is(window, site):
    window.open()
    assert all((" Edg/" if system.WINDOWS else " Chrome/") in one for one in site.agents)
    assert window.js("[typeof window.chrome?.webview?.hostObjects, navigator.webdriver].join()").endswith("false")


# Signing in


def signed_in(window, more="?for=600"):
    window.js(f"location.href = '/in{more}&port=' + new URLSearchParams(location.search).get('taketurn_port'); 0")

    def plays():  # the page before this one is just leaving, so a state may not come
        answer = window.host.run("state")
        return answer["ok"] and answer["data"]["who"] == "me"

    until(plays)


def test_a_sign_in_lasts_over_two_restarts_and_in_another_project(begin, tmp_path):
    first = begin()
    first.open()
    signed_in(first)
    assert first.take() == 1
    first.host.stop()
    for folder in (first.host.folder, tmp_path / "another"):
        folder.mkdir(exist_ok=True)
        again = begin(folder)
        again.open("/another/game")
        assert again.state() == {"who": "me", "coins": 1, "keys": [], "sent": 0, "over": False, "crash": None}
        again.host.stop()


def test_what_a_site_ends_stays_ended(begin, site):
    """A sign-in for one session, one that the site took back, and one that the player ended."""
    for how, how_it_ends in (("?x=1", lambda one: None), ("?for=600", lambda one: site.valid.clear()),
                             ("?for=600", lambda one: (one.go("/out"), until(lambda: "/out" in site.asked), time.sleep(0.3)))):
        site.valid.add("me")
        one = begin()
        one.open()
        signed_in(one, how)
        how_it_ends(one)
        one.host.stop()
        again = begin()
        again.open()
        assert again.state()["who"] is None, how
        assert site.asked.count("/login") == 0, "a guest game asks for nothing"
        again.host.stop()


def test_each_site_and_each_data_folder_has_a_profile_of_its_own(begin, site, tmp_path):
    one = begin()
    one.open()
    assert one.take() == 1
    one.open(url=site.other + "/game")
    assert one.state()["coins"] == 0
    one.open()
    assert one.state()["coins"] == 1
    root = one.host.host.home
    named = {webview.profile_for(root, url): url for url in (site.url, site.other)}
    assert webview.profile_for(root, site.url + "/a?b=1") in named, "a path makes no difference"
    assert {each: json.loads((each / "profile.json").read_text())["origin"] for each in (root / "browsers").iterdir()} == named
    one.host.stop()
    (root / "second").mkdir()
    second = begin(home=root / "second")
    second.open()
    assert second.state()["coins"] == 0


KEEPS = """(async () => {
  const offline = await caches.open('offline');
  await offline.put('/a.js', new Response('hello'));
  const saves = await new Promise((yes, no) => {
    const asked = indexedDB.open('saves', 1);
    asked.onupgradeneeded = () => asked.result.createObjectStore('all');
    asked.onsuccess = () => yes(asked.result);
    asked.onerror = () => no(asked.error);
  });
  await new Promise((yes, no) => {
    const write = saves.transaction('all', 'readwrite');
    write.objectStore('all').put(new Blob(['x'.repeat(200000)]), 'big');
    write.oncomplete = yes;
    write.onabort = () => no(write.error);
  });
  return await (await offline.match('/a.js')).text();
})()"""


@WINDOWS
def test_what_a_site_keeps_fits_into_a_path_of_windows(window):
    """Windows takes 259 letters, unless a person turned on more. This PC may have, so count them."""
    window.open()
    assert window.js(KEEPS) == "hello"
    window.surface.stop()
    data = webview.profile_for(window.host.host.home, window.site.url) / "d"
    behind = max(len(str(one)) for one in data.rglob("*")) - len(str(data))
    longest = Path(r"C:\Users") / ("x" * 20) / r"AppData\Local\taketurn-host\port-47900" / data.relative_to(window.host.host.home)
    assert behind > 100 and len(str(longest)) <= 110 and 110 + behind <= 259


@WINDOWS
def test_a_path_that_is_too_long_is_refused_and_nothing_is_lost_quietly(begin, home):
    deep = home / ("x" * 80)
    deep.mkdir()
    answer = begin(home=deep).open(ok=False)
    assert "too long for Windows" in answer["error"] and "TAKETURN_HOST_DATA" in answer["try"]
    assert not (deep / "browsers").exists()


def test_two_hosts_never_share_a_profile(begin, monkeypatch, tmp_path):
    monkeypatch.setattr(webview, "PATIENCE", 200)
    one = begin()
    one.open()
    (tmp_path / "other").mkdir()
    helper = Helper(TRIAL / webview.PROGRAM, tmp_path / "log", lambda *_: None, lambda: None)  # another host on the same data
    try:
        helper.ask("hello", version=VERSION, root=str(one.host.host.home))
        with pytest.raises(Refused, match="busy"):
            helper.ask("open", **asked(one.site.url, patience=200))
    finally:
        helper.close()
    assert helper.program.wait(10) == 0
    assert one.state()["coins"] == 0, "the first one plays on"


def asked(site, **more):
    return {"url": site + "/game", "origin": site, "mode": "socket", "profile": webview.profile_name(site), "patience": 0, **ASIDE, **more}


@pytest.mark.parametrize(("breaks", "says"), [
    (lambda place: (place / "profile.json").write_text('{"format": "taketurn-profile/1", "backend": "BACKEND", "origin": "https://other.example"}'.replace("BACKEND", webview.BACKEND)), "belongs to something else"),
    (lambda place: (place / "profile.json").write_text("{"), "belongs to something else"),
    (lambda place: (place / "profile.json").unlink(), "belongs to something else"),
    (lambda place: (place / "runtime").write_text("999.0.1.2"), f"A newer {'WebView2' if system.WINDOWS else 'version'}"),
    (lambda place: ((place / "runtime").unlink(), (place / "runtime").mkdir()), "cannot write")], ids=["another site", "not readable", "no name", "newer", "locked"])
def test_a_folder_that_is_not_right_is_left_as_it_is(begin, breaks, says, site):
    one = begin()
    one.open()
    assert one.take() == 1
    place = webview.profile_for(one.host.host.home, site.url)
    one.surface.stop()
    breaks(place)
    answer = one.open(ok=False)
    assert says in answer["error"] and ("--browser chrome" in answer["try"]) != system.MAC, answer  # a Mac has no other way
    assert (place / "d").is_dir() and len(list(place.parent.iterdir())) == 1, "no new empty profile in its place"


# While the window does not show the game


def picture(window):
    return window.host.run("state", picture=True)


def held(window, says):
    """Nobody plays, and nobody looks."""
    until(lambda: window.surface.failure())
    assert says in window.no()
    assert not picture(window)["ok"] and window.link.glance(window.surface.handle) is None


@pytest.mark.parametrize("link", ["socket", "field"])
@pytest.mark.parametrize(("where", "says"), [("/login", "a page for signing in"), ("OTHER/plain", "went from")], ids=["on the same site", "on another site"])
def test_a_page_for_signing_in_is_the_players_alone(window, site, where, says, link):
    opened = "/game"
    window.open(opened) if link == "socket" else None
    if link == "field":
        window.open("/plain", ok=False, link="field", wait=1)
        until(lambda: window.js("document.title") == "plain")
    window.go(where.replace("OTHER", site.other))
    held(window, says)
    if link == "field":
        assert window.link.field.session is None and not window.link.field.frames
    assert window.surface.poll() is None, "the window stays, so that the player can sign in"


def test_after_signing_in_elsewhere_the_same_window_plays_on(window, site):
    window.open()
    port = window.js("new URLSearchParams(location.search).get('taketurn_port')")
    window.go(f"/away?port={port}")
    held(window, "went from")
    assert site.other in window.no() and "sign in" in window.host.run("state")["try"]
    window.go(f"{site.url}/in?for=600&port={port}")
    until(lambda: window.link.game)
    assert window.state()["who"] == "me"
    assert picture(window)["ok"]


def test_a_second_window_is_not_looked_into_and_the_game_waits(window, site):
    window.open()
    window.js("open('/plain'); 0")
    time.sleep(0.5)
    assert window.tell("popups")["titles"] == [], "one that nobody clicked for does not open"
    window.js("window.one = open('/login', '', 'width=400,height=300'); 0", click=True)
    held(window, "opened a second window")
    until(lambda: window.tell("popups")["titles"] == [f"TakeTurn | {site.url} | A window that the page opened"])
    window.js("one.close(); 0")
    until(lambda: window.link.game)
    assert window.host.run("do", action="count")["data"] == {"sent": 1}


def test_an_address_that_we_do_not_open(window, site):
    window.open()
    for address in ("http://example.com/", "file:///c:/windows/win.ini", "ms-settings:", "https://me:secret@example.com/"):
        window.go(address)
        time.sleep(0.2)
    assert window.state()["who"] is None, "the game is still there"
    with pytest.raises(HostError, match="opens https, and http only on this computer"):
        webview.WebView().open(window.link, "http://192.0.2.1/game")


def test_a_page_that_does_not_load_says_so(window, site):
    window.open()
    with_nobody = conftest.PORTS[-1]
    window.go(f"http://127.0.0.1:{with_nobody}/")
    until(lambda: window.surface.failure())
    assert "did not load" in window.no() or "went from" in window.no()
    assert window.open("/lost")["name"] == "Coins", "a site may serve its game with the number 404"


# Sound


def test_a_game_starts_muted_and_the_bar_has_a_button_for_it(window):
    muted = lambda: window.tell("bar")["muted"]  # noqa: E731
    assert window.open()["sound"] is False and muted() == [True]
    window.press("Unmute")
    until(lambda: muted() == [False])
    until(lambda: any(one["text"] == "Mute" for one in window.bar()["parts"]))
    until(lambda: not any(one["focus"] for one in window.bar()["parts"])), "the game has the keyboard again, so the agent can go on"
    window.go("/game")
    until(lambda: window.link.game)
    assert muted() == [False], "another page is as loud as the one before"
    window.press("Mute")
    until(lambda: muted() == [True])
    window.press("Unmute")
    until(lambda: muted() == [False])
    window.open()
    assert muted() == [True], "and each start is muted"


def test_a_second_window_is_as_loud_as_the_first(window):
    muted = lambda: window.tell("bar")["muted"]  # noqa: E731
    window.open()
    window.js("open('/login'); 0", click=True)
    until(lambda: muted() == [True, True])
    window.press("Unmute")
    until(lambda: muted() == [False, False])


def test_a_player_can_ask_for_sound_from_the_start(window):
    window.open()
    answer = window.host.run("open", url=window.site.url + "/game", browser="webview", sound=True)
    assert answer["ok"] and answer["data"]["sound"] is True, answer
    assert window.tell("bar")["muted"] == [False] and any(one["text"] == "Mute" for one in window.bar()["parts"])


# To clear what a site keeps


def test_clear_asks_first_and_takes_this_site_alone(window, site):
    window.open(url=site.other + "/game")
    assert window.take() == 1
    window.open()
    signed_in(window)
    assert window.take() == 1
    window.press("Details")
    until(lambda: window.bar()["open"])
    window.press("Clear this site\u2019s data")
    until(lambda: window.bar()["asking"])
    says = next(one["text"] for one in window.bar()["parts"] if one["text"].startswith("Clear the TakeTurn profile"))
    assert site.url in says and "all games sharing this profile" in says and "local saves" in says
    window.press("Cancel")
    until(lambda: not window.bar()["asking"])
    assert window.state()["coins"] == 1 and window.state()["who"] == "me"
    window.press("Clear this site\u2019s data")
    until(lambda: window.bar()["asking"])
    window.press("Clear data")
    until(lambda: any(one["text"].startswith("Cleared.") for one in window.bar()["parts"]))
    until(lambda: window.link.game)
    assert (window.state()["coins"], window.state()["who"]) == (0, None)
    window.open(url=site.other + "/game")
    assert window.state()["coins"] == 1, "the other site lost nothing"


# The end of each part


@pytest.mark.parametrize("who", ["the program", "the browser", "the host's pipe", "a person"])
def test_nothing_stays_behind(window, who):
    window.open()
    pids, surface = family(window), window.surface
    assert len(alive(pids)) > 3
    if who == "the program":
        surface.program.kill()
    elif who == "the browser":
        end(max(pids & {surface.browser_pid}))
    elif who == "the host's pipe":
        surface.program.stdin.close()
    else:
        cross(surface)
    until(lambda: not alive(pids), 12)
    until(lambda: not window.link.game)
    assert window.host.run("state")["try"].startswith("taketurn-host open")
    window.open()
    assert window.host.run("do", action="count")["data"] == {"sent": 1}, "and the profile is free again"


def test_a_page_that_crashes_is_told_and_can_be_opened_again(window):
    window.open()
    threading.Thread(target=lambda: pytest.raises(Exception, window.page, "Page.crash"), daemon=True).start()
    until(lambda: window.surface.failure())
    assert "crashed" in window.no() and window.surface.poll() is None
    window.open()
    assert window.host.run("do", action="count")["ok"]


def test_ten_times_open_and_closed(window):
    every = set()
    for _ in range(10):
        window.open()
        every |= family(window)
    window.surface.stop()
    until(lambda: not alive(every))
    assert sum(one.name == "helper" for one in threading.enumerate()) == 0


# Who is heard


def test_only_a_page_in_our_window_is_the_game(window, site):
    window.open()
    status, body, _ = ask(window.host.host.port, "stranger", origin=site.url, title="Coins")
    assert (status, body) == (503, {"idle": True}) and "stranger" not in window.link.pages
    assert window.host.run("do", action="count")["ok"]


def test_nothing_listens_and_nothing_from_outside_changes_the_browser(monkeypatch, begin, tmp_path):
    monkeypatch.setenv("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--remote-debugging-port=47855")
    monkeypatch.setenv("WEBVIEW2_USER_DATA_FOLDER", str(tmp_path / "elsewhere"))
    monkeypatch.setenv("CHROME_DEVEL_SANDBOX", str(tmp_path / "elsewhere"))
    window = begin()
    window.open()
    assert not listening(family(window))
    assert not (tmp_path / "elsewhere").exists()


def test_no_secret_is_written_down(window, site, home, folder):
    window.open("/game?token=canary-in-the-address")
    window.js("console.log('canary-in-the-console'); console.log('taketurn/field/1 canary-in-a-line'); 0")
    window.go("/login?code=canary-in-a-callback")
    held(window, "a page for signing in")
    window.host.run("state")
    window.host.stop()
    looked = 0
    for place in (home, folder):
        for file in place.rglob("*"):
            if file.is_file() and "browsers" not in file.parts:
                looked += 1
                assert b"canary" not in file.read_bytes(), file
    assert looked > 3


# Pictures


def test_a_picture_has_the_page_and_not_the_bar(window):
    window.open()
    window.press("Details")
    until(lambda: window.bar()["open"])
    until(lambda: window.surface.foot > 120)
    seen = window.link.glance(window.surface.handle)
    high = window.tell("surface")["game"][3]
    assert seen.height == high
    until(lambda: (now := window.link.glance(window.surface.handle)) and tuple(now.pixels[-now.stride:][:3]) == (0, 0, 255)), "the red foot of the page is the last row"
    answer = picture(window)
    assert answer["ok"] and (window.host.folder / answer["data"]["picture"]).read_bytes().startswith(b"\x89PNG")
    assert window.link.tt.observe.capture(window.link.game.page.sid, label="the end").image_bytes, "the library knows this window too"


@WINDOWS
@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="no ffmpeg")
def test_a_film_has_the_page_and_not_the_bar(window, tmp_path):
    window.open()
    surface, out = window.surface, tmp_path / "out.mp4"
    page = record.fit(surface.handle, 640, 360, surface.view)
    assert page == (640, 360) and surface.foot > 30, "the page has the size that the film needs, and the bar is more than that"
    film = record.Film(surface.handle, tmp_path / "0.mkv", int(time.time() * 1e6), record.PROCESSOR)
    record.Job._rolling([film])
    window.js("document.body.append('x'); 0")  # a window that never changes gives one frame
    time.sleep(0.6)
    film.end()
    record.compose([(film.file, record.Box(0, 0, 640, 360), page, surface.foot)], (640, 360), 0.3, 0.3, out, record.PROCESSOR)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-frames:v", "1", "-vf", "format=rgb24", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
    row = lambda y: tuple(raw[(y * 640 + 600) * 3:][:3])  # noqa: E731
    near = lambda one, two: all(abs(a - b) < 14 for a, b in zip(one, two, strict=True))  # noqa: E731
    assert near(row(1), (0x12, 0x34, 0x56)), f"the page's first row, and no title: {row(1)}"
    assert near(row(357), (255, 0, 0)), f"the page's red foot, and no bar: {row(357)}"


@WINDOWS
def test_a_film_is_thrown_away_when_the_window_showed_something_else(window, monkeypatch, tmp_path):
    window.open()
    monkeypatch.setattr(record, "Film", lambda handle, file, *_: SimpleNamespace(file=file, end=lambda: None, program=SimpleNamespace(poll=lambda: 0)))
    monkeypatch.setattr(record, "encoder", list)
    monkeypatch.setattr(record, "compose", lambda *_: None)
    job = record.Job(window.host.host, tmp_path, None, "left", False, 1)

    def film(meanwhile):
        def play():
            meanwhile()
            return time.time(), 1.0
        return job._film("x", window.surface.handle, (640, 360), "wide", record.layout("wide", None), play)

    def signs_in():
        window.go("/login")
        until(window.surface.held)
        window.go("/game?taketurn=1")
        until(lambda: not window.surface.held())

    assert film(lambda: None)
    for meanwhile in (signs_in, lambda: (window.press("Details"), until(lambda: window.bar()["open"]), time.sleep(0.1))):
        with pytest.raises(HostError, match="threw this film away"):
            film(meanwhile)


# The bar


def contrast(one: str, two: str) -> float:
    def light(color):
        parts = [int(color[at:at + 2], 16) / 255 for at in (1, 3, 5)]
        return sum(part * weight for part, weight in zip((one / 12.92 if one <= 0.03928 else ((one + 0.055) / 1.055) ** 2.4 for one in parts), (0.2126, 0.7152, 0.0722), strict=True))
    more, less = sorted((light(one), light(two)), reverse=True)
    return (more + 0.05) / (less + 0.05)


def lowest(bar) -> float:
    """Where the last line in sight ends."""
    return max(one["box"][1] + one["box"][3] for one in bar["parts"] if one["shown"] and one["text"] and one["box"][1] < bar["size"][1])


def at_rest(window) -> dict | None:
    """The bar, once it has its height and moves no more. A slow computer takes a moment for that."""
    before = window.bar()
    time.sleep(0.25)
    return before if window.bar() == before and lowest(before) <= before["size"][1] else None


@pytest.mark.parametrize("wide", [320, 768, 1440])
def test_the_bar_fits_and_can_be_read(window, wide):
    window.open()
    part = window.bar()["dpi"] / 96
    window.tell("size", wide=round(wide * part), high=round(700 * part))
    for step in ("closed", "Details", "Clear this site\u2019s data"):
        if step != "closed":
            window.press(step)
            until(lambda: window.bar()["asking" if step.startswith("Clear") else "open"])
        bar = until(lambda: at_rest(window))
        shown = [one for one in bar["parts"] if one["shown"] and one["text"]]
        boxes = [(one["text"], *one["box"]) for one in shown]
        for one in shown:
            x, y, w, h = one["box"]
            assert w >= one["needs"][0] or h >= one["needs"][1], f"{one['text']} is cut off"
            assert h >= one["needs"][1] and x >= 0 and x + w <= bar["size"][0], one
            assert contrast(one["ink"], one["ground"]) >= 4.5 and one["name"], one
        for n, (name, x, y, w, h) in enumerate(boxes):
            for other, a, b, c, d in boxes[n + 1:]:
                assert x + w <= a or a + c <= x or y + h <= b or b + d <= y, f"{name} and {other} overlap"
        _, _, _, high = window.tell("surface")["game"]
        assert high >= 100, "the game stays in sight"
        assert lowest(bar) <= bar["size"][1], "the lowest line has its room"
        assert high + bar["size"][1] == (system.size_of(int(window.surface.handle)) if system.WINDOWS else window.tell("surface")["inside"])[1], "and the bar ends where the window ends"


def test_the_bar_works_by_keyboard_and_says_what_it_is(window):
    window.open()
    details = lambda: next(one for one in window.bar()["parts"] if one["text"] == "Details")  # noqa: E731
    assert details()["role"] == "PushButton" and "Collapsed" in details()["state"]
    window.press("Details")
    until(lambda: window.bar()["open"])
    assert "Expanded" in details()["state"] and details()["focus"]
    tab, escape, space = 0x09, 0x1B, 0x20
    has = lambda: next((one["text"] for one in window.bar()["parts"] if one["focus"]), None)  # noqa: E731
    key(window, tab)
    until(lambda: has() == "Clear this site\u2019s data")
    key(window, space)
    until(lambda: window.bar()["asking"])
    until(lambda: has() == "Cancel"), "the careful answer comes first"
    key(window, escape)
    until(lambda: not window.bar()["asking"])
    assert window.bar()["open"]
    key(window, escape)
    until(lambda: not window.bar()["open"])
    until(lambda: has() == "Details"), "and the focus is back where it was"


def test_in_a_full_screen_the_bar_is_away(window):
    """Our half of it. A browser gives a page the full screen only in the window in front, and a test takes nobody's focus."""
    window.open()
    window.tell("whole", on=True)
    until(lambda: not window.tell("bar")["shown"])
    assert window.surface.foot == 0
    window.tell("whole", on=False)
    until(lambda: window.tell("bar")["shown"] and window.surface.foot > 30)
    assert window.state()["who"] is None


# The program by itself


@contextmanager
def program(home, place=TRIAL, hello=True):
    log = home / "program.log"
    events = []
    one = Helper(place / webview.PROGRAM, log, lambda *said: events.append(said), lambda: None)
    try:
        if hello:
            one.ask("hello", version=VERSION, root=str(home))
        yield SimpleNamespace(ask=one.ask, helper=one, events=events, log=log)
    finally:
        one.close()
        try:
            one.program.wait(12)
        finally:
            one.program.kill()


def test_the_program_keeps_the_rules_by_itself(home, site):
    with program(home) as one:
        with pytest.raises(Refused, match="order"):
            one.ask("surface")
        for wrong in ({"origin": "https://other.example"}, {"url": "http://192.0.2.1/"}, {"mode": "all"}, {"profile": "../x"}):
            with program(home) as another, pytest.raises(Refused, match="address|profile"):
                another.ask("open", 30, **asked(site.url, **wrong))
        one.ask("open", 60, **asked(site.url, mode="field"))
        until(lambda: any(said["how"] == "shown" for event, said in one.events if event == "shows"), 40)  # three browsers were started just now
        page = max(said["page"] for event, said in one.events if event == "shows")
        assert one.ask("look", page=page - 1)["said"] == "gone" and one.ask("look", page=page)["said"] == "ok"
        request = 'taketurn/field/1 {"id":1}'
        for text, more, says in (("hello", {}, "no request"), ("taketurn/field/1 {\n}", {}, "no request"), (request, {"page": page - 1}, "left"), (request, {"within": 0}, "late")):
            time.sleep(0.01)
            assert one.ask("insert", **{"page": page, "within": 800, "session": "root", "frame": "x", "text": text, **more})["said"] == says
    assert one.helper.program.returncode == 0


@pytest.mark.parametrize("data", [b"\x00\x00\x00\x00", b"\xff\xff\xff\x7f", b"\x05\x00\x00\x00hello", b"\x02\x00\x00\x00[]"], ids=["empty", "too long", "no json", "no object"])
def test_the_program_ends_when_it_hears_nonsense(home, data):
    with program(home) as one:
        one.helper.program.stdin.write(data)
        assert one.helper.program.wait(10) == 0


@WINDOWS
def test_a_missing_runtime_says_how_to_go_on(begin, monkeypatch):
    monkeypatch.setenv("TAKETURN_TRIAL_NO_RUNTIME", "1")
    answer = begin().open(ok=False)
    assert "needs Microsoft Edge WebView2" in answer["error"] and "Evergreen" in answer["try"] and "--browser chrome" in answer["try"]


RELEASE = TRIAL.parent / "release"


@pytest.mark.skipif(not (RELEASE / webview.PROGRAM).is_file(), reason="no release build")
def test_the_build_that_we_ship_has_no_way_in(home, site, monkeypatch):
    monkeypatch.setenv("TAKETURN_TRIAL_NO_RUNTIME", "1")
    with program(home, RELEASE, hello=False) as one:
        said = one.ask("hello", version=VERSION, root=str(home))
        assert said["trial"] is False and said["runtime"]
    data = (RELEASE / webview.PROGRAM).read_bytes()
    for word in ("devtools", "pretend", "NO_RUNTIME"):
        assert word.encode("utf-16-le") not in data and word.encode() not in data, word
    assert "devtools".encode("utf-16-le" if system.WINDOWS else "utf-8") in (TRIAL / webview.PROGRAM).read_bytes()

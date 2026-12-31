"""Which browser shows a game, and what the host asks of any of them, on a made-up one. No window opens here."""

import json
import threading
import time

import pytest

from taketurn_host import browsers, cli, field, system
from taketurn_host.browsers import Surface
from taketurn_host.chrome import Chrome
from taketurn_host.project import HostError
from tests.stub_page import ask
from tests.test_commands import say, site  # noqa: F401
from tests.test_engine import WALK
from tools.stage import until

ELSEWHERE = HostError("The game's window went elsewhere.", "sign in there, and then taketurn-host state")


class Made(Surface):
    """A window with nothing in it but what a test says."""

    browser, version, pid, args = "webview", "1.2", 4001, []

    def __init__(self, link, page):
        self.link, self.page, self.why, self.stopped, self.ours, self.looks = link, page, None, 0, True, 0
        self.handle, link.surface = "1", self

    def poll(self):
        return 0 if self.stopped else None

    def stop(self):
        self.stopped += 1

    def held(self):
        return self.why

    failure = held

    def owns(self, port):
        return port > 0 and self.ours

    def turn(self, why):
        self.why = why
        (self.link.hold if why else self.link.go_on)()

    def sight(self):
        self.looks += 1
        if self.why:
            raise OSError
        return 0


class Fake:
    """Opens no window. page: makes the page that asks for the host, or nothing."""

    def __init__(self, page, name="webview", lacks=None):
        self.page, self.name, self.lacks, self.opened, self.signed = page, name, lacks, [], []

    def missing(self):
        return self.lacks

    def open(self, link, url, *more):
        self.opened.append(Made(link, None))
        threading.Timer(0.1, lambda: setattr(self.opened[-1], "page", self.page())).start()
        return self.opened[-1]

    def sign_in(self, link, url, *more):
        self.signed.append(Made(link, None))
        link.surface = None
        return self.signed[-1]


@pytest.fixture
def fake(open_page, monkeypatch):
    made = {"webview": Fake(open_page), "chrome": Fake(open_page, "chrome")}
    monkeypatch.setattr(browsers, "named", made.__getitem__)
    return made


# The choice


@pytest.fixture(autouse=True)
def the_rule_that_most_systems_have(monkeypatch):
    """Whatever computer these tests run on. And none of them downloads a window."""
    monkeypatch.setattr(system, "OWN", False)
    monkeypatch.setattr(cli, "get_window", lambda file: None)


def test_a_mac_plays_in_our_own_window_because_nothing_else_works_there(tmp_path, monkeypatch):
    monkeypatch.setattr(system, "OWN", True)
    assert browsers.pick(tmp_path).name == "webview"
    monkeypatch.setattr(system, "find_chrome", lambda: "/Applications/Google Chrome.app")
    said = Chrome().missing().answer
    assert "own window" in said["error"] and said["try"] == "taketurn-host browser webview"


def test_what_a_command_asks_for_goes_before_the_choice_and_that_before_auto(tmp_path):
    assert browsers.chosen(tmp_path) == "auto" and browsers.pick(tmp_path).name == "chrome", "no system is accepted yet"
    browsers.choose(tmp_path, "webview")
    assert browsers.pick(tmp_path).name == "webview" and browsers.pick(tmp_path, "chrome").name == "chrome"
    assert browsers.pick(tmp_path, "auto").name == "chrome", "auto is an answer too"
    browsers.choose(tmp_path, "auto")
    assert browsers.pick(tmp_path).name == "chrome"


def test_auto_opens_our_own_window_only_on_a_system_that_a_person_accepted(tmp_path, monkeypatch):
    assert browsers.QUALIFIED == frozenset()
    monkeypatch.setattr(browsers, "QUALIFIED", frozenset({"x11"}))
    for name, opens in (("x11", "webview"), ("wayland", "chrome"), ("windows", "chrome")):
        monkeypatch.setattr(system, "name", lambda name=name: name)
        assert browsers.pick(tmp_path).name == opens


def test_a_choice_keeps_what_else_is_in_the_settings_and_a_broken_file_is_no_choice(tmp_path):
    (tmp_path / "settings.json").write_text('{"other": 1, "browser": "netscape"}')
    assert browsers.chosen(tmp_path) == "auto"
    browsers.choose(tmp_path, "chrome")
    assert json.loads((tmp_path / "settings.json").read_text()) == {"other": 1, "browser": "chrome"}
    (tmp_path / "settings.json").write_text("{")
    assert browsers.chosen(tmp_path) == "auto"
    with pytest.raises(HostError, match='no browser called "netscape"'):
        browsers.pick(tmp_path, "netscape")


def test_the_command_says_what_opens_and_what_is_missing(host, fake, say):  # noqa: F811
    assert say("browser") == (0, "Web games open in Google Chrome, because auto picks that here.\nTakeTurn's own window: ready\nGoogle Chrome: ready\n")
    fake["webview"].lacks = HostError("It is not here.", "get it")
    assert say("browser", "webview") == (
        0, "Web games open in TakeTurn's own window.\nTakeTurn's own window: It is not here. To get it: get it\nGoogle Chrome: ready\n")


def test_what_is_missing_is_said_and_no_other_browser_opens(host, fake, say, site):  # noqa: F811
    fake["webview"].lacks = HostError("It is not here.", "get it")
    assert say("open", site, "--browser", "webview") == (1, "It is not here.\nTry: get it\n")
    assert not fake["chrome"].opened and not fake["webview"].opened


def test_chrome_says_that_it_is_missing(monkeypatch):
    monkeypatch.setattr(system, "find_chrome", lambda: None)
    assert "Google Chrome" in Chrome().missing().answer["error"]


def test_chrome_starts_muted_unless_the_player_asks_for_sound(host, monkeypatch, tmp_path):
    started = []
    monkeypatch.setattr(system, "find_chrome", lambda: "chrome")
    monkeypatch.setattr(system, "start", lambda command, log: started.append(command))
    link = host.host._use(host.folder)
    for link.sound in (False, True):
        Chrome().open(link, "http://localhost:5173")
    assert ["--mute-audio" in command for command in started] == [True, False]


# One window, from open to its end


@pytest.fixture
def shown(host, fake, site):  # noqa: F811
    """A game in a window that we know, and that window."""
    answer = host.run("open", url=site, browser="webview")
    assert answer["ok"], answer
    assert answer["data"]["browser"] == {"name": "webview", "version": "1.2"}
    return fake["webview"].opened[-1]


def test_the_window_that_we_know_is_the_one_even_when_another_has_the_games_title(host, fake, site, windows):  # noqa: F811
    windows["2"] = "Stub"
    assert host.run("open", url=site, browser="webview")["ok"]
    assert host.link.game.page.handle == "1"


def test_a_second_open_closes_the_first_window_and_so_does_the_end(host, fake, shown, site):  # noqa: F811
    assert host.run("open", url=site, browser="chrome")["ok"]
    assert shown.stopped == 1 and len(fake["chrome"].opened) == 1
    host.stop()
    assert fake["chrome"].opened[0].stopped == 1


def test_while_the_window_shows_something_else_nobody_plays_or_looks(host, shown, say):  # noqa: F811
    calls = len(shown.page.calls)
    shown.turn(ELSEWHERE)
    for command in (("do", "strike"), ("state",), ("state", "--picture")):
        code, words = say(*command)
        assert code == 1
        assert command[-1] == "--picture" or words == "The game's window went elsewhere.\nTry: sign in there, and then taketurn-host state\n"
    assert len(shown.page.calls) == calls, "the page heard nothing"
    shown.turn(None)
    until(lambda: host.link.game)
    asked = shown.page.calls[calls:]
    assert asked[0] == "taketurn.readiness" and "describe" in asked, "the page has to say again what it is"
    assert say("do", "strike")[0] == 0


def test_a_script_lets_go_when_the_window_goes_elsewhere_and_goes_on_after(host, shown, folder, say):  # noqa: F811
    (folder / "taketurn").mkdir()
    (folder / "taketurn" / "script.py").write_text(WALK, encoding="utf-8")
    running = threading.Thread(target=host.run, args=("run",))
    running.start()
    until(lambda: host.host.engine.fight and host.host.engine.fight.state)
    fight = host.host.engine.fight
    shown.turn(ELSEWHERE)
    until(lambda: fight.lost_at is not None)
    time.sleep(0.1)
    calls = len(shown.page.calls)
    time.sleep(0.3)
    assert len(shown.page.calls) == calls and host.host.engine.fight is fight, "it waits, and sends nothing"
    shown.turn(None)
    until(lambda: fight.lost_at is None)
    host.run("stop")
    running.join(10)


def test_a_page_outside_our_window_is_not_the_game(host, shown):
    shown.ours = False
    status, body, _ = ask(host.host.port, "another", origin="http://localhost:5173", title="Stub")
    assert (status, body) == (503, {"idle": True}), "it goes on to the next port, where its own host may be"
    assert "another" not in host.link.pages


def test_a_window_for_signing_in_closes_the_game_and_goes_with_the_host(host, fake, shown, site, say):  # noqa: F811
    code, words = say("open", site, "--sign-in", "--browser", "webview")
    assert code == 0 and "Sign in there yourself" in words
    assert shown.stopped == 1 and not host.link.surface
    host.stop()
    assert fake["webview"].signed[0].stopped == 1


@pytest.mark.parametrize(("address", "site_of"), [
    ("https://Games.Example:443/a?b=1", "https://games.example"), ("http://localhost:80", "http://localhost"),
    ("https://games.example:444", "https://games.example:444"), ("https://me:secret@games.example/", "https://games.example"),
    ("https://m\u00fcnchen.example/", "https://xn--mnchen-3ya.example"), ("about:blank", ""), ("file:///c:/x", "")])
def test_a_site_has_one_form(address, site_of):
    assert field.origin(address) == site_of

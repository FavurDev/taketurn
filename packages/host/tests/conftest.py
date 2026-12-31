import os
import shutil
import tempfile
import time
from pathlib import Path

import pytest
import taketurn.window.adapters as adapters
from taketurn.window.adapters.base import BoundsPair
from taketurn.window.adapters.fake import FakeWindowAdapter
from taketurn.window.models import Bounds, CoordinateSpace, Size, WindowInfo

import taketurn_host.host
import taketurn_host.link
from taketurn_host import agents, system
from taketurn_host.cli import main
from taketurn_host.project import Waits
from tests.parts import pytest_addoption, pytest_collection_modifyitems  # noqa: F401  pytest finds them here
from tests.steady import exact
from tests.stub_page import StubPage
from tools.stage import Running

# Ports of our own. Two test runs at the same time would share the real ten, and a page of one would plug into the other.
PORTS = range(first := 40000 + os.getpid() // 4 % 780 * 10, first + 10)
# `ask` is only waited for in full when no game comes. On a runner with two processors a game can take more than a second
QUICK = Waits(register=0.6, window=0.4, ask=4, start=5, back=1.5, late=0.6, call=1, idle=0.4, left=1, join=1)


def pytest_itemcollected(item):
    """Each test gets three more tries, for a PC that is slow for a while: nearly all of them wait for a program, a page or a key."""
    item.add_marker(pytest.mark.flaky(reruns=3))


@pytest.hookimpl(wrapper=True)
def pytest_pyfunc_call(pyfuncitem):
    """A test marked `exact` measures time. When it fails on a PC that kept none, that says nothing about the host: tests/steady.py."""
    if not pyfuncitem.get_closest_marker("exact"):
        return (yield)
    with exact():
        return (yield)


@pytest.fixture(autouse=True)
def never_the_real_host(tmp_path, monkeypatch):
    """A test that asks for no host may still run a command, and that must not reach the user's own one."""
    monkeypatch.setenv("TAKETURN_HOST_DATA", str(tmp_path / "none"))
    monkeypatch.setattr(agents, "vault", lambda: pytest.fail("a test wants the real keychain"))
    monkeypatch.delenv("TAKETURN_PORT", raising=False)  # a host in this process sets it, and the next test would share its port
    yield
    if (tmp_path / "none" / "host.json").is_file():  # it would keep one of the ten real ports for good
        main(["shutdown"])
        pytest.fail("this test started a host on the real ports")


@pytest.fixture
def home(tmp_path, monkeypatch):
    """The host's data folder, never the user's real one."""
    folder = tmp_path / "home"
    folder.mkdir()
    monkeypatch.setenv("TAKETURN_HOST_DATA", str(folder))
    yield folder
    for profile in folder.glob("*/chrome"):  # large, and of no use after the test
        shutil.rmtree(profile, ignore_errors=True)


@pytest.fixture
def short_home(monkeypatch):
    """The host's data folder, with a path as short as a player's. The one of pytest is too long for a browser on Windows."""
    folder = Path(tempfile.mkdtemp(prefix="tt-"))
    monkeypatch.setenv("TAKETURN_HOST_DATA", str(folder))
    yield folder
    for _ in range(20):  # a browser that closes holds its files for a moment
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            break
        time.sleep(0.1)


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """A project folder, and the one we are in."""
    made = (tmp_path / "game").resolve()
    made.mkdir()
    (made / "taketurn.json").write_text('{"name": "Stub"}')
    monkeypatch.chdir(made)
    return made


@pytest.fixture
def windows(monkeypatch):
    """The windows on a make-believe screen: a title for each handle. Add to it, or take away."""
    titles = {"1": "Stub"}

    class Screen(FakeWindowAdapter):
        def enumerate_windows(self, selector=None):
            for handle in list(self._windows):
                self.remove_window(handle)
            place = [Bounds(x=0, y=0, width=1, height=1, space=space)
                     for space in (CoordinateSpace.CLIENT, CoordinateSpace.SCREEN)]
            for handle, title in titles.items():
                self.add_window(WindowInfo(
                    handle=handle, process_id=4000 + int(handle), process_name=None, title=title,
                    client_size=Size(width=1, height=1), is_visible=True, is_minimized=False), BoundsPair(*place))
            return super().enumerate_windows(selector)

    monkeypatch.setattr(system, "OWN", False)  # a Mac has only our own window. The rest of the host is the same there, so it is tested on this screen too
    monkeypatch.setattr(adapters, "select_adapter", lambda *a, **k: Screen)
    monkeypatch.setattr(taketurn_host.link, "program_name", lambda pid: "chrome.exe")
    monkeypatch.setattr(taketurn_host.host, "PORTS", PORTS)
    return titles


@pytest.fixture
def start(home, folder):
    running = []

    def start(waits=QUICK):
        running.append(Running(home, folder, waits))
        running[-1].link  # noqa: B018  ready for a page before any command
        return running[-1]

    yield start
    for host in running:
        host.stop()


@pytest.fixture
def host(start, windows):
    return start()


@pytest.fixture
def open_page(host):
    pages, over = [], []

    def open_page(**options):
        if over:  # a test that failed left a timer behind. Its page would plug into the host of the next test
            return None
        pages.append(StubPage(host.host.port, **options))
        return pages[-1]

    yield open_page
    over.append(True)
    for page in pages:
        page.close()


@pytest.fixture
def program_file():
    """Make a file that counts as a program. On Windows its name says so, and elsewhere its rights do."""
    def program_file(file):
        file.touch()
        file.chmod(0o755)
        return file

    return program_file

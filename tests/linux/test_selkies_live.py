"""Live tests on a real Selkies Wayland desktop of 1920x1080.

They run inside the Selkies container, as the desktop's own user, and are skipped anywhere else:

    docker exec -u abc tt-wayland bash -lc "cd /workspace && poetry run pytest -m selkies"

Nothing is faked here. A program with a window writes down what it receives, and that log is
compared with what TakeTurn says that it delivered.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

import taketurn
from taketurn.errors import (
    CapabilityUnavailableError,
    InputDeliveryUncertainError,
    InputRejectedError,
    ObservationError,
    SeatBusyError,
    TakeTurnError,
    WindowNotFoundError,
    WindowOwnershipError,
)
from taketurn.window.adapters.base import KeyAction, PointerAction, ScreenPoint
from taketurn.window.adapters.selkies_wayland import desktop_has_labwc
from taketurn.window.detect import detect_backend, run_doctor

pytestmark = [
    pytest.mark.selkies,
    pytest.mark.skipif(
        not sys.platform.startswith("linux") or detect_backend() != "selkies-wayland",
        reason=(
            "ENVIRONMENT_LIMITED:display - no Selkies Wayland desktop here "
            "(requires the tt-wayland container)"
        ),
    ),
]

HERE = Path(__file__).parent / "selkies"
APP = HERE / "app.py"
DRIVER = HERE / "driver.py"
RED, BLUE, GREEN = "#b02020", "#2040b0", "#208040"
MIDDLE = {"x": 960, "y": 540}
HAS_LABWC = desktop_has_labwc()  # False from Selkies 2.3 on


def rgb(colour: str) -> tuple[int, int, int]:
    return int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)


def log_of(path: Path, kind: str | None = None) -> list[dict[str, object]]:
    if not path.exists():
        return []
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return [line for line in lines if kind is None or line["kind"] == kind]


def typed(path: Path) -> str:
    return "".join(str(line["char"]) for line in log_of(path, "key"))


def until(ready: Callable[[], bool], timeout_s: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if ready():
            return True
        time.sleep(0.02)
    return ready()


def main_colour(path: Path) -> tuple[int, int, int]:
    from PIL import Image

    with Image.open(path) as image:
        assert image.size == (1920, 1080)
        small = image.convert("RGB").resize((96, 54), Image.Resampling.NEAREST)
        return Counter(small.get_flattened_data()).most_common(1)[0][0]


def pixel(path: Path, x: int, y: int) -> tuple[int, int, int]:
    from PIL import Image

    with Image.open(path) as image:
        found = image.convert("RGB").getpixel((x, y))
    assert isinstance(found, tuple)
    return found  # type: ignore[return-value]


def still_there(*pids: int) -> list[int]:
    from taketurn.window.adapters.selkies_desktop import read_process_start

    return [pid for pid in pids if read_process_start(pid) is not None]


class Desk:
    """One TakeTurn instance with a private storage folder, and the programs it started."""

    def __init__(self, folder: Path, **options: object) -> None:
        self.folder = folder
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.storage = folder / "storage"
        self.storage.mkdir(mode=0o700)
        self.turn = taketurn.TakeTurn(self.storage, **options)  # type: ignore[arg-type]

    def start(self, name: str, colour: str, *flags: str) -> tuple[taketurn.LaunchedApp, Path]:
        log = self.folder / f"{name}.jsonl"
        launched = self.turn.window.launch(
            [sys.executable, str(APP), name, colour, str(log), *flags]
        )
        assert until(lambda: bool(log_of(log, "start")))
        return launched, log

    def start_shown(self, name: str, colour: str) -> tuple[taketurn.LaunchedApp, Path]:
        """Start a program and wait until it has painted its window.

        A program that is still opening takes the front and the focus. The next click on another
        window is then refused, as it should be.
        """
        launched, log = self.start(name, colour)
        assert until(lambda: main_colour(self.shot(launched)) == rgb(colour))
        return launched, log

    def shot(self, launched: taketurn.LaunchedApp) -> Path:
        seen = self.turn._sessions.execute(launched.session_id, "observe", {"image_ref": "<auto>"})
        return self.storage / str(seen["image_ref"])

    def do(self, launched: taketurn.LaunchedApp, op: str, **payload: object) -> dict[str, object]:
        return dict(self.turn._sessions.execute(launched.session_id, op, payload))

    def click_once_open(self, launched: taketurn.LaunchedApp, x: int, y: int) -> None:
        """Click on a window that is still opening.

        The desktop may take the focus away once more while it opens the window. TakeTurn then
        presses no button and says so, and the click is made again.
        """
        deadline = time.monotonic() + 20
        while True:
            try:
                self.do(launched, "click", x=x, y=y)
                return
            except InputDeliveryUncertainError as exc:
                if "no button was pressed" not in exc.reason or time.monotonic() > deadline:
                    raise


@pytest.fixture
def desk(tmp_path: Path) -> Iterator[Desk]:
    one = Desk(tmp_path / "desk")
    try:
        yield one
    finally:
        report = one.turn.shutdown()
        assert not report.failures, report.failures


def x_link():  # type: ignore[no-untyped-def]
    from taketurn.window.adapters.selkies_desktop import find_desktop
    from taketurn.window.adapters.selkies_x11 import XConnection

    return XConnection(find_desktop().display)


# --- one application ----------------------------------------------------------------------------


def test_an_application_shows_and_records_exactly_what_it_was_sent(desk: Desk) -> None:
    app, log = desk.start("solo", RED)
    assert until(lambda: main_colour(desk.shot(app)) == rgb(RED)), "it never painted its window"
    before = desk.shot(app)
    assert pixel(before, 960, 540) == (0, 0, 0)

    text = 'Hello, World 42! (a+b) "q" #x'
    result = desk.do(app, "type_text", text=text)
    assert result["delivery"]["status"] == "delivered"  # type: ignore[index]
    assert result["delivery"]["evidence"] == "event_record"  # type: ignore[index]
    assert result["delivery"]["recipient_pid"] == app.window_process_id  # type: ignore[index]
    desk.do(app, "click", **MIDDLE)
    assert until(lambda: bool(log_of(log, "click")))

    assert typed(log) == text
    click = log_of(log, "click")[0]
    assert (click["x"], click["y"], click["button"]) == (960, 540, 1)
    assert until(lambda: pixel(desk.shot(app), 960, 540) == (255, 255, 255))
    after = desk.shot(app)
    assert after.read_bytes() != before.read_bytes()
    assert stat.S_IMODE(log.stat().st_mode) == 0o600


def test_keys_buttons_and_the_wheel_work_as_told(desk: Desk) -> None:
    app, log = desk.start("verbs", GREEN)
    desk.do(app, "key_down", key="shift")
    desk.do(app, "key_press", key="a")
    desk.do(app, "key_up", key="shift")
    desk.do(app, "hotkey", keys=["ctrl", "b"])
    desk.do(app, "key_press", key="enter")
    desk.do(app, "scroll", x=300, y=300, delta=-3)
    desk.do(app, "drag", start_x=100, start_y=300, end_x=400, end_y=420)
    desk.do(app, "double_click", x=200, y=300, button="right")
    assert until(lambda: len(log_of(log, "click")) >= 3 and len(log_of(log, "wheel")) >= 3)
    names = [line["keysym"] for line in log_of(log, "key")]
    assert names == ["Shift_L", "A", "Control_L", "b", "Return"]
    assert [line["button"] for line in log_of(log, "click")] == [1, 3, 3]
    assert len(log_of(log, "wheel")) == 3
    assert not x_link().pressed_keys()


# --- two applications at the same time ----------------------------------------------------------


def test_two_sessions_work_side_by_side_without_a_single_stray_key(tmp_path: Path) -> None:
    rounds = 6
    colours = {"left": RED, "right": BLUE}
    drivers: dict[str, subprocess.Popen[bytes]] = {}
    for name, colour in colours.items():
        folder = tmp_path / name
        folder.mkdir(mode=0o700)
        out = (folder / "output.txt").open("wb")
        drivers[name] = subprocess.Popen(
            [sys.executable, str(DRIVER), name, colour, str(folder), str(rounds)],
            stdout=out,
            stderr=subprocess.STDOUT,
        )
        out.close()
    try:
        assert until(lambda: all((tmp_path / n / "ready").exists() for n in colours), 60.0)
        (tmp_path / "go").touch()
        for name, process in drivers.items():
            assert process.wait(120) == 0, (tmp_path / name / "output.txt").read_text()
    finally:
        for process in drivers.values():
            if process.poll() is None:
                process.kill()
                process.wait()

    reports = {n: json.loads((tmp_path / n / "report.json").read_text()) for n in colours}
    left, right = reports["left"], reports["right"]
    assert left["pid"] != right["pid"] and left["app_pid"] != right["app_pid"]
    # Both were alive over the same stretch of time, and took turns within it.
    assert max(left["started"], right["started"]) < min(left["ended"], right["ended"])
    spans = {n: (r["rounds"][0]["began"], r["rounds"][-1]["ended"]) for n, r in reports.items()}
    assert max(s[0] for s in spans.values()) < min(s[1] for s in spans.values())

    sys.path.insert(0, str(HERE))
    try:
        from driver import words  # type: ignore[import-not-found]
    finally:
        sys.path.remove(str(HERE))
    typed_at: list[tuple[float, str]] = []
    for name, report in reports.items():
        log = tmp_path / name / "keys.jsonl"
        assert [r["status"] for r in report["rounds"]] == ["completed"] * rounds, report
        wanted = "".join(word + word.swapcase() for word in words(name, rounds))
        got = [line for line in log_of(log, "key") if line["char"]]
        assert "".join(str(line["char"]) for line in got) == wanted
        assert len(log_of(log, "click")) == rounds
        assert len(log_of(log, "tick")) > 0
        for one in report["rounds"]:
            assert len(one["deliveries"]) == 3
            for delivery in one["deliveries"]:
                assert delivery["evidence"] == "event_record"
                assert delivery["recipient_pid"] == report["app_pid"]
            for shot in one["shots"]:
                assert main_colour(Path(shot)) == rgb(colours[name])
        assert report["left"] == []
        assert still_there(*report["members"]) == []
        for folder in (tmp_path / name, tmp_path / name / "storage"):
            assert stat.S_IMODE(folder.stat().st_mode) == 0o700
        typed_at += [(float(str(line["t"])), name) for line in got]

    # A sequence is never cut in two: 24 characters of one session, then maybe the other's.
    order = [name for _when, name in sorted(typed_at)]
    runs = [order[i : i + 24] for i in range(0, len(order), 24)]
    assert all(len(set(run)) == 1 for run in runs)
    assert len({run[0] for run in runs[: rounds + 1]}) == 2, "one session had to wait for the other"


# --- what must not happen -----------------------------------------------------------------------


def test_a_window_that_was_replaced_gets_nothing(desk: Desk) -> None:
    app, _log = desk.start("victim", RED)
    other, other_log = desk.start("bystander", BLUE)
    adapter = desk.turn._sessions.target_of(app.session_id)._adapter  # type: ignore[attr-defined]
    ours = adapter.enumerate_windows()
    mine = next(w.handle for w in ours if w.process_id == app.window_process_id)
    theirs = next(w.handle for w in ours if w.process_id == other.window_process_id)
    # The other window under the first one's identity, as if the desktop had used the id again.
    forged = "-".join([theirs.split("-")[0], *mine.split("-")[1:]])
    with pytest.raises(WindowOwnershipError):
        adapter.send_key(forged, "x", KeyAction.PRESS)
    with pytest.raises(WindowOwnershipError):
        adapter.capture_client_area(forged)

    app.app.close()
    with pytest.raises(WindowNotFoundError):
        desk.do(app, "type_text", text="nobody")
    with pytest.raises(WindowNotFoundError):
        desk.do(app, "observe", image_ref="<auto>")
    assert log_of(other_log, "key") == []


def test_focus_stolen_at_the_last_moment_is_reported_as_misdelivered(desk: Desk) -> None:
    app, log = desk.start("target", RED)
    thief, thief_log = desk.start("thief", BLUE)
    adapter = desk.turn._sessions.target_of(app.session_id)._adapter  # type: ignore[attr-defined]
    desktop = adapter._desktop
    thief_id = int(
        next(
            w.handle for w in adapter.enumerate_windows() if w.process_id == thief.window_process_id
        ).split("-")[0],
        16,
    )
    link = x_link()
    real = desktop._key_down

    def steal_first(*args: object) -> None:
        link.activate(thief_id)
        assert until(lambda: link.input_focus() == thief_id or link.active_window() == thief_id)
        time.sleep(0.1)
        real(*args)

    desktop._key_down = steal_first
    try:
        with pytest.raises(InputDeliveryUncertainError) as caught:
            desk.do(app, "key_press", key="x")
    finally:
        desktop._key_down = real
        link.close()
    assert caught.value.status == "misdelivered"
    assert caught.value.envelope()["delivery"] == "misdelivered"
    assert typed(log) == ""
    assert until(lambda: typed(thief_log) == "x"), "the report was true: the other program got it"

    # The session is not broken. The next action brings its own window back to the front.
    desk.do(app, "key_press", key="y")
    assert until(lambda: typed(log) == "y")
    assert typed(thief_log) == "x"


def test_a_dialog_of_the_same_program_is_another_window(desk: Desk) -> None:
    app, log = desk.start("parent", RED)
    adapter = desk.turn._sessions.target_of(app.session_id)._adapter  # type: ignore[attr-defined]
    desk.do(app, "key_press", key="F5")

    def dialogs() -> list[object]:
        return [w for w in adapter.enumerate_windows() if "dialog-of-parent" in (w.title or "")]

    assert until(lambda: len(dialogs()) == 1 and bool(log_of(log, "dialog")))
    with pytest.raises(InputRejectedError, match="another window of the same program"):
        desk.do(app, "click", **MIDDLE)
    with pytest.raises(ObservationError, match="another window of the same program"):
        desk.do(app, "observe", image_ref="<auto>")
    assert log_of(log, "click") == [] and log_of(log, "dialog_click") == []

    dialog = desk.turn.window.attach_window(
        title_contains="dialog-of-parent", assume_ownership=True
    )
    desk.turn.window.click(dialog, at={"x": 30, "y": 40})
    assert until(lambda: len(log_of(log, "dialog_click")) == 1)
    assert log_of(log, "click") == []


def test_a_broken_off_drag_leaves_nothing_down_and_nobody_waiting(tmp_path: Path) -> None:
    one, two = Desk(tmp_path / "one"), Desk(tmp_path / "two")
    try:
        other, other_log = two.start("next", BLUE)
        app, log = one.start("dragged", RED)
        with pytest.raises(InputDeliveryUncertainError) as caught:
            one.do(app, "drag", start_x=300, start_y=300, end_x=5000, end_y=300)
        assert caught.value.status == "partial"
        assert until(lambda: len(log_of(log, "up")) == 1), "the button was let go"
        assert not x_link().pointer()[3] & 0x100
        two.do(other, "key_press", key="z")
        assert until(lambda: typed(other_log) == "z")
    finally:
        one.turn.shutdown()
        two.turn.shutdown()


def test_a_release_goes_to_where_the_press_went(desk: Desk) -> None:
    other, other_log = desk.start("visitor", BLUE)
    app, log = desk.start("holder", RED)
    desk.do(app, "key_down", key="k")
    adapter = desk.turn._sessions.target_of(app.session_id)._adapter  # type: ignore[attr-defined]
    visitor = next(
        w.handle for w in adapter.enumerate_windows() if w.process_id == other.window_process_id
    )
    link = x_link()
    link.activate(int(visitor.split("-")[0], 16))  # as when a program asks for attention
    time.sleep(0.3)
    desk.do(app, "key_up", key="k")
    assert until(lambda: any(line["keysym"] == "k" for line in log_of(log, "keyup")))
    assert log_of(other_log, "keyup") == []
    assert not link.pressed_keys()
    link.close()

    desk.do(app, "pointer_down", x=100, y=300)
    desk.do(app, "pointer_up", x=600, y=500)
    assert until(lambda: bool(log_of(log, "up")))
    assert (log_of(log, "up")[-1]["x"], log_of(log, "up")[-1]["y"]) == (600, 500)
    desk.do(app, "pointer_down", x=300, y=300)
    desk.do(app, "pointer_up")
    assert until(lambda: len(log_of(log, "up")) == 2)
    assert (log_of(log, "up")[-1]["x"], log_of(log, "up")[-1]["y"]) == (300, 300)


def test_a_focus_that_the_desktop_gave_only_halfway_is_finished(desk: Desk) -> None:
    # A busy desktop can end up like this right after a program has opened its window.
    app, log = desk.start("halfway", RED)
    desk.do(app, "key_press", key="a")
    link = x_link()
    link.set_input_focus(1)  # the X server gives the keys to nobody in particular
    assert until(lambda: link.input_focus() == 1)
    link.close()
    desk.do(app, "key_press", key="b")
    assert until(lambda: typed(log) == "ab")


def test_closed_sessions_leave_no_connection_behind(desk: Desk) -> None:
    desk.start("kept", RED)

    def sockets() -> int:
        names = [os.readlink(f"/proc/self/fd/{fd}") for fd in open_files()]
        return sum(name.startswith("socket:") for name in names)

    before = sockets()
    for _ in range(10):
        session = desk.turn.window.attach_window(
            title_contains="taketurn-fixture-kept", assume_ownership=True
        )
        desk.turn.window.key(session, "a")
        desk.turn.window.close(session)
    assert until(lambda: sockets() <= before + 1), (before, sockets())


def open_files() -> list[str]:
    found = []
    for fd in os.listdir("/proc/self/fd"):
        with contextlib.suppress(OSError):
            os.readlink(f"/proc/self/fd/{fd}")
            found.append(fd)
    return found


def test_a_covered_window_is_neither_photographed_nor_clicked(desk: Desk, tmp_path: Path) -> None:
    app, log = desk.start("below", RED)
    cover = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import tkinter as tk; r=tk.Tk(); r.overrideredirect(True); "
            "r.geometry('400x300+800+400'); r.configure(bg='#ffff00'); r.lift(); r.mainloop()",
        ],
        env={**os.environ, "DISPLAY": x_link().display},
    )
    try:
        link = x_link()

        def covered() -> bool:
            top = (link.describe(one) for one in link.tree(link.root)[1])
            return any(w and w.pid == cover.pid and w.viewable and w.width == 400 for w in top)

        assert until(covered)
        with pytest.raises(InputRejectedError, match="lies on top"):
            desk.do(app, "click", **MIDDLE)
        with pytest.raises(ObservationError, match="covered"):
            desk.shot(app)
        assert log_of(log, "click") == []
        desk.do(app, "click", x=100, y=600)  # this point is free
        assert until(lambda: len(log_of(log, "click")) == 1)
    finally:
        cover.kill()
        cover.wait()
    assert until(lambda: not covered())
    link.close()
    assert main_colour(desk.shot(app)) == rgb(RED)


def test_a_click_right_after_the_start_never_reaches_the_window_below(desk: Desk) -> None:
    # A new window is enlarged to the whole desktop. For a fifth of a second only its middle is
    # really there, and the edges still belong to the window below.
    _below, below_log = desk.start("lowest", BLUE)
    desk.start("middle", GREEN)
    for number in range(4):
        app = desk.turn.window.launch(
            [sys.executable, str(APP), "new", RED, str(desk.folder / f"new-{number}.jsonl")]
        )
        desk.click_once_open(app, x=100, y=600)
        desk.click_once_open(app, x=1800, y=100)
        log = desk.folder / f"new-{number}.jsonl"
        assert until(lambda log=log: len(log_of(log, "click")) == 2)  # type: ignore[misc]
        app.close()
    assert log_of(below_log, "click") == []


def test_an_unknown_character_is_refused_before_anything_is_typed(desk: Desk) -> None:
    app, log = desk.start("strict", GREEN)
    with pytest.raises(InputRejectedError):
        desk.do(app, "type_text", text="abc\u6f22")
    desk.do(app, "type_text", text="ok")
    assert until(lambda: typed(log) == "ok")


def test_a_window_that_comes_back_to_the_front_gets_its_clicks(desk: Desk) -> None:
    # Selkies 2.3 raises a window on the screen only. The X server goes on giving the clicks to the
    # window that was opened last, until TakeTurn tells it the order.
    colours = {"a": RED, "b": BLUE, "c": GREEN}
    apps = [desk.start_shown(name, colour) for name, colour in colours.items()]
    for turn in (0, 1, 2, 1, 0, 2, 0):
        app, log = apps[turn]
        before = [len(log_of(one, "click")) for _app, one in apps]
        desk.do(app, "click", x=300, y=300)
        assert until(lambda log=log, had=before[turn]: len(log_of(log, "click")) == had + 1)  # type: ignore[misc]
        before[turn] += 1
        assert [len(log_of(one, "click")) for _app, one in apps] == before


def test_a_picture_is_whole_also_when_the_pointer_or_another_picture_is_in_it(desk: Desk) -> None:
    app, _log = desk.start("still", RED)
    assert until(lambda: main_colour(desk.shot(app)) == rgb(RED))
    desk.do(app, "move", x=1500, y=900)
    from PIL import Image

    with Image.open(desk.shot(app)) as image:
        around = image.convert("RGB").crop((1430, 830, 1570, 970))
    assert set(around.get_flattened_data()) == {rgb(RED)}, "the pointer is no part of the window"

    moving, _log = desk.start("moving", BLUE, "--film")
    # Selkies 2.3 paints about twice a second when nobody looks. A picture is refused there when the
    # X server's copies miss that moment for two seconds. So a few refusals are right, and a wrong
    # picture never is.
    refusals = 0 if HAS_LABWC else 5
    good = 0
    while good < 3:
        try:
            picture = desk.shot(moving)
        except ObservationError:
            assert refusals, "too many pictures of a moving window were refused"
            refusals -= 1
            continue
        red, green, blue = pixel(picture, 1500, 300)
        assert red == green == blue and 60 <= red < 200
        good += 1
    assert main_colour(desk.shot(app)) == rgb(RED)


def test_an_open_menu_is_in_the_picture_and_takes_a_click(desk: Desk) -> None:
    app, log = desk.start("menu", RED)
    desk.do(app, "key_press", key="f6")
    assert until(lambda: pixel(desk.shot(app), 606, 606) == (0, 255, 0))
    assert pixel(desk.shot(app), 100, 300) == rgb(RED)
    assert log_of(log, "menu_closed") == [], "looking at a menu does not close it"
    (first,) = log_of(log, "menu")
    desk.do(app, "click", x=first["x"], y=first["y"])
    assert until(lambda: [line["number"] for line in log_of(log, "choice")] == [0])
    assert log_of(log, "click") == []


def test_two_windows_that_look_the_same_are_told_apart(desk: Desk, tmp_path: Path) -> None:
    twins = []
    for number in range(2):
        folder = tmp_path / str(number)
        folder.mkdir()
        log = folder / "twin.jsonl"
        app = desk.turn.window.launch([sys.executable, str(APP), "twin", BLUE, str(log)])
        assert until(lambda app=app: main_colour(desk.shot(app)) == rgb(BLUE))  # type: ignore[misc]
        twins.append((app, log))
    wanted = [0, 0]
    for turn in (0, 1, 1, 0):
        desk.do(twins[turn][0], "click", x=300, y=300)
        wanted[turn] += 1
        assert until(lambda: [len(log_of(log, "click")) for _app, log in twins] == wanted)


def test_only_the_left_button_can_be_held_on_a_desktop_without_a_virtual_pointer(
    desk: Desk,
) -> None:
    app, log = desk.start("buttons", GREEN)
    desk.do(app, "click", x=300, y=300, button="middle")
    if HAS_LABWC:
        desk.do(app, "drag", start_x=100, start_y=300, end_x=400, end_y=420, button="right")
        assert until(lambda: len(log_of(log, "click")) == 2 and len(log_of(log, "up")) == 2)
        return
    for op, payload in (
        ("pointer_down", {"x": 100, "y": 300}),
        ("drag", {"start_x": 100, "start_y": 300, "end_x": 400, "end_y": 420}),
    ):
        with pytest.raises(CapabilityUnavailableError) as caught:
            desk.do(app, op, button="right", **payload)
        assert caught.value.envelope()["code"] == "TT-090"
    desk.do(app, "pointer_down", x=100, y=300)
    desk.do(app, "pointer_up", x=200, y=300)
    assert until(lambda: len(log_of(log, "up")) == 2)
    assert [line["button"] for line in log_of(log, "click")] == [2, 1]


# --- the shared seat ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("op", "payload"), [("key_down", {"key": "shift"}), ("pointer_down", {"x": 300, "y": 300})]
)
def test_a_held_key_or_button_keeps_others_out_and_a_killed_session_lets_go(
    desk: Desk, tmp_path: Path, op: str, payload: dict[str, object]
) -> None:
    app, log = desk.start("waiting", RED)
    script = (
        "import sys, time, taketurn\n"
        "from pathlib import Path\n"
        "folder = Path(sys.argv[1]); storage = folder / 'storage'; storage.mkdir(mode=0o700)\n"
        "turn = taketurn.TakeTurn(storage)\n"
        "app = turn.window.launch([sys.executable, sys.argv[2], 'holder', '#2040b0',"
        " str(folder / 'keys.jsonl')])\n"
        f"turn._sessions.execute(app.session_id, {op!r}, {payload!r})\n"
        "(folder / 'held').write_text(' '.join(map(str, app.app.members())))\n"
        "time.sleep(120)\n"
    )
    folder = tmp_path / "holder"
    folder.mkdir(mode=0o700)
    holder = subprocess.Popen([sys.executable, "-c", script, str(folder), str(APP)])
    try:
        assert until(lambda: (folder / "held").exists() and bool((folder / "held").read_text()))
        adapter = desk.turn._sessions.target_of(app.session_id)._adapter  # type: ignore[attr-defined]
        adapter._seat._timeout_s = 0.5
        with pytest.raises(SeatBusyError):
            desk.do(app, "key_press", key="a")
        assert typed(log) == ""
        adapter._seat._timeout_s = 30.0
        holder.kill()
        holder.wait()
        desk.do(app, "key_press", key="a")
        assert until(lambda: typed(log) == "a"), "Shift went up when its session died"
        desk.do(app, "click", x=300, y=300)
        assert until(lambda: len(log_of(log, "click")) == 1)
        assert not x_link().pointer()[3] & 0x700, "no button is down any more"
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait()
        with contextlib.suppress(OSError):
            for pid in (folder / "held").read_text().split():
                os.kill(int(pid), 9)


# --- starting and ending programs ---------------------------------------------------------------


def test_closing_ends_the_program_and_every_helper_it_started(desk: Desk) -> None:
    app, _log = desk.start("family", GREEN, "--child", "--ignore-term")
    assert until(lambda: len(app.app.members()) >= 2)
    members = tuple(app.app.members())
    report = app.close(timeout_s=1.0)
    assert report.complete
    assert set(report.ended) >= set(members)
    assert app.process_id in report.killed, "it ignores the request to end, so it is killed"
    assert still_there(*members) == []
    link = x_link()
    try:
        owners = {one.pid for one in map(link.describe, link.client_list()) if one}
    finally:
        link.close()
    assert not owners & set(members)


def test_a_program_without_a_window_is_ended_again(desk: Desk) -> None:
    before = set(os.listdir("/proc"))
    with pytest.raises(WindowNotFoundError):
        desk.turn.window.launch(["sleep", "300"], window_timeout_s=1.0)
    left = [
        pid
        for pid in set(os.listdir("/proc")) - before
        if pid.isdigit()
        and (Path("/proc") / pid / "comm").exists()
        and (Path("/proc") / pid / "comm").read_text().strip() == "sleep"
    ]
    assert left == []


def test_accessibility_settings_reach_a_program_only_when_it_starts(desk: Desk) -> None:
    log = desk.folder / "a11y.jsonl"
    app = desk.turn.window.launch(
        [sys.executable, str(APP), "a11y", GREEN, str(log)], accessibility=True
    )
    settings = dict(
        item.split("=", 1)
        for item in Path(f"/proc/{app.process_id}/environ").read_text().split("\0")
        if "=" in item
    )
    for name, value in taketurn.a11y_env().items():
        assert settings[name] == value


# --- refusals, doctor, recording ----------------------------------------------------------------


def test_the_run_goes_on_after_an_unsupported_request(desk: Desk) -> None:
    app, log = desk.start("recover", BLUE)
    adapter = desk.turn._sessions.target_of(app.session_id)._adapter  # type: ignore[attr-defined]
    with pytest.raises(CapabilityUnavailableError) as caught:
        adapter.require_capability("accessibility_tree")
    answer = caught.value.envelope()
    assert answer["code"] == "TT-090"
    assert "observe" in answer["recovery_hint"]
    # The hint says to take a picture and act on it. Doing just that works.
    assert until(lambda: main_colour(desk.shot(app)) == rgb(BLUE))
    done = desk.do(app, "type_text", text="still working")
    assert done["delivery"]["status"] == "delivered"  # type: ignore[index]
    assert until(lambda: typed(log) == "still working")


def test_the_doctor_reads_the_real_framebuffer() -> None:
    report = run_doctor()
    assert report["ok"], report
    assert report["backend"] == "selkies-wayland"
    frame = report["probes"]["framebuffer"]
    assert (frame["ok"], frame["width"], frame["height"]) == (True, 1920, 1080)
    assert frame["bytes"] == 1920 * 1080 * 4
    assert report["contract"]["fallback"] == "none"
    assert report["contract"]["helpers"] == {"processes_started": 0}


class SocketLease:
    """The lease that the recording proposal describes: hold a local socket that said ``ready``."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._sock: socket.socket | None = None

    def acquire(self, timeout_s: float) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout_s)
        try:
            sock.connect(str(self._path))
            if sock.recv(6) != b"ready\n":
                raise PermissionError("the lease was refused")
        except BaseException:
            sock.close()
            raise
        self._sock = sock

    def held(self) -> bool:
        if self._sock is None:
            return False
        self._sock.setblocking(False)
        try:
            return self._sock.recv(1) != b""
        except BlockingIOError:
            return True
        except OSError:
            return False

    def release(self) -> None:
        sock, self._sock = self._sock, None
        if sock is not None:
            sock.close()


class LeaseKeeper(threading.Thread):
    """Hands out one lease at a time and writes down when it was held."""

    def __init__(self, path: Path) -> None:
        super().__init__(daemon=True)
        self.spans: list[tuple[float, float]] = []
        self.wrong: list[str] = []
        self.most_viewers = 0
        self.end_now = threading.Event()
        self._server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._server.bind(str(path))
        os.chmod(path, 0o600)
        self._server.listen(1)

    def run(self) -> None:
        with contextlib.suppress(OSError):
            while True:
                client, _address = self._server.accept()
                with client:
                    if films():
                        self.wrong.append("the recorder ran before the lease")
                    began = time.monotonic()
                    client.sendall(b"ready\n")
                    client.settimeout(0.1)
                    while not self.end_now.is_set():
                        self.most_viewers = max(self.most_viewers, viewers())
                        try:
                            client.recv(1)
                            if films():
                                self.wrong.append("the recorder ran on after the lease")
                            break
                        except TimeoutError:
                            continue
                    self.spans.append((began, time.monotonic()))

    def close(self) -> None:
        self._server.shutdown(socket.SHUT_RDWR)
        self._server.close()


def test_a_sequence_is_recorded_as_h264_with_no_viewer_and_only_under_the_lease(
    tmp_path: Path,
) -> None:
    from taketurn.sequence.model import RecordingPolicy
    from taketurn.window.selkies_video import SelkiesVideoBackend

    short = Path("/tmp") / f"tt-lease-{os.getpid()}"
    keeper = LeaseKeeper(short)
    keeper.start()
    storage = tmp_path / "film" / "storage"
    desk = Desk(tmp_path / "film", video_backend=SelkiesVideoBackend(storage, SocketLease(short)))
    try:
        app, log = desk.start("film", RED)
        assert viewers() == 0
        assert keeper.spans == []
        builder = desk.turn.interact(
            app.session_id, recording=RecordingPolicy(video="if_available")
        )
        builder.window.type_text("on film")
        builder.wait(1500)
        builder.window.click(at=MIDDLE)
        builder.wait(500)
        result = desk.turn.execute(builder.run())
        assert result.status == "completed"
        assert result.video.status == "recorded", result.video.reason
        assert until(lambda: len(keeper.spans) == 1)
        assert keeper.wrong == [] and keeper.most_viewers == 0
        film = Path(str(result.video.path))
        assert film.is_relative_to(storage)
        assert stat.S_IMODE(film.stat().st_mode) == 0o600
        assert 1.5 < keeper.spans[0][1] - keeper.spans[0][0] < 30.0

        # A sequence that asks for no video takes no lease.
        quiet = desk.turn.interact(app.session_id)
        quiet.window.type_text("!")
        assert desk.turn.execute(quiet.run()).video.status == "not_requested"
        assert len(keeper.spans) == 1
        assert typed(log) == "on film!"
        keep = os.environ.get("TAKETURN_KEEP_FILM")
        if keep is not None:  # ci/selkies/qualification/qualify.py decodes it outside the desktop
            shutil.copyfile(film, keep)
        ffprobe = shutil.which("ffprobe")
        if ffprobe is not None:
            streams = subprocess.run(
                [
                    ffprobe,
                    "-v",
                    "error",
                    "-count_frames",
                    "-show_streams",
                    "-of",
                    "json",
                    str(film),
                ],
                capture_output=True,
                check=True,
                timeout=60,
            )
            video = json.loads(streams.stdout)["streams"][0]
            assert (video["codec_name"], video["width"], video["height"]) == ("h264", 1920, 1080)
            assert int(video["nb_read_frames"]) >= 2
    finally:
        desk.turn.shutdown()
        keeper.close()
        short.unlink(missing_ok=True)


def test_a_recording_stops_when_its_lease_ends(tmp_path: Path) -> None:
    from taketurn.window.selkies_video import SelkiesVideoBackend

    short = Path("/tmp") / f"tt-lease-end-{os.getpid()}"
    keeper = LeaseKeeper(short)
    keeper.start()
    video = SelkiesVideoBackend(tmp_path, SocketLease(short))
    try:
        video.start("runs/one")
        assert until(films)
        keeper.end_now.set()
        assert until(lambda: not films()), "it films on without permission"
        outcome = video.stop()
        assert outcome.status == "unavailable" and "permission" in outcome.reason
        assert list((tmp_path / "runs" / "one").iterdir()) == []
        assert video.probe().available
    finally:
        video.probe()
        keeper.close()
        short.unlink(missing_ok=True)


def test_the_tests_use_the_library_they_were_told_to_use() -> None:
    wanted = os.environ.get("TAKETURN_TESTED_FROM")
    if wanted is not None:  # ci/selkies/qualification/qualify.py names where it put the wheel
        assert str(taketurn.__file__).startswith(wanted)


def films() -> bool:
    """Return whether the desktop's recorder is on, as it says itself."""
    from taketurn.window.adapters.selkies_cu import CuClient

    return bool(CuClient().record_status().get("active"))


def viewers() -> int:
    """Return how many browser pages watch the desktop now, as Selkies itself counts them."""
    import urllib.request

    request = urllib.request.Request("http://127.0.0.1:8082/api/sessions")
    if not HAS_LABWC:
        from taketurn.window.adapters.selkies_api import SelkiesWindows
        from taketurn.window.adapters.selkies_ipc import desktop_settings

        listing = SelkiesWindows(desktop_settings())
        request = urllib.request.Request(
            listing.url.replace("/pelorus/desktop", "/sessions"), headers=listing._headers
        )
    with urllib.request.urlopen(request, timeout=10) as answer:
        sessions = json.loads(answer.read())
    listed = sessions.get("sessions", sessions) if isinstance(sessions, dict) else sessions
    return len(listed)


def test_a_direct_pointer_action_outside_the_window_is_refused(desk: Desk) -> None:
    app, log = desk.start("edges", GREEN)
    adapter = desk.turn._sessions.target_of(app.session_id)._adapter  # type: ignore[attr-defined]
    handle = desk.turn._sessions.target_of(app.session_id)._handle  # type: ignore[attr-defined]
    with pytest.raises(TakeTurnError):
        adapter.send_pointer(handle, ScreenPoint(1920, 10), PointerAction.CLICK)
    assert log_of(log, "click") == []

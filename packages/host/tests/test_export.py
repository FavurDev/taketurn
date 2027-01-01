"""`export`: two runs of one fight side by side, and the signed end card."""

import asyncio
import base64
import json
import shutil
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest

from taketurn_host import bundle, cli, export, sign, story, system
from taketurn_host.cli import words
from taketurn_host.connector import connector
from taketurn_host.export import ENDING, PRESETS, SIZES, Page, Side, progress, views, words_at
from taketurn_host.project import HostError

SIGNED = "taketurn-host export 14 --beside 1 --preset x --sign"


@pytest.mark.parametrize("count", (1, 2))
@pytest.mark.parametrize("corner", ("left", "right"))
@pytest.mark.parametrize("shape", SIZES)
def test_the_game_fills_the_picture_and_nothing_leaves_it(shape, corner, count):
    wide, high = SIZES[shape]
    boxes = views(shape, count)
    assert sum(box.w * box.h for box in boxes) > 0.99 * wide * high, "an empty band"
    for box in boxes:
        plate, keys, _ = words_at(shape, box, corner)
        assert box.w % 2 == box.h % 2 == 0, "video needs even sizes"
        for part in (box, plate, keys):
            assert part.x >= 0 and part.y >= 0 and part.y + part.h <= high, part
        assert box.x <= keys.x and keys.x + keys.w <= box.x + box.w and keys.y + keys.h <= box.y + box.h
        assert plate.y + plate.h <= keys.y, "the name is over the keys"


def test_a_run_takes_the_same_time_at_any_pace():
    for pace, steps in ((None, 600), (20, 200), (120, 1200)):
        tape = {"steps": steps, **({"stepsPerSecond": pace} if pace else {})}
        side = Side(1, {}, tape, [], "", ended=602)
        assert side.long == 600 and side.step(602) == 600 and side.step(1) == 0


def test_the_lines_of_a_command():
    """As the design draws them. A line breaks only before a --, so a flag keeps its value."""
    assert sign.fold("taketurn-host export 14 --beside 1", "wide") == (62, ["taketurn-host export 14 --beside 1"])
    assert sign.fold(SIGNED, "tall") == (62, ["taketurn-host", "export 14 --beside 1", "--preset x --sign"])
    for command in (SIGNED, "taketurn-host export 2 --beside 1 --sign", "taketurn-host export --preset github"):
        for shape in SIZES:
            size, lines = sign.fold(command, shape)
            assert " ".join(lines) == command and size in sign.SIZES and len(lines) <= 3
            assert not any(line.split()[-1] in ("--beside", "--preset") for line in lines)
            assert max(map(len, lines)) * size * sign.ADVANCE < sign.PANEL[shape] - 2 * sign.PAD


def test_a_command_too_long_for_the_card():
    with pytest.raises(HostError) as no:
        sign.fold(f"{SIGNED} --any-seed --input-display off --out a/very/long/folder/clip.mp4", "tall")
    assert (no.value.answer["error"], no.value.answer["try"]) == (
        "That command is too long for the card.", "set the options in taketurn.json")


def test_a_tool_call_shows_the_command_that_asks_for_the_same():
    assert sign.typed({"n": 14, "beside": 1, "preset": "x", "sign": True}) == SIGNED
    assert sign.typed({"typed": "taketurn-host export 14", "sign": False}) == "taketurn-host export 14"
    tool = next(one for one in asyncio.run(connector().list_tools()) if one.name == "export")
    assert {"attempt", "beside", "preset", "sign"} <= set(tool.input_schema["properties"])


@pytest.fixture
def made(host, folder, monkeypatch):
    """A host with three saved attempts, and a film maker that only writes down what it was asked for."""
    (folder / "taketurn.json").write_text('{"name": "Stub", "url": "http://127.0.0.1:9"}')
    shelf = host.host._use(folder).project.folder / ".taketurn" / "attempts"
    shelf.mkdir(parents=True, exist_ok=True)
    for n, seed, result, seconds in ((1, 7, "died", 35.7), (14, 7, "won", 43.4), (15, 9, "won", 20.0)):
        (shelf / f"{n}.json").write_text(json.dumps(
            {"n": n, "versions": [n], "seed": seed, "seconds": seconds, "result": result, "hash": f"{n:08x}"}))
        (shelf / f"{n}.tape.json").write_text(json.dumps(
            {"game": "colossus", "build": "0.2.0", "seed": seed, "level": 1, "steps": 9, "inputs": []}))
        (shelf / f"{n}.log.jsonl").write_text("")
    clips = []

    def make(clip, shape, out):
        clips.append((clip, shape, out.name))
        out.write_bytes(b"")
        return 48.0

    monkeypatch.setattr(export, "ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(export, "can_be_exact", lambda: True)
    monkeypatch.setattr(export.Clip, "make", make)
    monkeypatch.setattr(host.host, "_wait_for_address", lambda *_: None)
    return host, clips


def test_one_command_makes_the_clips_and_a_file_with_the_same_facts(made):
    host, clips = made
    answer = host.run("export", n=14, beside=1, typed=SIGNED, sign=True)
    assert sorted(shape for _, shape, _ in clips) == ["tall", "wide"]
    clip = clips[0][0]
    assert answer["data"]["files"][0].endswith("-wide-signed.mp4"), "in this order, whichever is done first"
    assert not {id(side) for side in clip.sides} & {id(side) for side in clips[1][0].sides}, "each shape counts its own pictures"
    assert [side.n for side in clip.sides] == [1, 14], "the lower number is on the left"
    assert set(clip.cards) == {"wide", "tall"} and not clip.seeds
    assert list(clip._names(clip.sides[0], 1))[0][0] == "Attempt 1"
    facts = json.loads(open(answer["data"]["files"][1], encoding="utf-8").read())
    assert facts["command"] == SIGNED and facts["edits"] == 0
    assert (facts["game"], facts["build"]) == ("colossus", "0.2.0")
    assert facts["attempts"] == [
        {"n": 14, "seed": 7, "hash": "0000000e", "result": "won", "seconds": 43.4},
        {"n": 1, "seed": 7, "hash": "00000001", "result": "died", "seconds": 35.7}]
    assert words("export", answer).startswith("Saved:\n  ")


def test_a_tape_of_the_helpers_has_no_name_and_no_build(made, folder):
    """recordTape in taketurn-helpers.js does not know what the game is called."""
    host, clips = made
    for n in (1, 14):
        file = folder / ".taketurn" / "attempts" / f"{n}.tape.json"
        tape = json.loads(file.read_text())
        file.write_text(json.dumps({key: one for key, one in tape.items() if key not in ("game", "build")}))
    answer = host.run("export", n=14, beside=1)
    assert answer["ok"] and sorted(shape for _, shape, _ in clips) == ["tall", "wide"]
    facts = json.loads(open(answer["data"]["files"][3], encoding="utf-8").read())
    assert (facts["game"], facts["build"]) == ("Stub", None)


def test_the_setting_signs_and_the_card_shows_only_what_was_typed(made, folder):
    host, clips = made
    (folder / "taketurn.json").write_text('{"name": "Stub", "url": "http://127.0.0.1:9", "export": {"sign": true}}')
    host.run("export", n=14, beside=1, preset="x", typed="taketurn-host export 14 --beside 1 --preset x")
    [(clip, shape, _)] = clips
    assert shape == PRESETS["x"][0] and "--sign" not in " ".join(clip.cards[shape][1])


def test_two_seeds_are_two_different_fights(made):
    host, clips = made
    no = host.run("export", n=15, beside=1, typed="taketurn-host export 15 --beside 1")
    assert no["error"] == "Attempt 1 is seed 7 and attempt 15 is seed 9."
    assert no["try"] == "taketurn-host export 15 --beside 1 --any-seed" and not clips
    host.run("export", n=15, beside=1, any_seed=True, preset="x")
    clip = clips[0][0]
    assert [next(clip._names(side, 1))[0] for side in clip.sides] == ["Attempt 1, seed 7", "Attempt 15, seed 9"]


def test_what_export_refuses(made):
    host, clips = made
    assert host.run("export", n=14, beside=99)["error"] == "There is no recording of attempt 99."
    tape = next((host.folder / ".taketurn").rglob("1.tape.json"))
    kept = tape.read_bytes()
    tape.unlink()
    no = host.run("export", n=1)
    assert no["error"] == "Attempt 1 has no recording." and "needs a tape" in no["try"]
    with pytest.raises(HostError, match="Attempt 1 has no recording"):
        bundle.pack(host.folder, {}, 1)
    tape.write_bytes(kept)
    assert host.run("export", n=14, beside=14)["error"] == "Attempt 14 cannot stand beside itself."
    long = host.run("export", n=14, beside=1, sign=True, typed=SIGNED + " --any-seed" * 6)
    assert long["error"] == "That command is too long for the card." and not clips
    assert not host.host.recording.locked(), "a failure frees it"


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="no ffmpeg")
def test_the_command_is_inside_the_clip(tmp_path):
    """The real last step, on two plain films: its length, its card, its comment."""
    def film(name, size, frames, color):
        file = tmp_path / name
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color={color}:s={size}:r=60", "-frames:v",
                        str(frames), "-c:v", "png", str(file)], check=True)
        return file

    boxes = views("wide", 2)
    games = [(film(f"{i}.mkv", f"{box.w}x{box.h}", 6 + 6 * i, "red"), box) for i, box in enumerate(boxes)]
    clip = export.Clip(None, SIGNED, [], {}, {}, None, False)
    out = tmp_path / "out.mp4"
    clip.lay("wide", games, [], 12, film("card.mkv", "1920x1080", 6, "blue"), out)
    said = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-count_frames", "-show_entries", "stream=nb_read_frames:format_tags=comment", "-of",
         "json", str(out)], capture_output=True, check=True).stdout)
    assert said["format"]["tags"]["comment"] == SIGNED
    assert said["streams"][0]["nb_read_frames"] == "18", "12 frames of the runs and 6 of the card"


def test_all_shapes_are_filmed_at_once_and_the_rest_is_one_after_the_other(made, monkeypatch):
    """Filming takes nearly all the time, and it leaves the processor alone. The words and ffmpeg do not."""
    host, _ = made
    monkeypatch.undo()
    monkeypatch.setattr(export, "ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(export, "can_be_exact", lambda: True)
    monkeypatch.setattr(host.host, "_wait_for_address", lambda *_: None)
    together, busy, most, keys = threading.Barrier(4, timeout=10), [], [], []

    def film(clip, side, box, file):
        together.wait()  # two runs in two shapes, or it breaks
        side.drawn = side.frames = 60

    def lay(clip, shape, games, parts, frames, card, out):
        busy.append(shape)
        most.append(len(busy))
        time.sleep(0.05)
        busy.remove(shape)
        out.write_bytes(b"")

    monkeypatch.setattr(export, "Page", lambda *_: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(export.Clip, "film", film)
    monkeypatch.setattr(export.Clip, "words", lambda *_: keys.append(1) or [])
    monkeypatch.setattr(export.Clip, "lay", lay)
    answer = host.run("export", n=14, beside=1)
    assert answer["ok"], answer
    assert answer["data"]["seconds"] == 1 and most == [1, 1] and len(keys) == 2 and host.host.filming is None


def test_an_export_says_how_far_it_is(monkeypatch):
    sides = [Side(n, {}, {"steps": 960}, [], "", since=100 + n) for n in (0, 1)]
    monkeypatch.setattr(export.time, "monotonic", lambda: 110.0)
    assert "play each attempt once with no picture" in progress(sides)
    sides[0].drawn = 30
    assert progress(sides) == "Exporting. 30 of about 2,400 pictures are drawn.", "too early to tell"
    sides[0].drawn = sides[0].frames = 960 + ENDING - 200
    sides[1].drawn = 100
    assert progress(sides) == ("Exporting. 1,100 of about 2,200 pictures are drawn. The others take about 10 s, "
                                    "and then the video is made.")
    sides[1].frames = 1200
    assert progress(sides) == "Exporting. Every picture is drawn, and now they become a video."


def test_a_plain_clip_has_only_the_game(made):
    host, clips = made
    answer = host.run("export", n=14, preset="x", plain=True)
    [(clip, _, name)] = clips
    assert clip.plain and name == "14-x-plain.mp4" and answer["ok"], "it does not take the name of the other one"
    stage = SimpleNamespace(ask=lambda *_, **__: None, wait=lambda _: True)
    assert clip.words(stage, "near-square", views("near-square", 1), 60, None) == []
    assert clip.command == "taketurn-host export 14 --preset x --plain"


def test_who_waits_for_an_export_hears_of_it_apart_from_the_answer(monkeypatch, capsys):
    now, asked = [0.0], []

    def ask(command, args, timeout=None):
        asked.append(command)
        if command == "progress":
            return {"ok": True, "data": {"said": "Exporting. 30 of about 2,400 pictures are drawn."}}
        for _ in range(500):
            if asked.count("progress") > 1:
                break
            time.sleep(0.01)
        return {"ok": True, "data": {"files": ["a.mp4"], "seconds": 1, "signed": False}}

    def later():
        now[0] += 1
        return now[0]

    monkeypatch.setattr(cli, "ask", ask)
    monkeypatch.setattr(cli, "start_host", lambda: None)
    monkeypatch.setattr(cli.time, "monotonic", later)
    assert cli.main(["export", "3", "--json"]) == 0
    out, err = capsys.readouterr()
    assert json.loads(out)["data"]["files"] == ["a.mp4"]
    assert err.splitlines()[0] == "Exporting. 30 of about 2,400 pictures are drawn." and len(err.splitlines()) >= 2


def test_the_host_answers_how_far_it_is_while_a_command_waits(host):
    assert cli.ask("progress", {}) == {"ok": True, "data": {"said": None}}
    host.host.filming = [Side(1, {}, {"steps": 60}, [], "", drawn=30, frames=30)]
    assert cli.ask("progress", {})["data"]["said"].startswith("Exporting. Every picture is drawn")


def test_a_page_whose_pictures_got_lost_loads_again():
    """Chrome may start its graphics anew just after its start. What a game drew once and keeps is then empty."""
    clip, opened, lost = export.Clip(None, "taketurn-host export 3", [], {}, {}, None, False), [], [True, False]
    page = SimpleNamespace(open=opened.append, wait=lambda *_: True, js=lambda code: lost.pop(0) if code == "film.lost" else None)
    clip._ready = lambda _: None
    clip._again(page, "http://game")
    assert opened == ["about:blank", "http://game"] * 2
    lost[:] = [True] * 3
    with pytest.raises(HostError, match="three times"):
        clip._again(page, "http://game")


@pytest.mark.flaky(reruns=3)
@pytest.mark.skipif(not system.find_chrome(), reason="no Chrome")
def test_an_empty_page_is_there_at_once():
    """In a Chrome with no window. The wait for it once ran its whole 20 seconds, for each run and each shape."""
    page = Page("data:text/html,<canvas>", (64, 64), export.CLOCK)
    try:
        began = time.monotonic()
        page.open("about:blank")
        assert time.monotonic() - began < 18 and page.js("location.href") == "about:blank"
        page.open("data:text/html,<canvas>")
        assert page.js("document.querySelector('canvas').getContext('2d') && !film.lost")
        page.js("document.querySelector('canvas').dispatchEvent(new Event('contextlost'))")
        assert page.js("film.lost")
    finally:
        page.close()


@pytest.mark.skipif(not system.find_chrome(), reason="no Chrome")
def test_a_solid_panel_leaves_no_black_box_on_the_game():
    """Drawn with Vulkan, Chrome left out the part of a WebGL canvas under a solid panel, and left it out upside down.
    It does so in a large picture only."""
    if not export.can_be_exact():
        pytest.skip("no Vulkan")
    url = ("data:text/html,<!doctype html><style>body{margin:0;background:%23fff}canvas{position:absolute;inset:0}"
           "div{position:absolute;right:0;top:0;width:360px;height:60px;background:%23123}</style>"
           "<canvas width=1080 height=672></canvas><div>12</div><script>"
           "const gl = document.querySelector('canvas').getContext('webgl', { alpha: false });"
           "(function paint() { gl.clearColor(1, 0, 0, 1); gl.clear(gl.COLOR_BUFFER_BIT); requestAnimationFrame(paint); })()</script>")
    clip = export.Clip(None, "taketurn-host export 3", [], {}, {}, None, False)

    def ready(page):  # Chrome may start its graphics anew just now. Then `_again` loads the page once more
        for _ in range(20):
            page.js("film.tick()")
            page.shoot()

    clip._ready = ready
    page = Page(url, (1080, 672), export.CLOCK, exact=True)
    try:
        clip._again(page, url)
        shot = base64.b64encode(page.shoot()).decode()
        page.js(f"(async () => {{ const one = new Image(); one.src = 'data:image/png;base64,{shot}'; await one.decode();"
                " const flat = document.createElement('canvas').getContext('2d'); flat.canvas.width = 1080; flat.canvas.height = 672;"
                " flat.drawImage(one, 0, 0); window.at = (x, y) => [...flat.getImageData(x, y, 1, 1).data].slice(0, 3); })()")
        assert page.js("at(50, 300)") == [255, 0, 0], "the game"
        assert page.js("at(900, 642)") == [255, 0, 0], "the panel's hole, upside down"
        assert page.js("at(1060, 40)") == [17, 34, 51], "the panel is still there"
    finally:
        page.close()


@pytest.mark.skipif(not system.find_chrome(), reason="no Chrome")
def test_a_file_that_is_saved_does_not_reload_a_filmed_page():
    page = Page("data:text/html,<canvas>", (64, 64), export.CLOCK)
    try:
        assert page.js("(() => { const line = new WebSocket('ws://127.0.0.1:9', 'vite-hmr'); line.addEventListener('message', () => {});"
                       " return line instanceof WebSocket; })()") is False
        assert page.js("new WebSocket('ws://127.0.0.1:9') instanceof WebSocket"), "the game's own lines are real"
    finally:
        page.close()


@pytest.mark.skipif(not system.find_chrome(), reason="no Chrome")
def test_the_end_screen_stays_away():
    """One game set its panels visible again on each frame, so their empty boxes stood in the clip."""
    page = Page("data:text/html,<body><div id=stage><canvas></canvas></div><div id=hud>87</div>", (64, 64), export.CLOCK)
    sees = "['stage', 'hud', 'end'].map((id) => getComputedStyle(document.getElementById(id)).visibility)"
    try:
        page.js("(function paint() { hud.style.visibility = 'visible'; requestAnimationFrame(paint); })()")
        page.js("film.bare()")
        page.js("document.body.append(Object.assign(document.createElement('main'), { id: 'end', textContent: 'You won' }))")
        page.js("film.tick()")
        assert page.js(sees) == ["visible", "hidden", "hidden"]
        assert page.js("getComputedStyle(document.querySelector('canvas')).visibility") == "visible"
    finally:
        page.close()


def test_a_page_that_loads_again_is_not_a_clip():
    side = Side(3, {"hash": "a"}, {"steps": 60}, [], "")
    clip, ticks = export.Clip(SimpleNamespace(halt=threading.Event()), "taketurn-host export 3", [], {}, {}, None, False), [True, True, False]
    page = SimpleNamespace(js=lambda code: ticks.pop(0) if "tick" in code else None, shoot=lambda jpeg: b"")
    with pytest.raises(HostError, match="loaded again while I filmed it"):
        clip._frames(side, page, SimpleNamespace(write=lambda _: None))


def test_the_clock_does_not_pass_its_ending():
    """This game stood still for some blows, so it took 90 steps for one second."""
    side = Side(3, {"result": "won", "seconds": 1.0}, {"steps": 90}, [], "", ended=90)
    names = [one[1] for one in export.Clip(None, "", [], {}, {}, None, False)._names(side, 90)]
    assert names[59] == names[88] == "1.0 s" and names[89] == "Won at 1.0 s"


def log_of(*rules, start=("A", "B"), later=()):
    """A run's log: which rule lit when, and what a saved script changed."""
    lines = [{"t": 0, "kind": "start", "rules": list(start)}, *({"t": t, "kind": "script", "rules": list(names)} for t, names in later),
             *({"t": t, "kind": "rule", "rule": text} for t, text in rules)]
    return sorted(lines, key=lambda line: line["t"])


def test_a_viewer_can_read_each_rule():
    fast = log_of((0, "A"), (0.1, "B"), (0.2, "A"), (0.3, "B"), (5, "A"))
    assert story.in_charge(fast) == [(0, "A", False), (0.8, "B", False), (5, "A", False)]
    back = log_of((0, "A"), (0.1, "B"), (0.2, "A"))
    assert story.in_charge(back) == [(0, "A", False)], "it changed its mind before anyone could read it"
    assert story.in_charge([]) == [], "a person played, and no rule did"


def test_a_new_rule_comes_at_once_and_says_so():
    live = log_of((0, "A"), (4, "B"), (4.2, "C"), (4.3, "B"), later=[(4.1, ("A", "B", "C"))])
    assert story.in_charge(live) == [(0, "A", False), (4, "B", False), (4.2, "C", True), (5.7, "B", False)]
    assert story.sentences(live) == {"A", "B", "C"}


def test_new_beside_the_run_before():
    now = log_of((0, "A"), (3, "C"), start=("A", "C"))
    assert story.in_charge(now, {"A", "B"}) == [(0, "A", False), (3, "C", True)]
    assert story.in_charge(now, {"X"}) == [(0, "A", False), (3, "C", False)], "two other plans have no new rule"


def test_a_plan_that_never_presses_is_still_read():
    """A first try lost by "Never touch the brake". No rule lit, so its half of the clip said nothing."""
    assert story.in_charge(log_of(start=("A",))) == [(0, "A", False)]
    assert story.in_charge(log_of(start=("A",)), {"A", "B"}) == [(0, "A", False)]
    assert story.in_charge(log_of(start=("A", "B"))) == [], "which of the two it was, nobody can say"
    person = [*log_of(start=("A",)), {"t": 1, "kind": "input", "control": "space", "down": 1, "up": 2, "by": "person"}]
    assert story.in_charge(person) == [], "a person played, and not the rule"
    assert story.in_charge([*log_of(start=("A",)), {"t": 1, "kind": "control", "control": "person"}]) == []


@pytest.mark.skipif(not system.find_chrome(), reason="no Chrome")
def test_the_key_box_is_as_large_as_its_keys(host):
    """A game of one key had an empty black box over a corner of its picture."""
    stage = Page(f"http://127.0.0.1:{host.host.port}/window/export.html", SIZES["near-square"])
    try:
        stage.wait("window.ready === true")

        def box(corner, *keys):
            stage.js(f"begin({json.dumps({'shape': 'near-square', 'caps': {'keys': [[k, k.upper()] for k in keys]}, 'log': [], 'corner': corner})})")
            stage.js("keys(1)")
            return stage.js("(({ offsetLeft: x, offsetTop: y, offsetWidth: w, offsetHeight: h }) => [x, y, w, h])(document.getElementById('display'))")
        assert box("left", "space") == [12, 84, 132, 64]
        assert box("right", "space") == [368, 84, 132, 64], "in the corner that the game asked for"
        assert box("left", *"wasd", "space", "mouse.left", "mouse.right") == [12, 18, 486, 130], "all of them, with its foot where it was"
    finally:
        stage.close()


def test_the_rule_in_charge_is_under_the_name(made, folder):
    host, clips = made
    shelf = folder / ".taketurn" / "attempts"
    for n, start in ((1, ("A", "B")), (14, ("A", "C"))):
        log = log_of((0, start[1]), start=start)
        (shelf / f"{n}.log.jsonl").write_text("\n".join(map(json.dumps, log)))
    host.run("export", n=14, beside=1, preset="x")
    clip = clips.pop()[0]
    assert [next(clip._names(side, 1))[3:] for side in clip.sides] == [("B", False), ("C", True)]
    (folder / "taketurn.json").write_text('{"name": "Stub", "url": "http://127.0.0.1:9", "export": {"rules": false}}')
    host.run("export", n=14, beside=1, preset="x")
    clip = clips.pop()[0]
    assert [next(clip._names(side, 1))[3:] for side in clip.sides] == [("", False)] * 2

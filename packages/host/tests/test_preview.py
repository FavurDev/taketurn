"""`package preview`: a picture of our own window as a package dresses it, for an agent that designs one."""

import json
import struct
from pathlib import Path

import pytest

from taketurn_host import cli, export, preview, system
from taketurn_host.cli import main
from taketurn_host.packages import ABOUT, read
from taketurn_host.project import HostError
from tests.stub_match import KIT, Plots, zipped
from tools.stage import until

drawn_by_chrome = pytest.mark.skipif(not system.find_chrome(), reason="no Chrome")
LOOK = {"ink": "#06222b", "panel": "#0b3440", "text": "#f2fbff", "muted": "#9cc3cf", "accent": "#ffd166", "alarm": "#ff7a59", "backdrop": "waves"}
PANEL = {"title": "Plots", "widgets": [{"kind": "number", "path": "turn", "label": "Turn"}, {"kind": "dial", "path": "sap", "max": 10, "label": "Sap"}]}
TOOLS = {"run": "tool.py", "has": ["legal_moves"]}
STATE = {"turn": 3, "sap": 7, "phase": "plan", "left": 80, "owns": {"you": 2, "Fern": 3}, "me": "you"}


def package(**parts):
    return read(zipped(KIT | {"look": LOOK, "panel": PANEL} | parts, {"guide/start.md": "a", "guide/rules.md": "b"}))


@pytest.fixture(autouse=True)
def as_many_frames_as_a_screen(monkeypatch):
    """The waves behind the window are drawn again on each frame. The host lets Chrome draw as fast as it can, and with no graphics card
    that is thousands of frames a second. GitHub's Windows has two processors and no card, so a test of 3 s could take 4 minutes there."""
    monkeypatch.setattr(export, "AT_ONCE", ())


@pytest.fixture
def kit(folder):
    """A package in the project, with a tool that leaves a trace if anybody runs it."""
    made = folder / "kit"
    made.mkdir()
    about = {key: KIT[key] for key in ("format", "id", "name", "version", "mode", "turn")} | {"look": LOOK, "panel": PANEL, "tools": TOOLS}
    (made / ABOUT).write_text(json.dumps(about))
    (made / "tool.py").write_text(f"open({str(folder / 'ran')!r}, 'w')")
    return made


@pytest.fixture
def drew(monkeypatch):
    """What the command would draw, with no Chrome."""
    seen = {}

    def stand_in(package, state, source, story, out, folder):
        seen.update(package=package, state=state, source=source, story=story, out=out, folder=folder)
        return {**package.says(), "picture": "there.png", "state": source, "story": story, "tooTall": 12, "notes": []}

    monkeypatch.setattr(preview, "preview", stand_in)
    return seen


def test_with_a_game_open_it_shows_the_live_state(host, kit, drew, capsys):
    (kit.parent / "old.json").write_text('{"turn": 99}')
    page = Plots(host.host.port)
    try:
        until(lambda: host.link.game)
        assert main(["package", "preview", "kit", "--state", "old.json"]) == 0
    finally:
        page.close()
    assert (drew["state"]["turn"], drew["source"], drew["story"]) == (1, "the open game", False), "the game goes before the file"
    said = capsys.readouterr().out
    assert "Picture: there.png" in said and "12 px too tall" in said and "--story" in said


def test_it_takes_no_news_from_the_agent_that_plays(kit, drew, monkeypatch, capsys):
    """The host tells each piece of news once, and here it comes with the state."""
    monkeypatch.setattr(cli, "ask", lambda command, args: {"ok": True, "data": STATE, "news": {"happened": "Fern grew"}})
    assert main(["package", "preview", "kit"]) == 0
    assert json.loads(capsys.readouterr().err) == {"news": {"happened": "Fern grew"}}


def test_without_a_game_it_reads_a_file_and_starts_no_host(kit, drew, monkeypatch, capsys):
    monkeypatch.setattr(cli, "start_host", lambda: pytest.fail("a preview starts no host"))
    assert main(["package", "preview", "kit"]) == 1
    assert "--state state.json" in capsys.readouterr().err
    (kit.parent / "state.json").write_text(json.dumps(STATE))
    assert main(["package", "preview", "kit", "--state", "state.json", "--story"]) == 0
    assert (drew["state"], drew["source"], drew["story"], drew["folder"]) == (STATE, "state.json", True, kit.parent)
    assert main(["package", "preview", "nowhere", "--state", "state.json"]) == 1, "no package there"


def test_a_state_file_as_each_shell_writes_it(tmp_path):
    file = tmp_path / "state.json"
    for text, code in ((json.dumps(STATE), "utf-8"), (json.dumps(STATE), "utf-16"), (json.dumps(STATE), "utf-8-sig"),
                       (json.dumps({"ok": True, "data": STATE}), "utf-8")):
        file.write_text(text, encoding=code)
        assert preview.read_state(str(file)) == STATE
    for wrong, why in (("{", "is not JSON"), ("[1]", "one JSON object"), ("\xff\xff", "is not JSON")):
        file.write_bytes(wrong.encode("latin-1"))
        with pytest.raises(HostError, match=why):
            preview.read_state(str(file))
    with pytest.raises(HostError, match="cannot read"):
        preview.read_state(str(tmp_path / "gone.json"))


def test_the_options_of_a_preview_go_with_nothing_else(kit, capsys):
    for wrong in (["check", "kit", "--story"], ["build", "kit", "--state", "a.json"]):
        with pytest.raises(SystemExit):
            main(["package", *wrong])
        assert "package preview" in capsys.readouterr().err


def test_a_story_is_told_in_the_words_of_the_package():
    news = [{"path": "phase", "becomes": "plan", "say": "Turn {turn} begins", "tone": "good"}]
    said = {one["type"]: one for one in preview.messages(package(moments=news), STATE, story=True)}
    assert said["call"]["text"] == KIT["playbook"]["calls"][0] and said["call"]["state"] == "open"
    assert (said["moment"]["text"], said["moment"]["tone"]) == ("Turn 3 begins", "good") and said["said"]["text"] == preview.QUOTE
    assert said["look"]["live"] and said["panel"]["widgets"][0]["value"] == 3
    assert not {"call", "said", "moment"} & {one["type"] for one in preview.messages(package(), STATE)}


@drawn_by_chrome
def test_a_picture_of_the_real_window_and_no_tool_of_the_package_runs(kit, capsys):
    (kit.parent / "state.json").write_text(json.dumps(STATE))
    assert main(["package", "preview", "kit", "--state", "state.json", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)["data"]
    picture = kit.parent / ".taketurn" / "preview.png"
    assert data["picture"] == str(picture) and data["notes"] == [] and data["tooTall"] == 0
    png = picture.read_bytes()
    assert png.startswith(b"\x89PNG") and struct.unpack(">II", png[16:24]) == (560, 900)
    assert not (kit.parent / "ran").exists()


@drawn_by_chrome
def test_what_the_window_draws():
    """In the real files: the texts are there, the words over the waves have a backing, and a dial in the last row adds no scroll bar."""
    with preview.window(preview.messages(package(mode="script"), STATE, story=True)) as page:
        assert page.js("document.querySelector('#show-title').textContent") == "Plots"
        assert page.js("['mine', 'last', 'news'].every((id) => document.getElementById(id).offsetHeight > 0)")
        assert page.js("document.querySelector('.in-dial').textContent") == "7"
        for part in (".telling", ".controls", ".bar"):
            assert "/ 0.72" in page.js(f"getComputedStyle(document.querySelector('{part}')).backgroundColor"), f"{part} over the waves"
        assert page.js(preview.OVER) == 0
    tall = {"widgets": [{"kind": "dial", "path": "sap", "wide": True, "label": f"Sap {n}"} for n in range(8)]}
    with preview.window(preview.messages(package(panel=tall), STATE)) as page:
        assert page.js(preview.OVER) > 100, "a panel that is too tall is told as one"


def typefaces(page, where: str) -> list[dict]:
    """The fonts that Chrome really drew an element with."""
    page.ask("DOM.enable")
    page.ask("CSS.enable")
    node = page.ask("DOM.querySelector", nodeId=page.ask("DOM.getDocument")["root"]["nodeId"], selector=where)["nodeId"]
    return page.ask("CSS.getPlatformFontsForNode", nodeId=node)["fonts"]


@drawn_by_chrome
@pytest.mark.parametrize(("face", "where", "family"), [("plain", "#show-title", "Archivo"), ("machine", "#show-title", "JetBrains Mono"), ("poster", ".widget h4", "JetBrains Mono")])
def test_the_hosts_own_fonts_are_in_the_window(face, where, family):
    with preview.window(preview.messages(package(look=LOOK | {"face": face}), STATE)) as page:
        found = typefaces(page, where)
    assert found and all(one["isCustomFont"] and one["familyName"].startswith(family) for one in found), found


FONT = (Path(__file__).parents[1] / "assets" / "fonts" / "jetbrains-mono.woff2").read_bytes()  # any font will do, if the look's face is another
ASKS = {"type": "tools", "asks": "They are programs of the game.", "name": "Plots", "version": "1", "has": ["legal_moves"]}


def with_fonts(data: bytes, **fonts):
    about = KIT | {"panel": PANEL, "look": LOOK | {"face": "poster", "fonts": dict.fromkeys(fonts, "one.woff2")}}
    return read(zipped(about, {"guide/start.md": "a", "guide/rules.md": "b", "one.woff2": data}))


@drawn_by_chrome
@pytest.mark.parametrize(("names", "its"), [(("title",), {"#show-title", ".huge"}), (("text",), {"#show-title", ".huge", ".last", ".news", ".mine p"})])
def test_a_games_font_draws_the_games_words_and_never_the_hosts(names, its):
    with preview.window([*preview.messages(with_fonts(FONT, **dict.fromkeys(names)), STATE, story=True), ASKS]) as page:
        for where in ("#show-title", ".huge", ".last", ".news", ".mine p", ".asks h4", ".asks p", ".asks button", "#game"):
            found = typefaces(page, where)
            assert found and all(one["familyName"].startswith("JetBrains") for one in found) == (where in its), (where, found)
        for where in ("#show-title", ".widget", ".last", ".news", ".mine p"):
            assert page.js(f"getComputedStyle(document.querySelector('{where}')).overflow") == "clip", f"giant letters in {where} would lie over the host's question"


@drawn_by_chrome
def test_a_font_that_chrome_refuses_leaves_the_face(tmp_path):
    broken = with_fonts(FONT[:200] + bytes(len(FONT) - 200), title=1)
    assert not broken.notes, "its first bytes are right"
    said = preview.preview(broken, STATE, "a file", False, str(tmp_path / "one.png"), tmp_path)
    assert "look.fonts.title, which Chrome refuses" in said["notes"][0]

"""What a package may change in the window: checked data, and nothing else."""

import base64
import json
from pathlib import Path

import pytest

from taketurn_host.look import BACKDROPS, CORNERS, FACES, WIDGETS, Moments, contrast, drawn, read_moments, read_panel
from taketurn_host.packages import read
from tests.stub_match import KIT, zipped

LOOK = {"ink": "#10241a", "panel": "#183426", "text": "#fff6e0", "muted": "#b7c9a8", "accent": "#ff8fb1", "alarm": "#ffb03a",
        "face": "storybook", "backdrop": "petals", "corner": "leaf"}


def made(**parts):
    return read(zipped({key: KIT[key] for key in ("format", "id", "version")} | parts, {}))


FONT = (Path(__file__).parents[1] / "assets" / "fonts" / "jetbrains-mono.woff2").read_bytes()


def test_a_look_brings_its_own_fonts():
    about = {key: KIT[key] for key in ("format", "id", "version")} | {"look": LOOK | {"fonts": {"title": "fonts/one.woff2"}}}
    one = read(zipped(about, {"fonts/one.woff2": FONT}))
    assert not one.notes and base64.b64decode(one.parts["look"]["fonts"]["title"]) == FONT


@pytest.mark.parametrize("fonts, data, why", [
    ({"title": "fonts/two.woff2"}, FONT, "there is no fonts/two"), ({"title": "https://evil/a.woff2"}, FONT, "there is no https"),
    ({"button": "fonts/one.woff2"}, FONT, "has no button"), ({"title": "fonts/one.woff2"}, b"<svg onload=alert(1)>" * 9, "not a font"),
    ({"title": "fonts/one.woff2"}, FONT[:-1], "not a font"), ({"title": "fonts/one.woff2"}, FONT[:4] + b"ttcf" + FONT[8:], "not a font"),
    ({"title": "fonts/one.woff2"}, FONT[:16] + b"\x7f\0\0\0" + FONT[20:], "opens to"), ({"title": "fonts/one.woff2"}, FONT * 7, "262,144 is the most"),
    ("fonts/one.woff2", FONT, "must be an object"), ({"title": "fonts/one.woff2"}, b"wOF2", "not a font")],
    ids=["missing", "address", "place", "markup", "cut short", "collection", "opens large", "large", "no object", "first letters"])
def test_what_is_no_font_is_left_out(fonts, data, why):
    one = read(zipped({key: KIT[key] for key in ("format", "id", "version")} | {"look": LOOK | {"fonts": fonts}}, {"fonts/one.woff2": data}))
    assert one.parts == {} and why in one.notes[0], one.notes


def test_a_look_keeps_only_checked_colors_and_names():
    look = made(look=LOOK).parts["look"]
    assert look["colors"]["accent"] == "#ff8fb1" and look["colors"]["onAccent"] == "#0b0e13", "dark words on a bright button"
    assert (look["face"], look["backdrop"], look["corner"]) == ("storybook", "petals", "leaf")
    assert made(look={"accent": "#123456"}).parts == {}, "too dark on our own ink"
    assert contrast("#000000", "#ffffff") == pytest.approx(21)


@pytest.mark.parametrize("wrong", [
    {"ink": "red; background: url(//evil)"}, {"ink": "#fff"}, {"face": "url(evil)"}, {"backdrop": "<img>"}, {"corner": 3}, {"css": "body{}"},
    {"text": "#10241a"}, {"accent": ["#ffffff"]}, {"font": "https://evil"}])
def test_nothing_else_gets_into_a_look(wrong):
    package = made(look=LOOK | wrong, mode="live")
    assert "look" not in package.parts and package.notes and package.parts["mode"] == "live"


STATE = {"left": 73, "sap": 12, "turn": 3, "me": "us", "on": True, "phase": "grow", "big": [1, 2, 3], "player": {"x": 0, "z": 0, "hp": 2},
         "owns": {"us": 40, "Fern": 44, "Moss": 12}, "foes": [{"x": 5, "z": 0}, {"x": 90, "z": 0}, {"x": "?"}, 7]}


def show(**widget):
    return drawn(read_panel({"widgets": [widget]}, {}), STATE)[0]


def test_what_each_widget_shows():
    assert show(kind="clock", path="left", scale=0.1, max=10, low=3) | {"label": ""} == {"kind": "clock", "wide": False, "label": "", "low": 3, "value": 7.3, "max": 10}
    assert show(kind="pips", path="player.hp", max=3, low=2)["isLow"]
    assert show(kind="number", path="big")["value"] == 3 and show(kind="number", path="nowhere")["text"] == "--"
    assert show(kind="clock", path="left", max=10, says={"73": "nothing yet"})["text"] == "nothing yet"
    assert show(kind="words", path="phase", says={"grow": "The gardens grow"})["text"] == "The gardens grow"
    assert show(kind="words", path="on")["text"] == "true"
    assert show(kind="track", path="turn", **{"from": 1, "to": 5}, marks=[{"at": 5, "label": "end"}]) == {
        "kind": "track", "label": "", "wide": False, "marks": [{"at": 1, "label": "end"}], "at": 0.5, "value": 3}
    assert show(kind="bars", values=[{"path": "sap", "label": "Sap"}])["rows"] == [{"label": "Sap", "value": 12}]
    assert show(kind="map", me="player", things=[{"path": "foes", "as": "foe"}], reach=10)["dots"] == [[0.5, 0.0, "foe"]]
    assert show(kind="dial", path="sap", max="big")["max"] == 3 and show(kind="meter", path="sap", max=20)["value"] == 12
    assert show(kind="trail", path="sap", scale=2)["value"] == 24


def test_the_table_names_who_is_closest_to_the_player():
    rows = show(kind="standings", path="owns", me="me", goal=100)
    assert [(row["name"], row["place"], row["me"], row.get("rival")) for row in rows["rows"]] == [
        ("Fern", 1, False, True), ("us", 2, True, None), ("Moss", 3, False, None)]
    assert rows["max"] == 100
    of_list = drawn(read_panel({"widgets": [{"kind": "standings", "path": "who", "name": "name", "score": "at.now", "me": "Ada"}]}, {}),
                    {"who": [{"name": "Ada", "at": {"now": 1.234}}, {"name": "\u202eBo\nb", "at": {"now": 9}}]})[0]["rows"]
    assert [(row["name"], row["score"]) for row in of_list] == [("Bob", 9), ("Ada", 1.23)], "a name that a stranger typed is cleaned"


def test_no_state_breaks_the_panel():
    widgets = [{"kind": "standings", "path": "a", "name": "n", "score": "s", "me": "b"}, {"kind": "map", "me": "a", "things": [{"path": "b"}]},
               {"kind": "bars", "values": [{"path": "a", "label": "A"}]}, *({"kind": one, "path": "a", "max": "b"} for one in ("meter", "pips", "dial", "clock")),
               {"kind": "track", "path": "a"}]
    panel = read_panel({"widgets": widgets}, {})
    for odd in (None, 1, -5, "x", True, [], {}, [1, "x", None, {}], {"n": [], "s": {}}, [[1]], float("1e300")):
        for other in (None, 0, "a", [{"x": 1, "z": None}]):
            json.dumps(drawn(panel, {"a": odd, "b": other}))


@pytest.mark.parametrize("widget, why", [
    ({"kind": "html", "path": "a"}, "must be one of"), ({"kind": "number"}, "must name a value"), ({"kind": "number", "path": "a", "onclick": "x"}, "has no onclick"),
    ({"kind": "map", "things": [{"path": "a"}]}, "me must name"), ({"kind": "bars", "values": [3]}, "must be an object"), ("number", "must be one of"),
    ({"kind": "track", "path": "a", "from": 1, "to": 1}, "the same"), ({"kind": "words", "path": "a", "says": {"b": "x" * 41}}, "40 is the most")])
def test_a_wrong_widget_is_named(widget, why):
    assert why in made(panel={"widgets": [widget]}).notes[0]


def test_news_comes_when_something_changes_and_not_again_at_once():
    news = Moments(read_moments([
        {"path": "phase", "becomes": "over", "say": "It is over"}, {"path": "hp", "falls": True, "say": "Ouch, {hp} left of {gone}", "tone": "bad"},
        {"path": "sap", "rises": 10, "say": "A rich turn"}, {"path": "near", "below": 5, "say": "Close!", "when": {"path": "hp", "is": 1}}], {}))
    at = {"phase": "on", "hp": 3, "sap": 1, "near": 9}
    assert news.look(at, 0) == []
    assert news.look(at | {"hp": 2, "sap": 9}, 1) == [{"text": "Ouch, 2 left of ?", "tone": "bad"}]
    assert news.look(at | {"hp": 1, "sap": 19, "near": 3}, 2) == [{"text": "A rich turn", "tone": "news"}, {"text": "Close!", "tone": "news"}], "once in 2 s"
    assert news.look(at | {"hp": 1, "sap": 19, "near": 2}, 9) == [], "it was close already"
    assert [one["text"] for one in news.look({"phase": "over"}, 10)] == ["It is over"]


def test_the_window_can_draw_all_of_it():
    """The names here and in the window's own files must be the same."""
    from taketurn_host.host import PAGES

    script, style = ((PAGES / name).read_text(encoding="utf-8") for name in ("panel.js", "panel.css"))
    assert all(f"  {kind}(box)" in script for kind in WIDGETS)
    assert all(f"{one}: [" in script for one in BACKDROPS if one != "plain") and all(f'"{one}"' in style for one in (*FACES[1:], *CORNERS[1:]))
    assert "innerHTML" not in script and "insertAdjacentHTML" not in script

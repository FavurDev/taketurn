"""How a package may change the host's window: colors, a face, a background, widgets and what counts as news.

All of it is data. The host draws from the fixed sets below, and no HTML, JavaScript, CSS or picture of a package gets there. A font does:
Chrome checks it as it checks one of any website, and it draws the game's own words only, never the host's buttons and questions.
"""

import base64
import re
import struct

from taketurn_host.parts import TESTS, BadPackage, at, clean, group, holds, number, one_of, path, several, size, test, text

COLOR = re.compile(r"#[0-9a-fA-F]{6}")
INK = {"ink": "#0b0e13", "panel": "#151a22", "text": "#f4f6f8", "muted": "#a7b0bd", "accent": "#7df9a3", "alarm": "#ff7a45"}  # ours
READABLE = (("text", "ink", 4.5), ("text", "panel", 4.5), ("muted", "ink", 3), ("muted", "panel", 3), ("accent", "ink", 3), ("accent", "panel", 3),
            ("alarm", "ink", 3))
FACES = ("plain", "machine", "storybook", "poster", "hand", "wide")
BACKDROPS = ("plain", "snow", "petals", "embers", "stars", "grid", "waves", "clouds", "eyes")
LETTERS = ("title", "text")  # what a font of the package may draw: the title and the large words, or all the words of the game
MOST_FONT, MOST_OPENED = 256 * 1024, 2 * 1024 * 1024  # bytes of a WOFF2 file, and of the font in it
CORNERS = ("round", "square", "cut", "leaf", "brick")
WIDGETS = {  # what each takes, beside its kind, its label and if it is wide
    "clock": ("path", "scale", "max", "low", "says"), "number": ("path", "scale", "unit", "low", "says"), "meter": ("path", "max", "low", "says"),
    "pips": ("path", "max", "low"), "dial": ("path", "max", "low", "unit", "says"), "words": ("path", "says"),
    "standings": ("path", "name", "score", "me", "goal"), "bars": ("values", "max"), "track": ("path", "from", "to", "marks"),
    "map": ("me", "things", "x", "y", "reach"), "trail": ("path", "scale")}
MOST_WIDGETS, MOST_MOMENTS, MOST_ROWS, MOST_THINGS = 8, 24, 12, 80
CHANGES = ("becomes", "rises", "falls")
AGAIN = 2.0  # seconds before the same thing is news again
FIELD = re.compile(r"\{([A-Za-z0-9_$.-]+)\}")


def light(color: str) -> float:
    parts = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (one / 12.92 if one <= 0.04045 else ((one + 0.055) / 1.055) ** 2.4 for one in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(one: str, other: str) -> float:
    high, low = sorted((light(one), light(other)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def read_look(given, files: dict) -> dict:
    group(given, "look", (*INK, "face", "fonts", "backdrop", "corner"))
    for name in INK:
        if name in given and not (isinstance(given[name], str) and COLOR.fullmatch(given[name])):
            raise BadPackage(f"look.{name} must be a color such as #1c2a3f")
    colors = {name: given.get(name, own).lower() for name, own in INK.items()}
    for front, back, least in READABLE:
        if (found := contrast(colors[front], colors[back])) < least:
            raise BadPackage(f"look: {front} {colors[front]} on {back} {colors[back]} is hard to read. Its contrast is {found:.1f}, and {least} is the least")
    dark, bright = "#0b0e13", "#ffffff"
    return {"colors": colors | {"onAccent": max(dark, bright, key=lambda one: contrast(one, colors["accent"]))},
            "face": one_of(given.get("face", "plain"), FACES, "look.face"), "backdrop": one_of(given.get("backdrop", "plain"), BACKDROPS, "look.backdrop"),
            "corner": one_of(given.get("corner", "round"), CORNERS, "look.corner"),
            **({"fonts": _fonts(given["fonts"], files)} if "fonts" in given else {})}


def _fonts(given, files: dict) -> dict:
    """Each font as base64, for the window. Its first bytes say what it is, and Chrome checks the rest."""
    return {name: base64.b64encode(_font(path, files, f"look.fonts.{name}")).decode() for name, path in group(given, "look.fonts", LETTERS).items()}


def _font(path, files: dict, what: str) -> bytes:
    if not isinstance(path, str) or not (data := files.get(path)):
        raise BadPackage(f"{what} must name a .woff2 file of the package, and there is no {str(path)[:80]}")
    if len(data) > MOST_FONT:
        raise BadPackage(f"{path} has {len(data):,} bytes, and {MOST_FONT:,} is the most. Keep only the letters that you need")
    kind, flavor, size, opened = (*struct.unpack(">4s4sI", data[:12]), int.from_bytes(data[16:20])) if len(data) >= 48 else (b"", b"", 0, 0)
    if kind != b"wOF2" or flavor not in (b"\0\1\0\0", b"OTTO") or size != len(data):
        raise BadPackage(f"{path} is not a font that I take. Use one typeface in WOFF2")
    if opened > MOST_OPENED:
        raise BadPackage(f"{path} opens to {opened:,} bytes, and {MOST_OPENED:,} is the most")
    return data


# The panel


def read_panel(given, files: dict) -> dict:
    group(given, "panel", ("title", "widgets"))
    widgets = [_widget(one, f"panel.widgets.{n}") for n, one in enumerate(several(given.get("widgets", []), MOST_WIDGETS, "panel.widgets"))]
    if not widgets:
        raise BadPackage("panel has no widgets")
    return {"title": text(given["title"], 40, "panel.title") if "title" in given else "", "widgets": widgets}


def _widget(given, what: str) -> dict:
    kind = one_of(given.get("kind") if isinstance(given, dict) else None, tuple(WIDGETS), f"{what}.kind")
    takes = WIDGETS[kind]
    group(given, what, ("kind", "label", "wide", *takes))
    made = {"kind": kind, "wide": given.get("wide") is True, "label": text(given["label"], 32, f"{what}.label") if "label" in given else ""}
    if "path" in takes:
        made["path"] = path(given.get("path"), f"{what}.path")
    for name in ("scale", "low", "from", "to", "reach"):
        if name in given:
            made[name] = number(given[name], f"{what}.{name}")
    for name in ("max", "me", "goal"):  # a number, or a value of the state
        if name in given:
            made[name] = path(given[name], f"{what}.{name}") if isinstance(given[name], str) else number(given[name], f"{what}.{name}")
    if "unit" in given:
        made["unit"] = text(given["unit"], 8, f"{what}.unit")
    if "says" in given:  # other words for some of its values
        if not isinstance(given["says"], dict) or len(given["says"]) > 16:
            raise BadPackage(f"{what}.says must be an object of 16 at most")
        made["says"] = {str(key)[:40]: text(one, 40, f"{what}.says") for key, one in given["says"].items()}
    for name in ("name", "score", "x", "y"):  # inside one row of a list
        if name in given:
            made[name] = path(given[name], f"{what}.{name}")
    if kind == "bars":
        made["values"] = [{"path": path(one.get("path"), f"{what}.values"), "label": text(one.get("label"), 24, f"{what}.values")}
                          for one in several(given.get("values"), 6, f"{what}.values") if group(one, f"{what}.values", ("path", "label"))]
    if kind == "track":
        made |= {"from": made.get("from", 0), "to": made.get("to", 1), "marks": [
            {"at": number(one.get("at"), f"{what}.marks"), "label": text(one.get("label"), 16, f"{what}.marks")}
            for one in several(given.get("marks", []), 8, f"{what}.marks") if group(one, f"{what}.marks", ("at", "label"))]}
        if made["from"] == made["to"]:
            raise BadPackage(f"{what}: from and to are the same")
    if kind == "map":
        made["things"] = [{"path": path(one.get("path"), f"{what}.things"), "as": one_of(one.get("as", "dot"), ("dot", "foe", "gift", "ring", "big"), f"{what}.things.as")}
                          for one in several(given.get("things", []), 6, f"{what}.things") if group(one, f"{what}.things", ("path", "as"))]
        made |= {"x": made.get("x", "x"), "y": made.get("y", "z"), "reach": made.get("reach", 20)}
        if not isinstance(made.get("me"), str):
            raise BadPackage(f"{what}.me must name the player in the state, such as player")
    return made


def drawn(panel: dict, state: dict) -> list[dict]:
    """What each widget shows now. Only numbers and short words leave here."""
    return [_drawn(one, state) for one in panel["widgets"]]


def _drawn(one: dict, state: dict) -> dict:
    kind = one["kind"]
    shown = {key: one[key] for key in ("kind", "label", "wide", "unit", "low") if key in one}
    if kind == "standings":
        return shown | _standings(one, state)
    if kind == "map":
        return shown | _map(one, state)
    if kind == "bars":
        rows = [{"label": bar["label"], "value": _round(size(at(state, bar["path"])))} for bar in one["values"]]
        return shown | {"rows": rows, "max": _limit(one.get("max"), state) or max([abs(row["value"] or 0) for row in rows], default=1) or 1}
    raw = at(state, one["path"])
    counted = size(raw)
    value = _round(counted * one.get("scale", 1)) if counted is not None else None
    said = one.get("says", {}).get(_name(raw))
    if kind == "words" or value is None:
        shown["text"] = said or (word(raw) if raw is not None else "--")
    elif said:
        shown["text"] = said
    if kind == "track":
        shown |= {"marks": [{"at": _share(mark["at"], one), "label": mark["label"]} for mark in one["marks"]],
                  "at": _share(value, one) if value is not None else None}
    if value is not None and kind != "words":
        shown |= {"value": value} | ({"max": _limit(one["max"], state)} if "max" in one else {})
        if "low" in one and value <= one["low"] and not said:
            shown["isLow"] = True
    return shown


def _standings(one: dict, state: dict) -> dict:
    """The rows of a table, best first, with who is right behind or right ahead of the player: the rival."""
    found, rows = at(state, one["path"]), []
    pairs = list(found.items()) if isinstance(found, dict) else list(enumerate(found)) if isinstance(found, list) else []
    me = one.get("me")
    me = at(state, me) if isinstance(me, str) else me
    for key, inside in pairs[:100]:
        score = size(at(inside, one["score"]) if "score" in one else inside)
        name = at(inside, one["name"]) if "name" in one and isinstance(inside, dict) else key
        if score is not None:
            rows.append({"name": word(name), "score": _round(score), "me": me is not None and str(me) in (str(key), str(name))})
    rows.sort(key=lambda row: -row["score"])
    for n, row in enumerate(rows, 1):
        row["place"] = n
    if (mine := next((n for n, row in enumerate(rows) if row["me"]), None)) is not None and len(rows) > 1:
        near = [rows[n] for n in (mine - 1, mine + 1) if 0 <= n < len(rows)]
        min(near, key=lambda row: abs(row["score"] - rows[mine]["score"]))["rival"] = True
    kept = rows[:MOST_ROWS]
    return {"rows": kept, "max": _limit(one.get("goal"), state) or max([row["score"] for row in kept], default=1) or 1, "goal": "goal" in one}


def _map(one: dict, state: dict) -> dict:
    """Who is where around the player, as shares from -1 to 1."""
    me, dots = at(state, one["me"]), []
    here = [size(at(me, one[way])) or 0 for way in ("x", "y")] if isinstance(me, dict) else [0, 0]
    for thing in one["things"]:
        found = at(state, thing["path"])
        for it in found[:MOST_THINGS] if isinstance(found, list) else [found]:
            spot = [size(at(it, one[way])) for way in ("x", "y")] if isinstance(it, dict) else [None]
            if None in spot:
                continue
            x, y = ((there - mine) / one["reach"] for there, mine in zip(spot, here, strict=True))
            if abs(x) <= 1 and abs(y) <= 1 and len(dots) < MOST_THINGS:
                dots.append([round(x, 3), round(y, 3), thing["as"]])
    return {"dots": dots}


def _limit(given, state: dict) -> float | None:
    return size(at(state, given)) if isinstance(given, str) else given


def _share(value: float, one: dict) -> float:
    return round(min(1, max(0, (value - one["from"]) / (one["to"] - one["from"]))), 3)


def _round(value):
    return round(value, 2) if isinstance(value, float) else value


def _name(raw) -> str:
    """true and false as the game writes them in JSON."""
    return str(raw).lower() if isinstance(raw, bool) else str(raw)


def word(raw) -> str:
    """A value of the state as a short word. A game may share what somebody typed, so it is cleaned too."""
    if isinstance(raw, float):
        return f"{raw:.2f}".rstrip("0").rstrip(".")
    return clean(_name(raw) if not isinstance(raw, list | dict) else str(len(raw)))[:40]


# What counts as news


def read_moments(given, files: dict) -> list[dict]:
    return [_moment(one, f"moments.{n}") for n, one in enumerate(several(given, MOST_MOMENTS, "moments"))]


def _moment(given, what: str) -> dict:
    group(given, what, ("path", *CHANGES, *TESTS[1:], "say", "tone", "when"))
    asks = [key for key in (*CHANGES, *TESTS[1:]) if key in given]
    if len(asks) != 1:
        raise BadPackage(f"{what} must have one of: {', '.join((*CHANGES, *TESTS[1:]))}")
    (how,) = asks
    asked = test({"path": given.get("path"), "is" if how == "becomes" else how: given[how]}, what) if how in ("becomes", *TESTS[1:]) else {
        "path": path(given.get("path"), f"{what}.path"), how: 0 if given[how] is True else number(given[how], f"{what}.{how}", 0)}
    return {"ask": asked, "how": how, "say": text(given.get("say"), 140, f"{what}.say"), "tone": one_of(given.get("tone", "news"), ("news", "good", "bad"), f"{what}.tone"),
            **({"when": test(given["when"], f"{what}.when")} if "when" in given else {})}


class Moments:
    """Looks at one state after the other, and says what has just happened."""

    def __init__(self, asked: list[dict]):
        self.asked, self.was, self.at = asked, None, {}

    def look(self, state: dict, t: float) -> list[dict]:
        was, self.was, found = self.was, state, []
        for n, one in enumerate(self.asked):
            if was is None or not _happened(one, was, state) or "when" in one and not holds(one["when"], state) or t - self.at.get(n, -1e9) < AGAIN:
                continue
            self.at[n] = t
            found.append({"text": told(one["say"], state), "tone": one["tone"]})
        return found


def _happened(one: dict, was: dict, state: dict) -> bool:
    asked = one["ask"]
    if one["how"] in ("rises", "falls"):
        old, new = size(at(was, asked["path"])), size(at(state, asked["path"]))
        if old is None or new is None:
            return False
        by = new - old if one["how"] == "rises" else old - new
        return by > 0 and by >= asked[one["how"]]
    return holds(asked, state) and not holds(asked, was)


def told(say: str, state: dict) -> str:
    """{player.health} in a text is the value now."""
    return FIELD.sub(lambda found: word(at(state, found[1])) if at(state, found[1]) is not None else "?", say)[:200]

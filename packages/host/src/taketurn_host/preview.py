"""`package preview`: a picture of the host's own window as a package dresses it. https://taketurn.favur.dev/docs/commands.md

An agent that designs a package has to see what it made. So the window's own files are drawn once in a Chrome with no window, and they
get the messages that the host would send. Nothing in the package is run, and no host or game is needed.
"""

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler
from pathlib import Path

from taketurn_host import system
from taketurn_host.attempts import Shelf
from taketurn_host.commands import sees
from taketurn_host.export import Page
from taketurn_host.host import KINDS, VIEWS, window_file
from taketurn_host.look import drawn, told
from taketurn_host.project import HostError

AGAIN = "taketurn-host package preview, once more"
# The window asks for a line to its host. Here it gets the messages at once, and no line
LINE = """window.WebSocket = class {
  constructor() { setTimeout(() => { for (const one of %s) this.onmessage({ data: JSON.stringify(one) }); window.told = true; }); }
};"""
FRAMES = "new Promise((go) => requestAnimationFrame(() => requestAnimationFrame(() => go(true))))"
OVER = "(() => { const show = document.getElementById('show'); return show.hidden ? 0 : show.scrollHeight - show.clientHeight; })()"
# What stands in the window in the middle of a match, for a package that has no words of its own
CALL, QUOTE, NEWS = ("What your agent predicts stands here",
                     "What your agent says about the match stands here, often in two lines.", "The last thing that happened stands here")


def read_state(file: str) -> dict:
    """A state that `taketurn-host state` printed, with --json or without."""
    try:
        state = json.loads(Path(file).read_bytes())  # as bytes: PowerShell 5 writes UTF-16
    except OSError as error:
        raise HostError(f"I cannot read {file}: {error.strerror}.", "taketurn-host state > state.json, while the game is open") from None
    except (ValueError, RecursionError) as error:
        raise HostError(f"{file} is not JSON: {str(error)[:120]}.", "taketurn-host state > state.json, while the game is open") from None
    if isinstance(state, dict) and state.get("ok") is True and isinstance(state.get("data"), dict):
        state = state["data"]
    if not isinstance(state, dict):
        raise HostError(f"{file} must hold one JSON object, as the game's state is.", "taketurn-host state > state.json, while the game is open")
    return state


def messages(package, state: dict, story: bool = False) -> list[dict]:
    """What the host tells its window about this package, in this state. story: with a call, a quote and news too."""
    parts = package.parts
    live, panel = parts.get("mode") == "live", parts.get("panel")
    said = [{"type": "hello", "game": package.name}, {"type": "look", "look": parts.get("look"), "panel": bool(panel), "live": live},
            {"type": "commentary", "style": "coach", "language": "English"}]
    if panel:
        said.append({"type": "panel", "title": panel["title"], "widgets": drawn(panel, state)})
    if story:
        its = parts.get("playbook", {})
        news = parts["moments"][0] if parts.get("moments") else {"say": NEWS, "tone": "news"}
        said += [{"type": "call", "text": its.get("calls", [CALL])[0], "state": "open", "until": "until the next turn", "right": 2, "of": 3},
                 {"type": "said", "text": its.get("lines", [QUOTE])[0]},
                 {"type": "moment", "text": told(news["say"], state), "tone": news["tone"]}]
    rule = {"text": "Your agent's rules stand here", "line": "if s.ready:", "code": "    if s.ready:\n        return do.go()"}
    return [*said, {"type": "status", "plugged": True, "name": package.name, "sees": sees(state), "acts": "driver", "keys": True, "playing": True, "control": "script"},
            {"type": "script", "rules": [rule], "state": "playing"}, {"type": "attempt", "n": 1, "state": "running", "best": None, "before": []}]


class _Files(BaseHTTPRequestHandler):
    """The window's own files, and nothing else. They hold nothing secret."""

    def do_GET(self):
        path = self.path.partition("?")[0]
        file = window_file("index.html" if path == "/" else path.removeprefix("/window/"))
        body = file.read_bytes() if file else b""
        self.send_response(200 if file else 404)
        self.send_header("Content-Type", f"{KINDS[file.suffix]}; charset=utf-8" if file else "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


@contextmanager
def window(said: list[dict]) -> Iterator[Page]:
    """The window with these messages, in a Chrome that nobody sees."""
    page, server = None, system.LocalServer(("127.0.0.1", 0), _Files)
    threading.Thread(target=server.serve_forever, daemon=True, name="preview").start()
    try:
        page = Page("about:blank", VIEWS[""], LINE % json.dumps(said), bars=True, again=AGAIN)
        # Nothing moves, so the same package and state make the same picture
        page.ask("Emulation.setEmulatedMedia", features=[{"name": "prefers-reduced-motion", "value": "reduce"}])
        page.open(f"http://127.0.0.1:{server.server_port}/")
        if not page.wait("window.told === true"):
            raise HostError("The window's page did not draw.", AGAIN)
        page.js(f"{FRAMES}.then(() => document.fonts.ready).then(() => {FRAMES})")
        yield page
    finally:
        if page:
            page.close()
        server.shutdown()
        server.server_close()


def preview(package, state: dict, source: str, story: bool, out: str | None, folder: Path) -> dict:
    """source: where the state is from, in words. folder: the project's, where the picture goes when `out` names no place."""
    with window(messages(package, state, story)) as page:
        picture, over, refused = page.shoot(), page.js(OVER), page.js("document.body.dataset.refused || ''").split()
    if not out:
        (shelf := Shelf(folder)).open()
    file = Path(out).resolve() if out else shelf.root / "preview.png"
    try:
        file.write_bytes(picture)
    except OSError as error:
        raise HostError(f"I cannot write {file}: {error.strerror}.", "another file with --out") from None
    return {**package.says(), "picture": str(file), "state": source, "story": story, "tooTall": over, "notes": [*package.notes, *(f"the font look.fonts.{name}, which Chrome refuses. The look's face draws those words" for name in refused)]}

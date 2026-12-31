"""One of our built games in real Chrome, with a host of its own. The Chrome tests and the tools use it.

Everything is in one throwaway folder: the host's data, Chrome's profile, the attempts. Nothing is sped up.
"""

import asyncio
import json
import shutil
import tempfile
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from taketurn_host import system
from taketurn_host.host import Host, serve
from taketurn_host.project import Waits

GAMES = Path(__file__).parents[3] / "games"


class Running:
    """A host on its own thread, in this process, so a test can look inside."""

    def __init__(self, home, folder, waits, place=None):
        self.folder = folder
        self.loop = asyncio.new_event_loop()
        self.failed = None
        self.host = None
        ready = threading.Event()

        async def run():
            self.host = Host(home, waits, place=place)
            self.task = task = asyncio.create_task(serve(self.host))
            while not self.host.port and not task.done():
                await asyncio.sleep(0.01)
            if task.done():
                await task
            ready.set()
            await task

        def main():
            try:
                self.loop.run_until_complete(run())
            except asyncio.CancelledError:
                pass
            except Exception as error:
                self.failed = error
            finally:
                ready.set()

        self.thread = threading.Thread(target=main)
        self.thread.start()
        ready.wait(10)
        if self.failed:
            raise self.failed

    @property
    def link(self):
        return self.host._use(self.folder)

    def run(self, command, **args):
        return self.host.run(command, self.folder, args)

    def stop(self, ctrl_c=False):
        if self.thread.is_alive():
            # Ctrl+C in a program that asyncio runs cancels its task
            self.loop.call_soon_threadsafe(self.task.cancel if ctrl_c else self.host.stopping.set)
        self.thread.join(20)
        assert not self.thread.is_alive()


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


# A page asks each host on this PC until one answers. Ours may ask only the host it belongs to, or none.
ASK = """<script>{const real = fetch;
fetch = (to, how) => String(to).includes("/connect") && !String(to).includes(":%s/")
  ? Promise.reject(new TypeError("not this one")) : real(to, how);}</script>"""


def page(last: bytes = b"", title: bytes | None = None, first: bytes = b""):
    """Serves the built game, bound to its own host, with a script of ours before it and after it."""

    class Changed(Quiet):
        def do_GET(self):
            if self.path.split("?")[0] != "/":
                return super().do_GET()
            body = (Path(self.directory) / "index.html").read_bytes()
            before, rest = body.split(b"<title>", 1)
            name, after = rest.split(b"</title>", 1)
            asks = (ASK % getattr(self.server, "asks", "none")).encode()
            body = b"".join([before, asks, first, b"<title>", title or name, b"</title>",
                             after.replace(b"</html>", last + b"</html>")])
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Changed


def site(folder: Path, handler=Quiet) -> ThreadingHTTPServer:
    """Serve a built game on a free port."""
    assert (folder / "index.html").is_file(), f"build it first: npm run build -w {folder.parent.name}"
    server = system.LocalServer(("127.0.0.1", 0), partial(handler, directory=str(folder)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class Stage:
    """`with Stage("colossus", "?late=100") as stage`: the game is open and connected."""

    def __init__(self, game: str, switches: str = "", handler=None):
        self.game, self.switches, self.handler = game, switches, handler or page()

    def __enter__(self) -> "Stage":
        system.see_real_pixels()
        self.root = Path(tempfile.mkdtemp(prefix="taketurn-stage-")).resolve()
        self.folder, home = self.root / "project", self.root / "home"
        home.mkdir()
        shutil.copytree(GAMES / self.game / "taketurn", self.folder / "taketurn",
                        ignore=shutil.ignore_patterns("__pycache__"))
        self.server = site(GAMES / self.game / "dist", self.handler)
        url = f"http://127.0.0.1:{self.server.server_port}/{self.switches}"
        config = json.loads((GAMES / self.game / "taketurn.json").read_text(encoding="utf-8")) | {"url": url}
        del config["start"]
        (self.folder / "taketurn.json").write_text(json.dumps(config), encoding="utf-8")
        self.host = Running(home, self.folder, Waits())
        self.server.asks = self.host.host.port
        try:
            self.say("open")
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_) -> None:
        self.host.stop()
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.root, ignore_errors=True)

    @property
    def engine(self):
        return self.host.host.engine

    @property
    def script(self) -> Path:
        return self.folder / "taketurn" / "script.py"

    def say(self, command: str, **args):
        answer = self.host.run(command, **args)
        assert answer["ok"], answer
        return answer["data"]

    def fight(self, **args) -> dict:
        """One whole attempt. run answers after 100 s at most, and no fight of ours is that long."""
        record = self.say("run", **args)
        assert record["result"] != "running", record
        return record

    def log(self, n: int, kind: str | None = None) -> list[dict]:
        if (fight := self.engine.fight) and fight.n == n:
            fight.log.file.flush()
        file = self.folder / ".taketurn" / "attempts" / f"{n}.log.jsonl"
        lines = [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()]
        return [line for line in lines if kind in (None, line["kind"])]

    def same_ending(self, n: int) -> tuple[str, bool]:
        """Replay it fast. The hash, and if it is the one the attempt ended with."""
        answer = self.say("replay", n=n, fast=True)
        return answer["hash"], answer["hash"] == answer["was"]


def until(true, seconds: float = 30):
    end = time.monotonic() + seconds
    while not (found := true()):
        assert time.monotonic() < end, "it did not happen in time"
        time.sleep(0.005)
    return found

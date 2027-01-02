"""`taketurn-host serve`: the one long-lived process. It answers the game's page and the commands."""

import asyncio
import json
import logging
import math
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from urllib.parse import urlencode, urlsplit

from aiohttp import WSCloseCode, web
from taketurn.errors import TakeTurnError
from taketurn.window.png import encode_png

from taketurn_host import __version__, agents, browsers, preflight, soak, system, tools
from taketurn_host.chrome import NO_CHROME, PLAIN
from taketurn_host.cli import ask, read_host_json, runs
from taketurn_host.commands import COMMANDS, PLAY, sees
from taketurn_host.engine import Engine
from taketurn_host.export import export, page_error, progress
from taketurn_host.match import Match
from taketurn_host.link import (
    LOCAL, Link, game_program, origin_of, start_game, switches, wait_for_page, with_taketurn)
from taketurn_host.live import Feed, caps
from taketurn_host.project import HostError, Project, Waits, add_endpoint, by_field, endpoint_in, own_host
from taketurn_host.record import record
from taketurn_host.watch import Watcher

log = logging.getLogger("taketurn_host")
PORTS = range(47800, 47810)  # the endpoint looks for us on these
SOAKING = "taketurn-host soak --report last, to see how far it is. To end it: taketurn-host stop"
LATELY = 600  # seconds. A game that was used so shortly ago is not closed for another project's: its agent may be thinking
PAGES = Path(__file__).parent / "window"
KINDS = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml",
         ".woff2": "font/woff2"}
PAINTS_OVER = {"run", "replay", "reset", "test", "check", "do", "open", "record"}  # they change the game
VIEWS = {"": (560, 900), "side": (560, 900), "values": (560, 900), "strip": (1080, 676), "stack": (1080, 850), "plates": (944, 640), "keys": (1080, 176),
         "input": (512, 160), "list": (1080, 560), "loss": (1080, 560), "log": (948, 900), "log-tall": (1080, 560)}
PLACES = {"input": "input", "keys": "input", "list": "runs", "loss": "runs", "log": "runs", "log-tall": "runs"}  # else the window
DONE = 0.05  # seconds. A game may show what an action did only in its next frame
# What the window's own buttons may ask for. Its token opens nothing else.
LIVE = {"wait", "predict", "resolve", "comment", "tool"}  # what an agent asks and says in a match
NO_TURN = {"results", "commentary", *LIVE}  # these answer while another command works
BUTTONS = ("run", "stop", "pause", "resume", "reset", "acts", "commentary", "trust")


class Host:
    def __init__(self, home: Path, waits: Waits | None = None, window: bool = False, port: int | None = None,
                 place: Path | None = None):
        self.home = home  # sign-ins, settings and what we know of each project. Every host of this user shares it
        self.place = place or home  # what is this host's alone: how to reach it, its log and its own windows
        self.used = -math.inf  # when the project whose game is open last asked for something
        self.given = port  # listen on this port or on none
        self.log_was = 0  # where the game that is open now began in game.log
        self.window = window  # open shows our own window beside the game
        self.waits = waits or Waits()
        self.port = 0
        self.token = secrets.token_urlsafe(32)  # for our own commands. Not the token a page gets.
        self.view = secrets.token_urlsafe(32)  # for our own window. It can look, and press the window's buttons.
        self.feed = Feed()
        self.said: dict = {}  # the last status
        self.windows: dict[str, subprocess.Popen] = {}
        self.checked, self.small = 0.0, False  # when we last looked for a minimized game, and what we saw
        self.link: Link | None = None
        self.engine: Engine | None = None  # plays scripts in the link's game
        self.match = Match(self.feed, home)  # what is news in that game, for an agent that plays it live
        self.surface: browsers.Surface | None = None  # the game's window, when we opened it
        self.game: subprocess.Popen | None = None  # the project's own start command
        self.account: agents.Account | None = None  # the agent's own, while the open game is played with that
        self.signing: browsers.Surface | None = None  # a window where the player signs in. We only know that it is there
        self.sizes = VIEWS
        self.recording = threading.Lock()  # one video at a time
        self.halt = threading.Event()  # stop ends an export
        self.filming: list | None = None  # the runs that an export films now
        self.soak: soak.Soak | None = None  # the soak that plays, or the last one
        self.watcher = Watcher(self)  # plays the saved tests when the game changes
        self.stopping = asyncio.Event()
        # Commands wait their turn. The page's asks do not wait for a command, or open could never end.
        self.commands = ThreadPoolExecutor(1, "commands")
        self.asks = ThreadPoolExecutor(16, "connect")

    # The web server

    async def start(self) -> None:
        app = web.Application(middlewares=[self._only_here])
        app.router.add_route("*", "/connect", self._connect)
        app.router.add_post("/api/{command}", self._api)
        app.router.add_get("/", self._page)
        app.router.add_get("/input", self._page)
        app.router.add_get("/runs", self._page)
        app.router.add_get("/window/{file}", self._file)
        app.router.add_get("/live", self._live)
        # No access log: nothing about a request is worth a line, and lines are where secrets leak.
        self.runner = web.AppRunner(app, access_log=None)
        await self.runner.setup()
        for port in [self.given] if self.given else PORTS:
            try:
                await web.TCPSite(self.runner, "127.0.0.1", port).start()
            except OSError:
                continue
            break
        else:
            await self.runner.cleanup()
            if self.given:
                raise HostError(f"Port {self.given} is in use.", "another number in TAKETURN_PORT, or close the program that uses it")
            raise HostError(f"Ports {PORTS[0]} to {PORTS[-1]} are all in use.", "close a program that uses one")
        # Two commands at once may each have started a host. The one that wrote host.json first stays.
        # A file that names the port we just got is an old one: its host is gone.
        there = read_host_json(self.place).get("port") not in (None, port)
        if there and await asyncio.to_thread(ask, "version", {}, 5, self.place):
            await self.runner.cleanup()
            raise HostError("The host is already running.", "taketurn-host check")
        self.port, self.feed.loop = port, asyncio.get_running_loop()
        self.looking = asyncio.create_task(self._look())
        self._write_host_json()

    async def stop(self) -> None:
        """Close all of it. host.json goes last, and always: while it is there, every command still asks this host."""
        try:
            await self._close()
        finally:
            if read_host_json(self.place).get("token") == self.token:
                (self.place / "host.json").unlink()

    async def _close(self) -> None:
        self.looking.cancel()
        await asyncio.to_thread(self.watcher.off)  # whoever waits for its next round can go
        for page in list(self.feed.pages):
            page.put_nowait(None)
        if self.soak:
            await asyncio.to_thread(self.soak.close)
        # The script first: no key may stay down, and a run that waits for the end can answer now.
        if self.engine:
            await asyncio.to_thread(self.engine.close)
        await self.runner.cleanup()
        await asyncio.to_thread(self._unplug)
        ends = [partial(system.stop, program) for program in self.windows.values()] + ([self.signing.stop] if self.signing else [])
        await asyncio.gather(*(asyncio.to_thread(end) for end in ends))
        self.commands.shutdown()
        self.asks.shutdown()

    def _write_host_json(self) -> None:
        file = self.place / "host.json"
        file.unlink(missing_ok=True)
        # Made for this user alone, where the system has such a thing
        with open(os.open(file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
            json.dump({"pid": os.getpid(), "port": self.port, "token": self.token}, out)

    @web.middleware
    async def _only_here(self, request: web.Request, handler):
        # A page can point its own name at 127.0.0.1. The Host header gives that away.
        if request.headers.get("Host") != f"127.0.0.1:{self.port}":
            return web.json_response({"error": "wrong_host"}, status=403)
        return await handler(request)

    async def _connect(self, request: web.Request) -> web.Response:
        origin = request.headers.get("Origin")
        if not origin:
            return web.json_response({"error": "no_origin"}, status=403)
        headers = {"Access-Control-Allow-Origin": origin, "Vary": "Origin", "Cache-Control": "no-store"}
        link, query = self.link, request.query
        ask_ = link.ask if link else None
        # Real keys go to this program's window, so a web page may not name one. A browser always adds this header,
        # and a page cannot take it off.
        pid = "" if "Sec-Fetch-Site" in request.headers else query.get("pid", "")
        if soak.MARK.search(agent := request.headers.get("User-Agent", "")):  # a window of a soak has a link of its own
            ask_ = self.soak.asker(agent) if self.soak else None
            link = link if ask_ else None
        if link and not link.allows(origin) or not link and not LOCAL.fullmatch(origin):
            if link:
                link.refused = origin, time.monotonic()
            answer = {"error": "origin_not_allowed", "fix": f"taketurn-host allow {origin}"}
            return web.json_response(answer, status=403, headers=headers)
        # In a window of our own we know every process. So no other page on this computer can be the game while one is open
        if link and ask_ == link.ask and (surface := link.surface) and request.method == "GET" and not await asyncio.get_running_loop().run_in_executor(
                self.asks, surface.owns, (request.transport.get_extra_info("peername") or ("", 0))[1]):
            link = None
        if self.soak and pid.isdecimal() and not self.soak.done.is_set():  # a program has no mark. It says its own number
            ask_ = partial(self.soak.ask_program, ask_)
        if request.method == "OPTIONS":
            headers |= {"Access-Control-Allow-Private-Network": "true", "Access-Control-Allow-Methods": "GET"}
            return web.Response(status=204, headers=headers)
        if request.method != "GET" or not query.get("page"):
            return web.json_response({"error": "bad_request"}, status=400, headers=headers)
        if not link:
            # No url and no error: the page goes on to the next port, where its own host may be
            return web.json_response({"idle": True}, status=503, headers=headers)
        asked = int(query["try"]) if query.get("try", "").isdecimal() else 1
        try:
            status, answer = await asyncio.get_running_loop().run_in_executor(
                self.asks, ask_, query["page"], query.get("title", ""), origin, asked,
                query.get("waiting") == "prompt", int(pid) if pid.isdecimal() else None)
        except Exception as error:
            log.warning("connect: %s", type(error).__name__)
            status, answer = 503, {"error": "starting"}
        return web.json_response(answer, status=status, headers=headers)

    async def _api(self, request: web.Request) -> web.Response:
        given, command = request.headers.get("Authorization", "").encode(), request.match_info["command"]
        ours = command in BUTTONS and secrets.compare_digest(given, f"Bearer {self.view}".encode())
        if not ours and not secrets.compare_digest(given, f"Bearer {self.token}".encode()):
            return web.json_response({"error": "wrong_token"}, status=401)
        body = await request.json()
        if ours:  # a button is for the game that is open, and it is not the agent
            if not self.link:
                return web.json_response(HostError("No game plugged in.", "taketurn-host open").answer)
            answered = self.engine.answered
            body["project"] = str(self.link.project.folder)
        if command == "trust" and not ours:  # an agent has the commands' token. Only a person presses a button
            return web.json_response(HostError("Only the player can allow a game's tools.", "taketurn-host package trust, at a terminal").answer)
        if command == "version":  # how a command finds out that we are here
            return web.json_response({"ok": True, "data": __version__})
        if command == "where":  # how another host finds out what it must leave alone
            return web.json_response({"ok": True, "data": await asyncio.get_running_loop().run_in_executor(self.asks, self._where)})
        if command == "progress":  # of an export. It is no command of its own, so it takes no turn
            return web.json_response({"ok": True, "data": {"said": progress(filming) if (filming := self.filming) else None}})
        if command == "shutdown":
            found = await asyncio.get_running_loop().run_in_executor(
                self.asks, self._answer, "shutdown", self._leave, bool(body.get("args", {}).get("game")))
            self.stopping.set()  # also when that went wrong
            return web.json_response(found)
        loop = asyncio.get_running_loop()
        found = await loop.run_in_executor(  # to wait is no turn: what it waits for needs one
            self.asks if command in NO_TURN else self.commands, self._answer, command, self._begin, command, Path(body["project"]), body.get("args", {}))
        if callable(found):  # it goes on for a while, and other commands need their turn
            found = await loop.run_in_executor(self.asks, self._answer, command, found)
        if ours and self.engine:
            self.engine.answered = answered
        return web.json_response(found)

    # Our own window

    async def _page(self, request: web.Request) -> web.Response:
        return self._send(f"{request.path[1:] or 'index'}.html")

    async def _file(self, request: web.Request) -> web.Response:
        return self._send(request.match_info["file"])

    def _send(self, name: str) -> web.Response:
        """One of the window's files. They hold nothing secret, so they need no token."""
        file = window_file(name)
        if not file:
            return web.Response(status=404)
        return web.Response(body=file.read_bytes(), content_type=KINDS[file.suffix], charset="utf-8",
                            headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})

    async def _live(self, request: web.Request) -> web.StreamResponse:
        given = request.query.get("token", "").encode()
        # A page of someone else's can open a socket to us. Its Origin gives it away, and it has no token.
        if request.headers.get("Origin") != f"http://127.0.0.1:{self.port}" or not (
                secrets.compare_digest(given, self.view.encode())):
            return web.json_response({"error": "wrong_token"}, status=401)
        socket = web.WebSocketResponse(heartbeat=20)
        await socket.prepare(request)
        page = self.feed.join()

        async def talk() -> None:
            while (text := await page.get()) is not None:
                await socket.send_str(text)
            await socket.close(code=WSCloseCode.GOING_AWAY)

        talking = asyncio.create_task(talk())
        try:
            async for _ in socket:  # the page has nothing to say. This ends when it goes
                pass
        finally:
            self.feed.pages.discard(page)
            talking.cancel()
        return socket

    async def _look(self) -> None:
        """Four times a second, how things stand. The state is read here only while no script plays."""
        while True:
            if self.feed.pages or self.match.live and self.link and self.link.game:
                try:
                    now = await asyncio.get_running_loop().run_in_executor(self.asks, self._status)
                except Exception as error:
                    log.info("status: %s", type(error).__name__)
                else:
                    if now != self.said:
                        self.said = now
                        self.feed.put("status", **now)
            await asyncio.sleep(0.25)

    def _status(self) -> dict:
        link, engine = self.link, self.engine
        now = {"plugged": False, "problem": None, "sees": [], "acts": "driver", "playing": False}
        if not link or not engine:
            return now
        now |= {"acts": engine.acts or link.project.config().get("acts") or "driver", "name": self._name(),
                "paused": engine.paused, "error": engine.script_error, "writing": bool(engine.writing),
                "waiting": self._waiting(engine), "keys": bool(link.project.config().get("keys")),
                "caps": caps(link.project.config()),
                "corner": link.project.config().get("display", {}).get("corner", "left")}
        game, fight = link.game, engine.fight
        now["playing"] = bool(fight) or engine.again_at is not None
        if not game or fight and fight.lost_at is not None:
            failure = link.failure()
            now["problem"] = failure.answer["error"] if failure else None
            now["lost"] = bool(link.page) or bool(fight)
            now["refused"] = link.refused[0] if link.refused and not link.page else None
            return now
        now |= {"plugged": True, "connectTries": game.page.tries, "about": self._about(game),
                "minimized": self._minimized(link)}
        if fight:
            now |= {"held": fight.held_since is not None, "control": fight.control, "slowReads": fight.slow_reads}
        elif not engine.playing_back:
            self.match.see(state := link.call("get_state"))
            now |= {"held": bool(state.get("held")), "control": state.get("control", "script"), "sees": sees(state)}
        return now

    def _minimized(self, link: Link) -> bool:
        """To ask Windows takes a few ms, so once a second is enough."""
        if time.monotonic() - self.checked > 1:
            self.checked, self.small = time.monotonic(), link.minimized()
        return self.small

    def _name(self) -> str | None:
        return self.link.game.about["name"] if self.link and self.link.game else None

    @staticmethod
    def _about(game) -> dict:
        """What the game says of its own values: which count as low, and the words for a person."""
        keep = ("low", "label", "says", "show")
        found = {name: {key: one[key] for key in keep if key in one}
                 for name, one in game.about.get("about", {}).items() if isinstance(one, dict)}
        return {name: one for name, one in found.items() if one}

    @staticmethod
    def _waiting(engine: Engine) -> float | None:
        """Since when an agent has had its answer and has not saved yet."""
        plan = engine.plan
        live = plan and plan.live and not plan.done.is_set()
        return round(engine.answered, 1) if live and engine.answered else None

    def show(self, view: str = "", demo: str = "", web_fonts: bool = False, at: tuple | None = None,
             bits: int = 0, scale: int = 2, script: float = 0, name: str = "") -> str:
        """Open one view of the window. Answers its title. A film view is drawn at scale times its size.
        bits: the height of a clock painted under it, for a recorder. script: the second of the fight when a
        film's words come to the script: `side` brings it forward, `stack` goes from its lit rule alone to all of it.
        name: a second window of a view that may be open already, by another name."""
        chrome = system.find_chrome()
        if not chrome:
            raise HostError(*NO_CHROME)
        title = f"TakeTurn {f'demo {demo}' if demo else view}".strip()
        name = name or (f"demo {demo}" if demo else view)
        if (old := self.windows.get(name)) and old.poll() is None:
            if not view and not demo:
                return title  # it is there already
            system.stop(old)
        given = {"token": self.view, **({"film": view, "scale": scale} if view else {}), **({"demo": demo} if demo else {}),
                 **({"fonts": "web"} if web_fonts else {}), **({"bits": bits} if bits else {}), **({"script": script} if script else {})}
        address = f"http://127.0.0.1:{self.port}/{PLACES.get(view, '')}?{urlencode(given)}"
        wide, high = (size * (scale if view else 1) for size in VIEWS[view])
        profile = self.place / "window" / (name.replace(" ", "-") or "main")
        profile.mkdir(parents=True, exist_ok=True)
        self.windows[name] = system.start(
            [chrome, f"--app={address}", f"--user-data-dir={profile}", *PLAIN, "--no-default-browser-check",
             f"--window-size={wide + 16},{high + bits + 39}", *(["--force-device-scale-factor=1"] if view else []),
             *([f"--window-position={at[0]},{at[1]}"] if at else []), "--disable-backgrounding-occluded-windows",
             "--disable-renderer-backgrounding", "--disable-features=CalculateNativeWinOcclusion"],
            self.place / "window.log")
        return title

    # The commands

    def run(self, command: str, folder: Path, args: dict) -> dict:
        found = self._answer(command, self._begin, command, folder, args)
        return self._answer(command, found) if callable(found) else found

    def _begin(self, command: str, folder: Path, args: dict):
        """Do a command. A long one answers a function that waits for its end."""
        if command == "add-endpoint":
            return add_endpoint(Path(args["folder"]), args.get("for"))
        soaking = self.soak and not self.soak.done.is_set()
        ours = not self.link or self.link.project.folder == folder  # another project hears from _use whose it is
        if soaking and ours and command in {*PAINTS_OVER, "watch", "round", "export"}:  # it would slow every fight down
            raise HostError(f"A soak is running: {soak.progress(self.soak.report())}", SOAKING)
        if self.engine and command in PAINTS_OVER:
            self.engine.wait_for_picture()
        if command == "open":
            views = [view for view in (args.get("film") or "").split(",") if view]
            if unknown := [view for view in views if view not in VIEWS]:
                raise HostError(f'There is no view called "{unknown[0]}". There are: {", ".join(list(VIEWS)[1:])}.',
                                "taketurn-host open --film side")
            if args.get("input") == "off":
                views = [view for view in views if view not in ("input", "keys")]
            elif views and not {"input", "keys"} & set(views):
                views.append("input")  # on in every recording
            if args.get("sign_in"):
                if self._who(folder, args.get("who")) == "player":
                    return self.sign_in(folder, args.get("url"), args.get("browser"))
            return self.open(folder, args.get("url"), views or [""] * bool(self.window and system.find_chrome()), args.get("browser"),
                             args.get("who"), bool(args.get("sign_in")), sound=bool(args.get("sound")))
        if command == "browser":
            if args.get("name"):
                browsers.choose(self.home, args["name"])
            open_ = {"open": self.surface.browser, "version": self.surface.version} if self.surface and self.surface.browser and self.surface.poll() is None else {}
            return browsers.about(self.home) | open_
        if command == "demo":
            return {"title": self.show(demo=args["state"])}
        if command == "commentary":
            return self.match.change(args)
        if command == "trust":
            return self._trust(args.get("sha256"))
        if command in LIVE:
            return self._live_command(folder, command, args)
        if command == "results":
            return self.watcher.results(**args)
        link = self._use(folder)
        if command == "soak":
            return self._soak(folder, args)
        if soaking and command == "stop":
            return self.soak.stop()
        if command == "watch":
            return self.watcher.turn(args)
        if command == "round":
            # A save in the middle of it makes it worth nothing, and its own round comes next
            return self.watcher.play(args.get("name")) or (lambda: self.watcher.results(self.watcher.last))
        if command == "stop":
            self.halt.set()
        if command in ("run", "acts") and (args.get("acts") or self.engine.acts or link.project.config().get("acts") or "driver") != "driver":
            if first := next((one for one in self._others() if one["keys"]), None):
                raise HostError(f"The game of {first['project']} is played with real keys now, and they go to the window in front.",
                                "wait for it, or play this one without them: taketurn-host run --acts driver")
        if command in PLAY:
            return PLAY[command](self.engine, args)
        if command == "record":
            link.wait_for_game()
            return record(self, args)
        if command == "export":  # it films in a Chrome of its own, so no game has to be open
            return export(self, args)
        if command == "state" and args.get("picture"):
            if seen := self._picture():
                return {"picture": seen}
            raise HostError("I get no picture of the game's window: it is closed or minimized.", "taketurn-host open")
        if command == "check":  # it resets the game
            self.engine.stop()
            ours = link.url and self.surface and self.surface.poll() is None  # and not one that somebody started since
            same = {"browser": self.surface.browser, "who": "agent" if self.account else "player"} if ours and self.surface.browser else {}
            return COMMANDS[command](link, args, partial(self.open, folder, link.url, **same) if ours else None, self._printed)
        if command == "preflight":
            return self._preflight(link)
        if command == "do":
            self._lobby(link, args.get("action"))
            return self._do(link, args)
        if command in COMMANDS:
            found = COMMANDS[command](link, args)
            return self._described(found) if command == "describe" and link.game else found
        raise HostError(f'I have no command "{command}".', "taketurn-host --help")

    def _do(self, link: Link, args: dict) -> dict:
        try:
            found = COMMANDS["do"](link, args)
        except HostError as error:
            self.match.did(args.get("action"), args.get("args") or {}, error.answer["error"])
            raise
        self.match.did(args.get("action"), args.get("args") or {})
        return found

    def _live_command(self, folder: Path, command: str, args: dict):
        """What an agent asks and says while a match is on. Other commands go on meanwhile."""
        link, engine = self.link, self.engine
        if not link or not engine or link.project.folder != folder:
            raise HostError("No game plugged in.", "taketurn-host open")

        def look() -> dict:
            if self.link is not link:
                raise HostError("Another command opened a game meanwhile.", "taketurn-host open")
            fight = engine.fight
            return fight.state if fight and fight.state else link.call("get_state")  # a run that began just now has read nothing yet

        self.match.use(game := link.wait_for_game(), link.project.config())
        if command == "wait":
            return self.match.wait(look, args.get("seconds"))
        if command == "predict":
            return self.match.predict(args, look())
        if command == "resolve":
            return self.match.resolve(args)
        if command == "tool":
            state = look()
            self.match.see(state)
            return tools.run(game.package, self.match.allowed, args.get("name"), args.get("args") or {}, state, self.match.before, folder)
        said = self.match.comment(args.get("line"))
        how = game.package.parts.get("playbook", {}).get("speak") if game.package else None
        if how and how["action"] in game.about.get("actions", {}):  # the game shows such a line too
            try:
                link.call(how["action"], {how["arg"]: said})
            except HostError as error:
                log.info("the game did not take the comment: %s", error)
        return {"said": said}

    def _trust(self, sha256) -> dict:
        """The button in our window. It names the package that it showed, so a game that changed meanwhile gets no yes."""
        package = self.match.package
        if not package or package.sha256 != sha256:
            raise HostError("Another package is open now.", "look at the window again")
        self.match.allowed.add(package.says())
        self.match.ask()
        return {"allowed": package.name}

    @staticmethod
    def _preflight(link: Link) -> dict:
        """What the game needs, and if it is there."""
        state = link.call("get_state")  # first: a game that was closed just now is still in our list
        package = link.wait_for_game().package
        found = preflight.look(package.parts.get("requires", {}), state, link.project.folder) if package else []
        return {"ready": all(one["ok"] for one in found), "checked": found}

    def _lobby(self, link: Link, action) -> None:
        """The timer of a lobby starts only when this computer has all that the game needs. The player can turn this off."""
        package = link.game.package if link.game else None
        if not package or package.parts.get("lobby", {}).get("action") != action or link.project.config().get("preflight") is False:
            return
        if not (found := self._preflight(link))["ready"]:
            raise HostError(f"I did not do {action}: it starts the lobby timer, and something is missing. " + " ".join(
                f"{one}." for one in preflight.missing(found["checked"])), 'fix that, then the same once more. To go on without it: "preflight": false '
                "in taketurn.json")

    def _described(self, found: dict) -> dict:
        """With how this game is played, and what its package has to say. An agent that plays live needs no words on scripts."""
        self.match.use(self.link.game, self.link.project.config())
        if self.match.live:
            found = {key: one for key, one in found.items() if key not in ("rules", "seeds")}
        return found | self.match.says()

    def _soak(self, folder: Path, args: dict) -> dict:
        """Start one, or say how one went. It answers at once: a soak takes hours, and `report` follows it."""
        now = self.soak if self.soak and not self.soak.done.is_set() else None
        if id_ := args.get("report"):
            if now and id_ in ("last", now.head["id"]):
                return {key: value for key, value in now.report().items() if key != "fights"} | {"folder": str(now.place)}
            return {key: value for key, value in soak.report(folder, id_).items() if key != "fights"}
        if now:
            raise HostError(f"A soak is running: {soak.progress(now.report())}", SOAKING)
        by_field(self.link.project.config(), "A soak")
        new = soak.Soak(self, folder, args)
        self.engine.stop()
        self.soak = new  # before its first window opens: that page asks for us
        return new.begin()

    def _answer(self, command: str, work, *args):
        try:
            data = work(*args)
            if callable(data):
                return data
        except HostError as error:
            answer = error.answer
        except Exception as error:
            log.exception("%s", command)
            answer = HostError(f"Something broke in the host: {type(error).__name__}.",
                               f"look at the end of {self.place / 'host.log'}").answer
        else:
            answer = {"ok": True, "data": data}
            if command == "do" and args[-1].get("state"):
                time.sleep(DONE)
                try:
                    answer["state"] = self.link.call("get_state")
                except HostError as error:  # the action itself went well
                    log.info("no state after it: %s", error)
                    answer["state"] = None
            if command == "state" and self.engine and not (args[-1] or {}).get("n"):
                if one := self.engine.standing():
                    answer["attempt"] = one
                if news := self.match.tell():
                    answer["news"] = news
                if self._name() and not args[-1].get("path"):
                    answer["open"] = {"name": self._name(), "address": self.link.url, **self._account()}
        if "connectTries" not in answer:
            page = self.link.page if self.link else None
            answer["connectTries"] = page.tries if page else 0
        if self.engine:
            self.engine.answered = time.time()
        return answer

    def _use(self, folder: Path, switch: bool = False, url: str | None = None, program: Path | None = None) -> Link:
        """The connection for this project. One project at a time, and only open switches: any other command
        typed in the wrong folder must not close the game that is running. Open itself leaves a game alone that is in use, and says
        `beside`: then the command starts a host for this project alone. url and program: the game that open is for."""
        if self.link and self.link.project.folder != folder and not switch:
            raise HostError(f"The game that is open belongs to {self.link.project.folder}.", "taketurn-host open")
        if self.link and self.link.project.folder != folder and ((doing := self._busy()) or self._lately()):
            wrong = self._apart(folder, url, program, [self._where()])
            if not wrong:
                raise HostError(f"The game of {self.link.project.folder} is open, and it is in use{f': {doing}' if doing else ''}.",
                                "the same once more", beside=str(self.link.project.folder))
            if doing:  # else that game can go, as nothing plays
                raise wrong
        if not self.link or self.link.project.folder != folder:
            self._unplug()
            self.watcher.off()
            self.watcher = Watcher(self)
            self.link = Link(Project(folder, self.home), self.waits)
            self.feed.forget()
            self.said = {}
            self.engine = Engine(self.link, self.feed)
            self.engine.match = self.match = Match(self.feed, self.home, self.engine.note, folder)
            self.match.show()
        self.used = time.monotonic()
        return self.link

    def _lately(self) -> bool:
        """Nothing plays, and yet somebody works with the open game: it was used a moment ago, or its tests are watched."""
        return bool(self.link and self.link.game) and (self.watcher.on or time.monotonic() - max(self.used, self.engine.played) < LATELY)

    def _where(self) -> dict:
        """What another host must know of this one."""
        link, engine = self.link, self.engine
        return {"port": self.port, "project": str(link.project.folder) if link else None, "url": link.url if link else None,
                "keys": bool(engine and engine.at_the_keys())}

    def _others(self) -> list[dict]:
        """The other hosts of this user that have a game now, each in its own words."""
        there = [at for at in (self.home, *(file.parent for file in self.home.glob("*/host/host.json"))) if at != self.place and runs(at)]
        said = [ask("where", {}, 2, at) for at in there]
        return [one["data"] for one in said if one and one["ok"] and one["data"]["project"]]

    def _apart(self, folder: Path, url: str | None, program: Path | None, others: list[dict]) -> HostError | None:
        """Why this game cannot be open beside those, or None. Each reason would end or mix up a game that is open already."""
        for one in others:
            if one["keys"]:
                return HostError(f"The game of {one['project']} is played with real keys now. They go to the window in front, so a second game "
                                 "would stop it.", "wait for it. Or play that one without real keys: taketurn-host acts driver, in its folder")
        if not program and url and (same := next((one for one in others if one["url"] and same_server(url, one["url"])), None)):
            return HostError(f"{url} is the address of the game of {same['project']}, and that one is open.",
                             'start this game on another port, such as 5174, and put that address in "url" and the port in "start" in taketurn.json')
        if not any(one["port"] <= self.port for one in others):  # a game that looks for its host by itself finds us first
            return None
        if not url:
            return HostError(f"The game of {others[0]['project']} is open too, and a game that you start by hand could join that one's host.",
                             "taketurn-host open with this game's address, such as http://localhost:5174")
        if not program and (has := endpoint_in(folder)) and "taketurn_port" not in (folder / has).read_text(encoding="utf-8", errors="replace"):
            return HostError(f"The game of {others[0]['project']} is open too, and {has} is from before two games could be.",
                             f"taketurn-host add-endpoint {folder}, then the same once more")
        return None

    def _busy(self) -> str | None:
        """What another project's open would end: a run, a replay, a video, a soak or a live match. None when nothing plays."""
        if self.soak and not self.soak.done.is_set():
            return "a soak is running"
        if self.recording.locked():
            return "a video is being made"
        if doing := self.engine and self.engine.busy():
            return doing
        book = self.match.book  # there while an agent plays by hand. It ends with the match, and a game that is gone has no player
        return "an agent plays a match live" if book and book.result == "playing" and self.link and self.link.game else None

    def _unplug(self) -> None:
        if self.soak:
            self.soak.close()
            self.soak = None
        self.match.close()
        if self.engine:
            self.engine.close()
            self.engine = None
        if self.link:
            self.link.let_go()
        self._shut()
        if self.game:
            system.stop(self.game)
        self.game = None
        if self.link:
            link, self.link = self.link, None
            link.close()

    def _shut(self) -> None:
        """Close the game's window, and wait until its browser has saved what it has to."""
        surface, account, self.surface, self.account = self.surface, self.account, None, None
        if surface:
            surface.stop()
            if account:
                account.closed(well=surface.poll() == 0)

    def _who(self, folder: Path, asked: str | None) -> str:
        """Whose account plays: what the command says, or else the project, or else the player's."""
        who = asked or Project(folder, self.home).config().get("account", "player")
        if who not in agents.WHO:
            raise HostError(f"The game is played as {' or '.join(agents.WHO)}.", "taketurn-host open --as player")
        return who

    def _account(self) -> dict:
        """The agent's account, while it plays with that. In the player's there is nothing to say: we do not look who that is."""
        return {"account": f"@@{self.account.name}"} if self.account and self.surface else {}

    def open(self, folder: Path, url: str | None, views: list[str] | None = None, browser: str | None = None, who: str | None = None,
             again: bool = False, sound: bool | None = None) -> dict | Callable[[], dict]:
        """Open the game. views: our own windows, which open first, so that the game ends up in front of them. who: player or agent.
        again: the agent signs in anew. sound: None when we open it once more by ourselves, and then it is as it was opened. With no
        address, answers a function that waits for a game that somebody starts by hand."""
        given = url or Project(folder, self.home).config().get("url")
        program = game_program(folder, given)
        its = browsers.pick(self.home, browser)
        if given and not program and (wrong := its.missing()):
            raise wrong
        if wrong := self._apart(folder, given, program, self._others()):
            raise wrong
        account = None
        if self._who(folder, who) == "agent":
            if program or not given:
                raise HostError("Only a web game can be played with an account of the agent's own.", "taketurn-host open --as player")
            account = agents.Account(self.home, given)
        left = self.link.project.folder if self.link else folder
        link = self._use(folder, True, given, program)
        config = link.project.config()
        url = url or config.get("url")
        if not url:  # somebody starts it by hand, and it finds us
            self._show_all(views, link)
            joined = partial(self._joined, link, config.get("wait", self.waits.join), left if left != folder else None)
            return joined() if link.game else joined
        if not program:
            if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
                raise HostError(f"{url} is not an address I can open.", "taketurn-host open http://localhost:5173")
            self._wait_for_address(url, config.get("start"), link)

        self.engine.stop()
        link.sound = link.sound if sound is None else sound
        link.url, link.address = url, "" if program else switches(url)
        link.program = program.name.lower() if program else ""
        if self.surface:  # one window for the game, not one for each open
            link.let_go()
            self._shut()
        self.account, link.saved, link.door = account, agents.root(self.home) if account else self.home, ""
        if account:
            profile = its.profile_for(link.saved, url)
            link.door = account.door(profile, with_taketurn(url, os.environ.get("TAKETURN_PORT")), again)
        new = bool(link.door)
        self._show_all(views, link)
        file = link.project.data / "game.log"
        self.log_was = file.stat().st_size if file.is_file() else 0
        began = time.monotonic()
        self.surface = start_game(link, url, program=program, browser=its)
        try:
            game = wait_for_page(link, url, began)
        except HostError as error:
            if not program and not link.field and "did not connect" in error.answer["error"] and (wrong := page_error(url)):
                error.answer |= {"error": f"{error.answer['error']} The page has an error: {wrong}", "pageError": wrong,
                                 "try": "fix that error, then taketurn-host open"}
            if seen := self._picture():  # a page that never connects may show why
                error.answer |= {"error": f"{error.answer['error']} What its window shows: {seen}", "picture": seen}
            if new and not (link.field and link.field.spoke):
                error.answer |= {"error": f"{error.answer['error']} I was signing in as @@{account.name} there.",
                                 "try": f"look at the game's window. If it asks, press Sign in as @@{account.name}. Then taketurn-host open --as agent --sign-in"}
            raise
        finally:
            if new and (link.game or link.field and link.field.spoke):
                account.entered = True
        return self._opened(game, left if left != folder else None)

    def sign_in(self, folder: Path, url: str | None, browser: str | None = None) -> dict:
        """Open the game's site for the player alone, with the saved browser that open uses later. The player does the rest by hand."""
        config, its = Project(folder, self.home).config(), browsers.pick(self.home, browser)
        url = url or config.get("url")
        if config.get("link") != "field" and its.name == "chrome":
            raise HostError("Only a game that is played through its text field needs this.", "sign in in the game's own window: taketurn-host open")
        if not url or urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
            raise HostError("I need the game's address for that.", "taketurn-host open https://the.game --sign-in")
        if wrong := its.missing():
            raise wrong
        if wrong := self._apart(folder, url, None, self._others()):
            raise wrong
        link = self._use(folder, True, url)
        self.engine.stop()
        link.let_go()
        self._shut()  # the one before has the saved browser
        if self.signing and its.name != "chrome":
            self.signing.stop()
        self.signing = its.sign_in(link, url)
        return {"signIn": origin_of(url).lower()}

    def _joined(self, link: Link, wait: float, left: Path | None) -> dict:
        """The game that somebody starts by hand, once it has found us."""
        began = time.monotonic()
        while not link.game:
            if self.link is not link or link.url:
                raise HostError("Another command opened a game meanwhile.", "taketurn-host state")
            if failure := link.failure(began):
                raise failure
            if time.monotonic() - began > wait:
                raise HostError(f"I do not know the game's address, and no game joined by itself in {wait:g} s.",
                                "taketurn-host open http://localhost:5173, or start your game with ?taketurn=1 as one of its words")
            time.sleep(0.02)
        return self._opened(link.game, left)

    def _printed(self) -> list[str]:
        """The last lines of the game's own program, when we started it."""
        file = self.link.project.data / "game.log"
        return last_lines(file, self.log_was) if self.link.program and file.is_file() else []

    def _picture(self) -> str | None:
        """A picture of the game's window as it is now, also when its page never connected. Answers its path in the project."""
        link = self.link
        if link and link.game:
            handle = link.game.page.handle
        elif link and self.surface and self.surface.handle:
            handle = self.surface.handle if link.page and link.page.handle == self.surface.handle else None  # it never was the game, so look at nothing
        elif link and self.surface:
            try:
                its = [one for one in link.windows.enumerate_windows() if one.process_id == self.surface.pid and one.title]
            except TakeTurnError:
                its = []
            handle = its[0].handle if its else None
        else:
            handle = None
        seen = link.glance(handle) if handle else None
        if not seen:
            return None
        self.engine.shelf.open()
        file = self.engine.shelf.root / "window.png"
        file.write_bytes(encode_png(seen))
        return file.relative_to(link.project.folder).as_posix()

    def _leave(self, game: bool) -> dict:
        """Before we go: what stays behind. We close what we started. A game that somebody started by hand stays open, unless
        they ask with --game, and then it is asked and never forced: it may have something to save."""
        link, found = self.link, {}
        if not link or not self.engine:
            return found
        self.engine.stop()  # no key may stay down
        if link.program and self.surface:
            self.surface.stop()
        page = link.page
        if page and page.pid and self._stands(page):
            if game:
                system.ask_to_close(page.pid)
                until = time.monotonic() + 5
                while self._stands(page) and time.monotonic() < until:
                    time.sleep(0.1)
            found = {"game": self._name() or page.title, "closed": not self._stands(page), "asked": game}
        if self.game and self.game.poll() is not None and link.url and answers(link.url):  # such as docker compose up -d
            found["server"] = link.url
        return found

    def _stands(self, page) -> bool:
        """The very window that connected is still there, and still belongs to the program that gave its number."""
        return any(one.handle == page.handle and one.process_id == page.pid for one in self.link.windows.enumerate_windows())

    def _show_all(self, views: list[str] | None, link: Link) -> None:
        """Open our own windows, and wait a moment until each stands on the screen."""
        titles, until = [self.show(view) for view in views or []], time.monotonic() + 3
        while titles and time.monotonic() < until and not self.stopping.is_set():
            try:
                titles = [title for title in titles if not link.tt.window.find_windows(title_contains=title)]
            except TakeTurnError:
                return
            time.sleep(0.05)

    def _opened(self, game, left: Path | None) -> dict:
        self.feed.put("hello", game=game.about["name"], about=self._about(game))
        self.engine.shelf.keep_about(game.about)
        self.match.use(game, self.link.project.config())
        self.match.fresh()
        self.engine.shelf.keep_mode(self.match.mode)
        keys = (self.engine.acts or self.link.project.config().get("acts") or "driver") != "driver"
        return {"name": game.about["name"], "sees": sees(self.link.call("get_state")), "connectTries": game.page.tries, "package": game.packed,
                "mode": self.match.mode, **self._browser(), **self._account(), **({"missing": missing} if (missing := preflight.missing(self._preflight(self.link)["checked"])) else {}),
                "switchedFrom": str(left) if left else None, "behind": keys and not self.link.in_front(game.page)}

    def _browser(self) -> dict:
        one = self.surface
        return {"browser": {"name": one.browser, "version": one.version}, "sound": self.link.sound} if one and one.browser else {}

    def _wait_for_address(self, url: str, start: str | None, link: Link) -> None:
        if answers(url):
            return
        if not start:
            raise HostError(f"Nothing is running at {url}.", "npm run dev")
        if self.game:
            system.stop(self.game)
        file = link.project.data / "start.log"
        was = file.stat().st_size if file.is_file() else 0
        self.game, began, ended = system.start(start, file, link.project.folder), time.monotonic(), None
        until = began + self.waits.start
        while not answers(url):
            if ended is None and (code := self.game.poll()) is not None:
                ended = time.monotonic() - began
                until = time.monotonic() + (1 if code else self.waits.left)  # it may have put a server in the background
            if time.monotonic() > until:
                break
            time.sleep(0.2)
        else:
            return
        how = f"The start command still runs, after {self.waits.start:g} s" if ended is None else \
            f"The start command ended after {ended:.1f} s, with exit code {self.game.returncode}"
        lines = "\n".join(f"  {line}" for line in last_lines(file, was))
        said = f"{how}. Its last lines:\n{lines}" if lines else f"{how}, and it printed nothing."
        raise HostError(f"Nothing is running at {url}. {said}", f"{start}, and look at the address it names. All it printed: {file}")


def last_lines(file: Path, since: int, most: int = 8) -> list[str]:
    """The end of a log, without colors. since: where this run began in it."""
    text = re.sub(r"\x1b\[[\d;?]*[A-Za-z]", "", file.read_bytes()[since:].decode("utf-8", "replace"))
    return [one.rstrip()[:200] for one in text.splitlines() if one.strip()][-most:]


def window_file(name: str) -> Path | None:
    """A file of the window, by its plain name. The brand's files and the fonts come from assets/ while we are in the repository."""
    if Path(name).name != name or Path(name).suffix not in KINDS:
        return None
    brand = Path(__file__).parents[2] / "assets" / "brand"
    fonts = Path(__file__).parents[2] / "assets" / "fonts"
    return next((file for file in (PAGES / name, brand / name, fonts / name) if file.is_file()), None)


def same_server(one: str, two: str) -> bool:
    """Both addresses are of one port on this computer, by whatever name."""
    places = [(urlsplit(url).port or 80) if LOCAL.fullmatch(origin_of(url)) else None for url in (one, two)]
    return places[0] is not None and places[0] == places[1]


def answers(url: str) -> bool:
    """True when something listens at this address."""
    parts = urlsplit(url)
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
        # Windows takes 2 s to say that a local port is closed. An open one answers in under 1 ms.
        timeout = 0.5 if LOCAL.fullmatch(origin_of(url)) else 5
        socket.create_connection((parts.hostname, port), timeout).close()
        return True
    except (OSError, ValueError):
        return False


async def serve(host: Host) -> None:
    await host.start()
    os.environ["TAKETURN_PORT"] = str(host.port)  # a program that we start asks us, and no other host
    try:
        await host.stopping.wait()
    finally:
        await host.stop()


def main(own: str | None = None) -> int:
    """own: serve this project alone, beside a host that is in use."""
    system.see_real_pixels()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        home, port = system.data_folder(), system.given_port()
    except HostError as error:
        print(json.dumps(error.answer), file=sys.stderr)
        return 1
    place = own_host(Path(own), home) if own else home
    place.mkdir(parents=True, exist_ok=True)
    os.environ["TAKETURN_HOST_DATA"] = str(home)  # and a command that such a program types finds us too

    async def run() -> None:
        await serve(Host(home, window=True, port=None if own else port, place=place))

    try:
        asyncio.run(run())
    except HostError as error:
        print(json.dumps(error.answer), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        pass
    return 0

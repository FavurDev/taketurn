"""`export`: one finished clip from saved attempts, alone or two side by side. https://taketurn.favur.dev/docs/howto.md.

The host films them itself and does not use the library's own MP4 export (`tt.runs.export_mp4`). Each run
plays again from its tape in a Chrome with no window, and that page's clock moves one step for each frame. So two runs
stay in step, a slow PC changes nothing, and the same command makes the same frames again. All the runs, in all the shapes,
are filmed at the same time. The rest is done for one shape after the other.
"""

import base64
import contextlib
import json
import math
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from taketurn_host import sign, story, system
from taketurn_host.attempts import NO_RECORDING
from taketurn_host.live import caps, key_of
from taketurn_host.project import HostError, by_field
from taketurn_host.record import INK, INPUT, QUIET, Box, ffmpeg

SIZES = {"wide": (1920, 1080), "tall": (1080, 1920), "near-square": (1080, 1350)}
PRESETS = {None: ("wide", "tall"), "x": ("near-square",), "social": ("tall",), "github": ("wide",)}
GITHUB = 9_500_000  # bytes. GitHub takes a video of up to 10 MB
FPS = 60  # the page's clock moves one of these a frame
ENDING = 4 * FPS  # frames after the end, or fewer when the game stands still
PLATE = (1000, 250)
ENDED = {"won": "Won", "died": "Lost"}
# Drawn with Vulkan, a frame is the same to the last bit each time. With Direct3D a few pixels differ by one level of 255
EXACT = "--use-angle=vulkan"
# A picture comes as soon as it is drawn, and not at the next 60th of a second of a screen that nobody sees. The pixels are the same
AT_ONCE = ("--disable-gpu-vsync", "--disable-frame-rate-limit")

# Runs in the game's page before its own code. The endpoint finds a make-believe host here, so no other host is asked
CLOCK = """{
let now = 1000, count = 0, luck = 1, line, id = 1;
const asked = new Map(), waiting = new Map(), since = new WeakMap(), real = fetch, Real = WebSocket;
const canvas = HTMLCanvasElement.prototype, draw = canvas.getContext, lost = () => { film.lost = true; };
canvas.getContext = function (...how) {
  for (const kind of ["contextlost", "webglcontextlost"]) this.addEventListener(kind, lost);
  return draw.apply(this, how);
};
performance.now = () => now;
Math.random = () => (luck = (luck * 16807) % 2147483647) / 2147483647;
requestAnimationFrame = (go) => (asked.set(++count, go), count);
cancelAnimationFrame = (n) => void asked.delete(n);
fetch = (to, ...more) => /^http:\\/\\/127\\.0\\.0\\.1:\\d+\\/connect\\?/.test(to)
  ? Promise.resolve({ json: async () => ({ url: "film:", session: "film", token: "film" }) }) : real(to, ...more);
WebSocket = class extends Real { constructor(to, ...more) {
  // An agent may save the game's code while it is filmed. Vite would load the page again, so its line stays dead
  if (String(more[0]).startsWith("vite-")) return Object.assign(new EventTarget(), { close() {}, send() {} });
  if (to !== "film:") return super(to, ...more);
  setTimeout(() => line.onopen());
  return line = { close() {}, send(text) {
    const said = JSON.parse(text);
    if (said.method === "taketurn/register") line.onmessage({ data: '{"id":1,"result":{"status":"registered"}}' }), film.joined = true;
    else waiting.get(said.id)(said);
  } };
} };
// Chrome does not draw a canvas under a solid panel. With Vulkan it then leaves that hole upside down, as a black box. It does
// not for a canvas that may get a filter, and all other pixels stay the same
document.addEventListener("DOMContentLoaded", () => document.head.append(
  Object.assign(document.createElement("style"), { textContent: "canvas { will-change: filter }" })));
window.film = {
  joined: false,
  lost: false,
  tick() {
    now += 1000 / 60;
    const all = [...asked.values()]; asked.clear();
    for (const go of all) go(now);
    for (const one of document.getAnimations()) {
      if (!since.has(one)) since.set(one, now), one.pause();
      one.currentTime = now - since.get(one);
    }
  },
  call: (name, args = {}) => new Promise((go, no) => {
    waiting.set(++id, ({ result, error }) => error || result.isError ? no(new Error(error?.message ?? result.content[0].text)) : go(result.structuredContent));
    line.onmessage({ data: JSON.stringify({ id, method: "tools/call", params: { name, arguments: args } }) });
  }),
  bare() { // the end screen is for a person who plays. The clip says how it ended
    // As a rule of the page, and not on each part: a game may set its parts visible again on each frame, or add one later
    document.querySelector("canvas")?.setAttribute("data-filmed", "");
    if (document.querySelector("[data-filmed]")) document.head.append(Object.assign(document.createElement("style"),
      { textContent: "body *:not([data-filmed], :has([data-filmed])) { visibility: hidden !important }" }));
  },
};
}"""


ERRORS = """
window.__wrong = [];
addEventListener("error", (e) => __wrong.push(e.message ? `${e.message}${e.filename ? ` (${e.filename}:${e.lineno})` : ""}`
  : `${e.target.src || e.target.href} did not load`), true);
addEventListener("unhandledrejection", (e) => __wrong.push(String(e.reason?.message ?? e.reason)));
"""


def page_error(url: str, seconds: float = 5) -> str | None:
    """The first error of a web page while it loads, from a Chrome with no window. None when it has none, or no Chrome tells."""
    try:
        page = Page("about:blank", (1280, 720), before=ERRORS)
    except (HostError, OSError):
        return None
    try:
        page.ask("Page.navigate", url=url)
        return page.js("__wrong[0]") if page.wait("window.__wrong?.length > 0", seconds) else None
    except (HostError, OSError, ValueError, WebSocketException, TimeoutError):
        return None
    finally:
        page.close()


class Page:
    """One page in a Chrome of its own, with no window."""

    def __init__(self, url: str, size: tuple[int, int], before: str = "", exact: bool = False, bars: bool = False,
                 again: str = "taketurn-host export, once more"):
        """bars: with its scroll bars. again: what to try when Chrome fails."""
        chrome = system.find_chrome()
        if not chrome:
            raise HostError("I need Google Chrome and could not find it.", "install it from google.com/chrome")
        self.id, self.again, self.home = 0, again, Path(tempfile.mkdtemp(prefix="taketurn-export-"))
        self.chrome = subprocess.Popen(
            [chrome, "--headless=new", f"--user-data-dir={self.home}", "--remote-debugging-port=0", "--no-first-run",
             *["--hide-scrollbars"] * (not bars), "--mute-audio", "--force-color-profile=srgb", *AT_ONCE, *[EXACT] * exact, "about:blank"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **QUIET)
        try:
            self.line = connect(self._address(), max_size=None, compression=None)
            self.ask("Page.enable")
            self.ask("Emulation.setDeviceMetricsOverride", width=size[0], height=size[1], deviceScaleFactor=1, mobile=False)
            if before:
                self.ask("Page.addScriptToEvaluateOnNewDocument", source=before)
            self.open(url)
        except BaseException:
            self.close()
            raise

    def _address(self) -> str:
        until, file = time.monotonic() + 30, self.home / "DevToolsActivePort"
        while time.monotonic() < until:
            try:
                port = file.read_text().split("\n")[0]
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5) as answer:
                    return next(one["webSocketDebuggerUrl"] for one in json.load(answer) if one["type"] == "page")
            except (OSError, ValueError, StopIteration):
                if self.chrome.poll() is not None:
                    break
                time.sleep(0.05)
        raise HostError("Chrome did not start.", self.again)

    def open(self, url: str) -> None:
        self.ask("Page.navigate", url=url)
        self.wait(f"document.readyState === 'complete' && (location.href === 'about:blank') === {json.dumps(url == 'about:blank')}")

    def ask(self, method: str, **params) -> dict:
        self.id += 1
        self.line.send(json.dumps({"id": self.id, "method": method, "params": params}))
        while (said := json.loads(self.line.recv(timeout=120))).get("id") != self.id:
            pass
        if "error" in said:
            raise HostError(f"Chrome said: {said['error']['message']}", self.again)
        return said["result"]

    def js(self, code: str):
        said = self.ask("Runtime.evaluate", expression=code, awaitPromise=True, returnByValue=True)
        if wrong := said.get("exceptionDetails"):
            why = wrong.get("exception", {}).get("description", wrong["text"]).split("\n")[0]
            raise HostError(f"The game's page said: {why}", "taketurn-host replay, and look at the game")
        return said["result"].get("value")

    def wait(self, code: str, seconds: float = 20) -> bool:
        until = time.monotonic() + seconds
        while not (there := self.js(code)) and time.monotonic() < until:
            time.sleep(0.05)
        return bool(there)

    def shoot(self, box: Box | None = None, scale: float = 1, jpeg: bool = False) -> bytes:
        clip = {"clip": {"x": box.x, "y": box.y, "width": box.w, "height": box.h, "scale": scale}} if box else {}
        how = {"format": "jpeg", "quality": 96} if jpeg else {"format": "png"}
        return base64.b64decode(self.ask("Page.captureScreenshot", **how, **clip)["data"])

    def close(self) -> None:
        if hasattr(self, "line"):
            self.line.close()
        system.end(self.chrome)
        with contextlib.suppress(subprocess.TimeoutExpired):  # a busy PC closes it later, and the work here is done
            self.chrome.wait(20)
        shutil.rmtree(self.home, ignore_errors=True)


@dataclass
class Side:
    """One attempt in the clip."""

    n: int
    record: dict
    tape: dict
    log: list[dict]
    url: str
    ended: int = 0  # the frame of its ending
    since: float = math.inf  # when its first frame began, on the clock of time.monotonic()
    drawn: int = 0  # frames until now
    frames: int = 0  # all of them, once they are drawn
    last: bytes = b""
    rules: list[tuple[float, str, bool]] = field(default_factory=list)  # from when, which one, and is it new

    def step(self, frame: int) -> int:
        """How far the run is on this frame, in frames. The page may draw a frame or two before its first step."""
        return max(0, frame - self.ended + self.long)

    @property
    def long(self) -> int:
        """The frames it takes. A game with 20 steps a second stands on each one for three frames."""
        return round(self.tape["steps"] * FPS / story.steps_a_second(self.tape))

    def facts(self) -> dict:
        return {"n": self.n, "seed": self.tape["seed"], "hash": self.record["hash"], "result": self.record["result"],
                "seconds": self.record["seconds"]}


def can_be_exact() -> bool:
    """Does this PC draw WebGL with Vulkan?"""
    page = Page("data:text/html,<canvas>", (64, 64), exact=True)
    try:
        return bool(page.js("!!document.querySelector('canvas').getContext('webgl2')"))
    finally:
        page.close()


def progress(sides: list[Side]) -> str:
    """How far an export is, for a person who waits."""
    if all(one.frames for one in sides):
        return "Exporting. Every picture is drawn, and now they become a video."
    done, of = sum(one.drawn for one in sides), sum(one.frames or one.long + ENDING for one in sides)
    if not done:
        return "Exporting. First I play each attempt once with no picture, to see that it still ends the same."
    said, left = f"Exporting. {done:,} of about {of:,} pictures are drawn.", (time.monotonic() - min(one.since for one in sides)) * (of - done) / done
    if done < of / 20:  # too early to tell
        return said
    return f"{said} The others take about {math.ceil(left)} s, and then the video is made."


def views(shape: str, count: int) -> list[Box]:
    """Where each game goes. Two fill the frame between them, with a thin line of ink."""
    wide, high = SIZES[shape]
    if count == 1:
        return [Box(0, 0, wide, high)]
    if shape == "wide":
        half = (wide - 4) // 4 * 2
        return [Box(0, 0, half, high), Box(wide - half, 0, half, high)]
    half = (high - 4) // 4 * 2
    return [Box(0, 0, wide, half), Box(0, high - half, wide, half)]


def words_at(shape: str, view: Box, corner: str) -> tuple[Box, Box, float]:
    """The name of a view, its input display, and how large that is."""
    scale = 1 if shape == "tall" else 0.75
    w, h = round(INPUT[0] * scale), round(INPUT[1] * scale)
    x = view.x + (view.w - w - 32 if corner == "right" else 32)
    # An app covers the top of a tall screen
    return Box(view.x, view.y + (104 if shape == "tall" else 0), *PLATE), Box(x, view.y + view.h - h - 32, w, h), scale


def address(url: str, switches: str) -> str:
    """The game as that attempt played it, set up for filming."""
    parts = urlsplit(url)
    given = dict(parse_qsl(parts.query, keep_blank_values=True)) | dict(parse_qsl(switches.lstrip("?"), keep_blank_values=True))
    return urlunsplit(parts._replace(query=urlencode({**given, "film": 1, "embed": 1, "taketurn": 1})))


def export(host, args: dict) -> Callable[[], dict]:
    """Check everything that can be wrong, then answer a function that makes the clips."""
    ffmpeg()
    engine, config = host.engine, host.link.project.config()
    by_field(config, "An export")
    mine, preset = config.get("export", {}), args.get("preset")
    preset = preset or mine.get("preset")
    if preset not in PRESETS:
        raise HostError(f'There is no preset "{preset}".', "taketurn-host export --preset x")
    command, n, beside = sign.typed(args), args.get("n") or engine.newest_tape(), args.get("beside")
    if n == beside:
        raise HostError(f"Attempt {n} cannot stand beside itself.", "taketurn-host attempts")
    if not (url := config.get("url")):
        raise HostError("I do not know the game's address.", 'put "url" in taketurn.json')
    sides = [_side(engine.shelf, one, url) for one in ([n] if beside is None else [n, beside])]
    left = sorted(sides, key=lambda one: one.n)
    if mine.get("rules", True):
        for i, one in enumerate(left):
            one.rules = story.in_charge(one.log, story.sentences(left[0].log) if i else None)
    seeds = [one.tape["seed"] for one in left]
    if len(set(seeds)) > 1 and not args.get("any_seed"):
        raise HostError(f"Attempt {left[0].n} is seed {seeds[0]} and attempt {left[1].n} is seed {seeds[1]}.",
                        f"{command} --any-seed")
    shapes = PRESETS[preset]
    signed = bool(args.get("sign") or mine.get("sign"))
    cards = {shape: sign.fold(command, shape) for shape in shapes} if signed else {}
    if host.recording.locked():
        raise HostError("I am recording already.", "wait for it, or taketurn-host stop")
    host._wait_for_address(url, config.get("start"), host.link)
    folder = engine.shelf.root / "videos"
    folder.mkdir(parents=True, exist_ok=True)
    clip = Clip(host, command, left, cards, config, preset, len(set(seeds)) > 1, bool(args.get("plain")))
    game = config.get("name") or host.link.project.folder.name

    def wait() -> dict:
        if not host.recording.acquire(blocking=False):
            raise HostError("I am recording already.", "wait for it, or taketurn-host stop")
        host.halt.clear()
        try:
            clip.exact, files = can_be_exact(), []
            name = "-beside-".join(str(one.n) for one in sides)
            outs = [folder / f"{name}-{preset or shape}{'-plain' if clip.plain else ''}{'-signed' if signed else ''}.mp4" for shape in shapes]
            clips = [replace(clip, sides=[replace(one) for one in left]) for _ in shapes]
            host.filming = [side for one in clips for side in one.sides]
            with ThreadPoolExecutor(len(shapes)) as all_:
                seconds = list(all_.map(Clip.make, clips, shapes, outs))
            for out in outs:
                files += [str(out), str(sign.note(out, command, [one.facts() for one in sides], left[0].tape, game))]
            return {"files": files, "seconds": seconds[0], "signed": signed}
        except (WebSocketException, TimeoutError, OSError) as error:
            raise HostError(f"Chrome closed in the middle of this: {type(error).__name__}.", command) from error
        finally:
            host.filming = None
            host.recording.release()

    return wait


def _side(shelf, n: int, url: str) -> Side:
    record, tape = shelf.read(n), shelf.tape(n)
    if record and not tape:
        raise HostError(f"Attempt {n} has no recording.", NO_RECORDING)
    if not record:
        raise HostError(f"There is no recording of attempt {n}.", "taketurn-host attempts")
    if not record.get("hash"):
        raise HostError(f"Attempt {n} was stopped before its end, so I cannot prove that it plays the same.",
                        "taketurn-host attempts")
    return Side(n, record, tape, story.lines(shelf, n), address(url, record.get("address") or ""))


@dataclass
class Clip:
    host: object
    command: str
    sides: list[Side]  # from left to right, or from the top
    cards: dict
    config: dict
    preset: str | None
    seeds: bool  # name them
    plain: bool = False  # the game and nothing over it
    exact: bool = False
    turn: threading.Lock = field(default_factory=threading.Lock)  # one shape at a time, for all but the filming

    def make(self, shape: str, out: Path) -> float:
        boxes = views(shape, len(self.sides))
        with tempfile.TemporaryDirectory(prefix="taketurn-clip-", ignore_cleanup_errors=True) as home:
            films = [Path(home) / f"{i}.mkv" for i in range(len(boxes))]
            with ThreadPoolExecutor(len(boxes)) as both:
                list(both.map(self.film, self.sides, boxes, films))
            frames = max(one.frames for one in self.sides)
            with self.turn:
                stage = Page(f"http://127.0.0.1:{self.host.port}/window/export.html", SIZES[shape])
                try:
                    parts = self.words(stage, shape, boxes, frames, Path(home))
                    card = Path(home) / "card.mkv" if self.cards else None
                    if card:
                        self.card(stage, shape, boxes, parts, card)
                finally:
                    stage.close()
                self.lay(shape, list(zip(films, boxes, strict=True)), parts, frames, card, out)
        return round((frames + (sign.SECONDS * FPS if card else 0)) / FPS, 2)

    def film(self, side: Side, box: Box, file: Path) -> None:
        """Play one run again, a sixtieth of a second a frame, and keep each picture."""
        page = Page(side.url, (box.w, box.h), CLOCK, self.exact)
        try:
            tape = {key: side.tape[key] for key in ("seed", "level", "steps", "inputs") if key in side.tape}
            self._ready(page)
            # First with no picture. A run that ends in another way must not get this run's name
            page.js(f"film.call('play_tape', {json.dumps({**tape, 'fast': True})}).then(() => 0)")
            self._same(side, page.js("film.call('tape_result')"))
            self._again(page, side.url)
            page.js(f"film.call('play_tape', {json.dumps(tape)}).then(() => 0)")
            with Pipe(file, "mjpeg") as pipe:
                self._frames(side, page, pipe)
        finally:
            page.close()

    def _ready(self, page: Page) -> None:
        if not page.wait("!!window.film?.joined"):
            raise HostError("The game opened but did not connect. It may not have taketurn-endpoint.js yet.",
                            "taketurn-host add-endpoint <folder>")
        page.wait("film.call('taketurn.readiness').then((one) => one.ready !== false)")
        for _ in range(20):  # it loads its pictures and warms up
            page.js("film.tick()")
            time.sleep(0.05)

    def _again(self, page: Page, url: str) -> None:
        """The game from its start, with all it drew. Chrome may start its graphics anew in its first second. Then the pictures
        that a game made once and keeps are empty, and its page has to load again."""
        for _ in range(3):
            page.open("about:blank")
            page.open(url)
            self._ready(page)
            if not page.js("film.lost"):
                return
        raise HostError("Chrome lost the game's pictures three times.", self.command)

    @staticmethod
    def _same(side: Side, end: dict) -> None:
        if end["hash"] != side.record["hash"]:
            raise HostError(f"Attempt {side.n} does not end as it did then: {end['hash']}, and it was "
                            f"{side.record['hash']}. The game changed since.", "taketurn-host run, and export the new one")

    def _frames(self, side: Side, page: Page, pipe: "Pipe") -> None:
        side.ended = still = n = 0
        side.since = time.monotonic()
        page.js("film.filmed = true")
        while not side.ended or n < side.ended + ENDING and still < FPS:
            if self.host.halt.is_set():
                raise HostError("The export was stopped.", self.command)
            n += 1
            near = n >= side.long - 1
            if n == side.long:
                page.js("film.bare()")
            if not page.js("!!window.film?.filmed && (film.tick(), true)"):
                raise HostError("The game's page loaded again while I filmed it. Maybe one of its files was saved.", self.command)
            if near and not side.ended:
                if (end := page.js("film.call('tape_result')")).get("done"):
                    side.ended = n
                    self._same(side, end)
                elif n > side.long * 2 + FPS:
                    raise HostError(f"Attempt {side.n} did not come to its end.", f"taketurn-host replay {side.n}")
            picture = page.shoot(jpeg=True)
            still = still + 1 if picture == side.last else 0
            side.last = picture
            pipe.write(picture)
            side.drawn = n
        side.frames = n

    def words(self, stage: Page, shape: str, boxes: list[Box], frames: int, home: Path) -> list[tuple]:
        """The name of each run and its keys, drawn once for each way they look: (film, box, last picture)."""
        stage.ask("Emulation.setDefaultBackgroundColorOverride", color={"r": 0, "g": 0, "b": 0, "a": 0})
        stage.wait("window.ready === true")
        if self.plain:
            return []
        corner, found = self.config.get("display", {}).get("corner", "left"), []
        for i, (side, view) in enumerate(zip(self.sides, boxes, strict=True)):
            plate, keys, scale = words_at(shape, view, corner)
            stage.js(f"begin({json.dumps({'shape': shape, 'caps': caps(self.config), 'log': self._presses(side), 'corner': corner})})")
            for kind, box, zoom, looks in (("plate", plate, 1, self._names(side, frames)),
                                           ("keys", keys, scale, map(side.step, range(1, frames + 1)))):
                drawn, last, file = {}, b"", home / f"{kind}-{i}.mkv"
                size = Box(0, 0, *(PLATE if kind == "plate" else INPUT))
                with Pipe(file, "png") as pipe:
                    for look in looks:
                        if self.host.halt.is_set():
                            raise HostError("The export was stopped.", self.command)
                        key = look if kind == "plate" and look in drawn else stage.js(f"{kind}({json.dumps(look)})")
                        key = look if kind == "plate" else key
                        if key not in drawn:
                            drawn[key] = stage.shoot(size, zoom)
                        last = drawn[key]
                        pipe.write(last)
                found.append((file, box, last))
        return found

    def _presses(self, side: Side) -> list[list]:
        return [[key_of(one["action"], one["control"], self.config), one["down"], one["up"]]
                for one in side.log if one["kind"] == "input" and one["control"]]

    def _names(self, side: Side, frames: int) -> Iterator[tuple[str, str, str, str, bool]]:
        """On each frame: the run's name, its clock or its ending, how that ending looks, and the rule in charge."""
        name = f"Attempt {side.n}" + (f", seed {side.tape['seed']}" if self.seeds else "")
        result = side.record["result"]
        end = f"{ENDED.get(result, 'Stopped')} at {side.record['seconds']:.1f} s"
        for n in range(1, frames + 1):
            t = side.step(n) / FPS  # a game that stands still for a blow counts fewer seconds than it takes
            rule = next((one[1:] for one in reversed(side.rules) if one[0] <= t), ("", False))
            yield (name, end, result, *rule) if n >= side.ended else (name, f"{math.floor(min(t, side.record['seconds']) * 10) / 10:.1f} s", "", *rule)

    def card(self, stage: Page, shape: str, boxes: list[Box], parts: list[tuple], file: Path) -> None:
        """The clip's last picture sinks back, and the command stands in front of it."""
        size, lines = self.cards[shape]

        def link(kind: str, data: bytes) -> str:
            return f"data:image/{kind};base64,{base64.b64encode(data).decode()}"

        layers = [[link("jpeg", one.last), box.x, box.y, box.w, box.h] for one, box in zip(self.sides, boxes, strict=True)]
        layers += [[link("png", last), box.x, box.y, box.w, box.h, True] for _, box, last in parts]
        look = {"layers": layers, "line": sign.LINE, "lines": lines, "size": size, "panel": sign.PANEL[shape],
                "pad": sign.PAD, "shape": shape}
        stage.js(f"card({json.dumps(look)})")
        rise, last = round(sign.RISE * FPS), b""
        with Pipe(file, "png") as pipe:
            for n in range(round(sign.SECONDS * FPS)):
                if n <= rise:
                    stage.js(f"rise({n / rise})")
                    last = stage.shoot()
                pipe.write(last)

    def lay(self, shape: str, games: list[tuple[Path, Box]], parts: list[tuple], frames: int, card: Path | None, out: Path) -> None:
        """All of it into one MP4, in one pass."""
        wide, high = SIZES[shape]
        order = [ffmpeg(), "-v", "error", "-y", "-filter_threads", "4", "-filter_complex_threads", "4"]
        steps, under = [f"color={INK}:s={wide}x{high}:r={FPS},format=gbrp,trim=end_frame={frames}[ground]"], "[ground]"
        for i, (file, box) in enumerate([*games, *(part[:2] for part in parts)]):
            order += ["-i", str(file)]
            steps.append(f"[{i}]setpts=N/{FPS}/TB,format={'gbrp' if i < len(games) else 'gbrap'}[p{i}]")
            steps.append(f"{under}[p{i}]overlay={box.x}:{box.y}:format=gbrp:eof_action=repeat[o{i}]")
            under = f"[o{i}]"
        if card:
            steps.append(f"[{len(games) + len(parts)}]setpts=N/{FPS}/TB,format=gbrp[card];{under}[card]concat=n=2:v=1[all]")
            order, under = [*order, "-i", str(card)], "[all]"
        small, rate = self.preset == "github", ["-crf", "25", "-threads", "8"]
        if small:  # half as many pixels, and never more than the place takes. One thread: with a limit on its rate,
            # x264 makes other frames each time when it has more
            most = int(GITHUB * 8 / (frames / FPS + sign.SECONDS))
            rate = ["-crf", "23", "-maxrate", str(most), "-bufsize", str(most), "-threads", "1"]
        steps.append(f"{under}{'scale=1280:-2:flags=lanczos,' if small else ''}scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[out]")
        done = subprocess.run(
            [*order, "-filter_complex", ";".join(steps), "-map", "[out]", "-r", str(FPS), "-c:v", "libx264", "-preset", "fast",
             *rate, "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
             "-color_range", "tv", "-metadata", f"comment={self.command}", "-movflags", "+faststart", str(out)],
            stdin=subprocess.DEVNULL, capture_output=True, **QUIET)
        if done.returncode:
            raise HostError(f"ffmpeg could not make {out.name}: {done.stderr.decode(errors='replace').strip()[-200:]}", self.command)


class Pipe:
    """Pictures into one file, as they are."""

    def __init__(self, file: Path, kind: str):
        self.program = subprocess.Popen(
            [ffmpeg(), "-v", "error", "-y", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", kind, "-i", "-", "-c", "copy", str(file)],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **QUIET)
        self.write = self.program.stdin.write

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.program.stdin.close()
        self.program.wait(60)

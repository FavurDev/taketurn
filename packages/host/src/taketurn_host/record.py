"""`record`: a saved run, or the one that plays now, as an MP4. https://taketurn.favur.dev/docs/commands.md.

Each window is filmed on its own by ffmpeg, on the PC's clock, so the films line up. Then they are laid into one
picture. A saved run is played again at the size of each shape, so nothing is cropped and nothing is stretched.
"""

import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from taketurn_host import system
from taketurn_host.project import HostError

SHAPES = {"wide": (1920, 1080), "tall": (1080, 1920)}
SHOWS = ("rules", "log", "list", "loss")
INPUT, GAP = (512, 160), 24
TAIL = 1.5  # seconds. The ending stays on the screen
LONGEST = 600  # seconds of one film
FIRST = 0.12  # seconds from the start of a replay until the new world is on the screen, and the old one is gone
INK = "0x0b0e13"
CARD, PROCESSOR = ["-c:v", "h264_nvenc"], ["-c:v", "libx264"]
# The plate of the input display has round corners of 20 px. One gray picture says where it is
ROUND = ("color=white:s=512x160:r=60,format=gray,geq=lum='255*clip(20.5-hypot(max(max(20-X,X-W+21),0),"
         "max(max(20-Y,Y-H+21),0)),0,1)',trim=end_frame=1,loop=-1:1,setpts=N/60/TB")
QUIET = {"creationflags": 0x40 | 0x08000000} if system.WINDOWS else {}  # idle, and no console window


@dataclass(frozen=True)
class Box:
    x: int
    y: int
    w: int
    h: int


def fit(handle: str, wide: int, high: int, page: str = "") -> tuple[int, int]:
    """Make the page this size, and answer the part of it to show. Chrome draws a thin line over the page's first row,
    so the page gets two rows more, and they are cut off."""
    system.plain_edges(handle, True)
    have = system.fit(handle, wide, high + 2, page)
    return have[0], have[1] - 2


def layout(shape: str, show: str | None, corner: str = "left") -> dict[str, Box | str]:
    """Where the game, the view and the input display go. `view` is the view's name."""
    wide, high = SHAPES[shape]
    if not show:
        game, box, view = Box(0, 0, wide, high), None, None
    elif shape == "tall":  # the view at the foot, and the game has all the rest
        view = {"rules": "strip", "log": "log-tall"}.get(show, show)
        tall = 676 if show == "rules" else 560
        game, box = Box(0, 0, wide, high - tall - GAP), Box(0, high - tall, wide, tall)
    elif show == "rules":
        view, game, box = "side", Box(584, 0, 1336, high), Box(0, 0, 560, 900)
    else:
        view, game = show, Box(972, 0, 948, high)
        box = Box(0, 90, 948, 900) if show == "log" else Box(0, 294, 948, 492)
    edge = 48 if game.w >= 1080 else GAP
    x = game.x + (edge if corner == "left" else game.w - INPUT[0] - edge)
    under = Box(GAP, 910, *INPUT) if view == "side" else Box(x, game.h - INPUT[1] - edge, *INPUT)
    return {"game": game, "box": box, "view": view, "input": under}


class Film:
    """One window, filmed until `end`. Its frames carry the PC's time, counted from `base`, in millionths of a second."""

    def __init__(self, handle: str, file: Path, base: int, encoder: list[str]):
        self.file = file
        # The first frame says how the recorder's own clock and the PC's lie. After it, the recorder's is the steady one
        clock = f"setpts='if(eq(N,0),st(0,(RTCTIME-{base})/(TB*1000000)-PTS)*0,0)+PTS+ld(0)'"
        source = f"gfxcapture=hwnd={int(handle)}:capture_cursor=0:max_framerate=60:width=-2:height=-2,{clock}"
        if encoder == PROCESSOR:
            source += ",hwdownload,format=bgra"
        quick = ["-preset", "p4", "-cq", "16"] if encoder == CARD else ["-preset", "ultrafast", "-crf", "14"]
        self.program = subprocess.Popen(
            [ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", source, "-t", str(LONGEST + 60), "-copyts",
             "-fps_mode", "passthrough", *encoder, *quick, str(file)],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **QUIET)

    def end(self) -> None:
        try:
            said = self.program.communicate(b"q", timeout=30)[1]
        except subprocess.TimeoutExpired:
            self.program.kill()
            said = self.program.communicate()[1]
        if not self.file.is_file() or not self.file.stat().st_size:
            why = said.decode(errors="replace").strip().splitlines()[-1:] or ["it said nothing"]
            raise HostError(f"ffmpeg could not film the window: {why[0]}", "taketurn-host open, then record again")


def ffmpeg() -> str:
    if found := shutil.which("ffmpeg"):
        return found
    raise HostError("I need ffmpeg to make a video and could not find it.", "winget install ffmpeg")


def encoder() -> list[str]:
    """The graphics card's own, so the game keeps the processor. Without one, a quick one on the processor."""
    tried = subprocess.run([ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=s=320x240:d=0.1", *CARD, "-f", "null", "-"],
                           stdin=subprocess.DEVNULL, capture_output=True, **QUIET)
    return CARD if tried.returncode == 0 else PROCESSOR


def compose(parts: list[tuple[Path, Box, tuple[int, int], int]], size: tuple[int, int], start: float, seconds: float,
            out: Path, encoder: list[str]) -> None:
    """Lay films into one picture of this size. parts: the film, where it goes, the size of the page in it, and the rows
    under the page. In Chrome there are none. In TakeTurn's own window our bar is there, and it is cut off."""
    order, steps, under = [ffmpeg(), "-v", "error", "-y", "-filter_threads", "4", "-filter_complex_threads", "4"], [], "[ground]"
    steps.append(f"color={INK}:s={size[0]}x{size[1]}:r=60:d={seconds:.3f},format=gbrp[ground]")
    for i, (file, box, (w, h), foot) in enumerate(parts):
        order += ["-copyts", "-i", str(file)]
        steps.append(
            f"[{i}]fps=60:start_time={start:.4f},trim=duration={seconds:.3f},setpts=PTS-STARTPTS,"
            f"crop='min(iw,{w})':'min(ih,{h})':(iw-ow)/2:ih-oh-{foot},"
            f"scale={box.w}:{box.h}:force_original_aspect_ratio=decrease:flags=lanczos,format=gbrp,"
            f"pad={box.w}:{box.h}:(ow-iw)/2:(oh-ih)/2:{INK},setsar=1[p{i}]")
        if (box.w, box.h) == INPUT and size != INPUT:
            steps[-1] = steps[-1].removesuffix(f"[p{i}]") + f"[q{i}];{ROUND}[m{i}];[q{i}][m{i}]alphamerge[p{i}]"
        steps.append(f"{under}[p{i}]overlay={box.x}:{box.y}:format=gbrp:eof_action=repeat[o{i}]")
        under = f"[o{i}]"
    steps.append(f"{under}scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[out]")
    done = subprocess.run(
        [*order, "-filter_complex", ";".join(steps), "-map", "[out]", "-r", "60", "-t", f"{seconds:.3f}", *encoder,
         *(["-preset", "p6", "-rc", "vbr", "-cq", "23", "-b:v", "0"] if encoder == CARD else ["-preset", "fast", "-crf", "20", "-threads", "8"]), "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
         "-color_range", "tv", "-movflags", "+faststart", str(out)],
        stdin=subprocess.DEVNULL, capture_output=True, **QUIET)
    if done.returncode:
        raise HostError(f"ffmpeg could not make {out.name}: {done.stderr.decode(errors='replace').strip()[-200:]}",
                        "taketurn-host record, once more")


def record(host, args: dict) -> Callable[[], dict]:
    """Film the run that plays now, or play a saved one again and film that. Answers the files."""
    if not system.WINDOWS:
        raise HostError("record works on Windows only for now.", "taketurn-host replay, and film it with OBS")
    ffmpeg()
    engine, shapes = host.engine, [args["shape"]] if args.get("shape") in SHAPES else list(SHAPES)
    show, n, seconds = args.get("show"), args.get("n"), args.get("seconds")
    if show and show not in SHOWS:
        raise HostError(f'There is no view called "{show}".', f"taketurn-host record --show {SHOWS[0]}")
    if seconds is not None and not 0 < seconds <= LONGEST:
        raise HostError(f"A video is up to {LONGEST} seconds long.", "taketurn-host record 30")
    if host.recording.locked():
        raise HostError("I am recording already.", "wait for it, or taketurn-host stop")
    corner = args.get("at") or host.link.project.config().get("display", {}).get("corner", "left")
    folder = engine.shelf.root / "videos"
    folder.mkdir(parents=True, exist_ok=True)
    job = Job(host, folder, show, corner, args.get("input") != "off", seconds)
    live = engine.fight if n is None else None

    def wait() -> dict:
        if not host.recording.acquire(blocking=False):
            raise HostError("I am recording already.", "wait for it, or taketurn-host stop")
        try:
            if live:
                return job.live(live, args.get("shape"))
            return job.saved(n or engine.newest_tape(), shapes)
        finally:
            host.recording.release()

    return wait


@dataclass
class Job:
    host: object
    folder: Path
    show: str | None
    corner: str
    display: bool
    seconds: float | None

    def saved(self, n: int, shapes: list[str]) -> dict:
        """Play run n again, once for each shape, with the game's window at that shape's size."""
        engine, link = self.host.engine, self.host.link
        handle, files, answer, cut_at = link.wait_for_game().page.handle, [], {}, []
        page = link.surface.view if link.surface else ""
        was = system.place(handle)
        try:
            for shape in shapes:
                where = layout(shape, self.show, self.corner)
                inside = fit(handle, where["game"].w, where["game"].h, page)

                def play() -> tuple[float, float]:
                    nonlocal answer
                    playing = engine.replay({"n": n})
                    began, ours = time.time(), threading.Event()
                    cut = threading.Timer(self.seconds or LONGEST, lambda: (ours.set(), cut_at.append(1), engine.stop()))
                    cut.start()
                    try:
                        answer = playing()
                    except HostError:
                        if not ours.is_set():  # somebody stopped it, and not our own clock
                            raise
                    finally:
                        cut.cancel()
                    ended = time.time()
                    time.sleep(TAIL)
                    return began, min(ended - began + TAIL, self.seconds or LONGEST)

                files += self._film(f"{n}-{self.show + '-' if self.show else ''}{shape}", handle, inside, shape, where, play)
        finally:
            system.put_back(handle, was)
            system.plain_edges(handle, False)
        same = answer["was"] == answer["hash"] if answer.get("was") else None
        return {"n": n, "live": False, "files": files, "sameEnding": same, **({"cut": LONGEST} if cut_at and not self.seconds else {})}

    def live(self, fight, shape: str | None) -> dict:
        """The run that plays now, as it is: its window keeps its size, and nothing here stops it."""
        engine, link = self.host.engine, self.host.link
        handle = link.wait_for_game().page.handle
        wide, high = system.size_of(int(link.surface.view)) if link.surface else system.inside(handle)
        inside = wide, high - 2
        shape = shape or ("tall" if inside[1] > inside[0] else "wide")
        where = layout(shape, self.show, self.corner)
        if fight.acts != "driver":  # a new window would take the front from the game, and its real keys would stop
            self.show = where["box"] = None
            self.display = False
            where = layout(shape, None, self.corner)

        def play() -> tuple[float, float]:
            began, until = time.time(), time.monotonic() + (self.seconds or 30)
            while engine.fight is fight and time.monotonic() < until:
                time.sleep(0.05)
            if engine.fight is not fight:
                time.sleep(TAIL)
            return began, time.time() - began

        files = self._film(f"{fight.n}-live-{self.show + '-' if self.show else ''}{shape}", handle, inside, shape, where, play)
        return {"n": fight.n, "live": True, "files": files, "sameEnding": None}

    def _film(self, name: str, handle: str, inside: tuple[int, int], shape: str, where: dict, play) -> list[str]:
        views = [(where["view"], where["box"])] * bool(where["box"]) + [("input", where["input"])] * self.display
        opened, films, surface = [], [], self.host.link.surface
        with tempfile.TemporaryDirectory(prefix="taketurn-record-", ignore_cleanup_errors=True) as home:
            try:
                parts = [(handle, where["game"], inside, surface.foot if surface else 0)]
                for view, box in views:
                    opened.append(f"record {view}")
                    size = self.host.sizes[view]
                    window = self.host.show(view, scale=1, name=opened[-1])
                    window = system.window_of(self.host.windows[opened[-1]].pid, window)
                    parts.append((window, box, fit(window, *size), 0))
                time.sleep(0.6)  # the views draw what stands now
                base, code = int(time.time() * 1e6), encoder()
                films = [Film(one, Path(home) / f"{i}.mkv", base, code) for i, (one, *_) in enumerate(parts)]
                self._rolling(films)
                turns = surface.turns if surface else 0
                began, seconds = play()
                if surface and (surface.turns != turns or surface.held()):  # what a player signs in with is in no film
                    raise HostError("The game's window showed something else in the middle, so I threw this film away.",
                                    "taketurn-host record, once more, and leave the bar under the game alone meanwhile")
            finally:
                for one in films:
                    if one.program.poll() is None and one.program.stdin:
                        one.program.stdin.write(b"q")
                        one.program.stdin.flush()
                for one in opened:
                    if one in self.host.windows:
                        system.end(self.host.windows.pop(one))
            for one in films:
                one.end()
            start = began - base / 1e6
            seconds -= FIRST
            found = [(film.file, box, size, foot) for film, (_, box, size, foot) in zip(films, parts, strict=True)]
            out = self.folder / f"{name}.mp4"
            compose(found, SHAPES[shape], start + FIRST, seconds, out, code)
            files = [str(out)]
            if self.display:  # the display alone, frame for frame with the video, for an editor
                track = self.folder / f"{name}-input.mp4"
                compose([(found[-1][0], Box(0, 0, *INPUT), found[-1][2], 0)], INPUT, start + FIRST, seconds, track, code)
                files.append(str(track))
            return files

    @staticmethod
    def _rolling(films: list[Film]) -> None:
        """Wait until every recorder has written something."""
        until = time.monotonic() + 10
        while not all(one.file.is_file() and one.file.stat().st_size for one in films):
            if time.monotonic() > until or any(one.program.poll() is not None for one in films):
                break  # end() says why
            time.sleep(0.05)
        time.sleep(0.7)

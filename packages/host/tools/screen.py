"""From the frame where the circle locks to the frame where the hero moves, counted on film.

    uv run python -m tools.screen driver --out <folder>
    uv run python -m tools.screen keys --out <folder>

It plays our own Colossus script in real Chrome while ffmpeg films it at 60 frames a second, beside a second Colossus
window that is filmed too, as on a filming day. It plays fights until it has 20 locks.

Which step a film frame shows: the page paints the clock of `?clock=1` as 16 black and white blocks along its bottom
edge, in the same frame the game draws. Which step moved the hero: the same recording is played twice, with and
without the script's answer to the lock, and the first step where his place differs is the one.
"""

import argparse
import importlib.util
import json
import math
import shutil
import statistics
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from taketurn_host import system
from tools.stage import GAMES, Stage, page, site, until

LIMIT = 6  # frames, at 60 a second: 0.1 s
ROOT = Path(__file__).parents[3]
ANSWERS = ("When the foot locks on me, dash clear",)
# The clock changes inside the game's own draw. A mutation is told before the browser paints, so both land in one frame.
BLOCKS = b"""<canvas id="bits" width="160" height="1" style="position:fixed;left:0;bottom:0;width:100%;height:5%;
image-rendering:pixelated"></canvas><script>{
const q = document.querySelector("#bits").getContext("2d"), clock = document.querySelector("#clock");
new MutationObserver(() => {
  const step = Math.round(parseFloat(clock.textContent) * 60);
  for (let i = 0; i < 16; i++) { q.fillStyle = step >> i & 1 ? "#fff" : "#000"; q.fillRect(i * 10, 0, 10, 1); }
}).observe(clock, { childList: true, characterData: true, subtree: true });
}</script>"""

def film_tool():
    """tools/film.py at the top of the repo, which is not in this package."""
    spec = importlib.util.spec_from_file_location("film", ROOT / "tools" / "film.py")
    film = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(film)
    return film


def steps_on(film: Path) -> list[int]:
    """The step each film frame shows."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(film), "-vf",
         "crop=iw-4:4:2:ih*0.975,scale=160:1:flags=area,format=gray", "-f", "rawvideo", "-"],
        capture_output=True, check=True).stdout
    return [sum(1 << i for i in range(16) if raw[at + i * 10 + 5] > 127) for at in range(0, len(raw), 160)]


def locks(stage: Stage, n: int) -> list[dict]:
    """Each lock the script answered: the step of the lock, the step the answer began, and the step he moved."""
    tape = stage.engine.shelf.tape(n)
    call = stage.host.link.call

    def world(inputs: list, steps: int) -> dict:
        call("play_tape", {"seed": tape["seed"], "level": tape.get("level", 1), "steps": steps, "inputs": inputs,
                           "fast": True})
        return call("get_state")

    found, after = [], -1.0
    for line in stage.log(n, "rule"):
        if line["rule"] not in ANSWERS or line["t"] - after < 0.6:  # the first answer to each foot
            continue
        step = round(line["t"] * 60)
        boss = world(tape["inputs"], step)["boss"]
        lock = round(boss["litAt"] * 60)
        if boss["attack"] != "stomp" or not boss["inDanger"] or step - lock > 30:
            continue  # the foot was near, and had not locked on him
        after = line["t"]
        rest = [one for one in tape["inputs"] if one[0] < step]
        for moved in range(step + 1, step + 31):
            ours, without = (world(some, moved)["player"] for some in (tape["inputs"], rest))
            # More than the camera turning under a held key can do in half a second
            if math.dist((ours["x"], ours["z"]), (without["x"], without["z"])) > 0.05:
                break
        else:
            continue  # the front was lost, so no key went out
        found.append({"lock": lock, "answer": step, "moved": moved})
    return found


class Front(threading.Thread):
    """Says which program takes the front away from the game while keys play."""

    def __init__(self, stage: Stage):
        super().__init__(daemon=True)
        self.stage, self.playing = stage, True

    def run(self) -> None:
        import ctypes
        from ctypes import wintypes

        user, was = ctypes.WinDLL("user32"), True
        while self.playing:
            now = self.stage.host.link.in_front(self.stage.host.link.page)
            if was and not now:
                pid = wintypes.DWORD()
                user.GetWindowThreadProcessId(wintypes.HWND(user.GetForegroundWindow()), ctypes.byref(pid))
                print(f"  {system.program_name(pid.value) or 'nothing'} took the front", flush=True)
            was = now
            time.sleep(0.05)


def nobody_here(seconds: float) -> None:
    """Wait until no key and no mouse has been touched for this long. Our windows must not get in a person's way."""
    import ctypes
    from ctypes import wintypes

    class Last(ctypes.Structure):
        _fields_ = [("size", wintypes.UINT), ("at", wintypes.DWORD)]

    last = Last(ctypes.sizeof(Last), 0)
    while True:
        ctypes.windll.user32.GetLastInputInfo(ctypes.byref(last))
        left = seconds - ((ctypes.windll.kernel32.GetTickCount() - last.at) & 0xFFFFFFFF) / 1000
        if left <= 0:
            return
        time.sleep(max(left, 1))


class LoadWindow:
    """A second Colossus window, so the PC does the work of a filming day. It opens before the game does, so the game
    is the one in front: real keys go only to the window in front."""

    def __enter__(self) -> None:
        self.profile = Path(tempfile.mkdtemp(prefix="screen-"))
        self.site = site(GAMES / "colossus" / "dist", page(title=b"Load Window"))
        self.chrome = subprocess.Popen(
            [system.find_chrome(), f"--user-data-dir={self.profile}", "--no-first-run", "--no-default-browser-check",
             "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding", "--window-size=960,600",
             "--window-position=960,300", f"--app=http://127.0.0.1:{self.site.server_port}/?late=500"],
            stderr=subprocess.DEVNULL)
        until(lambda: any(one.title == "Load Window" for one in system.polite_adapter().enumerate_windows()))

    def __exit__(self, *_) -> None:
        subprocess.run(["taskkill", "/PID", str(self.chrome.pid), "/T", "/F"], capture_output=True)
        self.site.shutdown()
        shutil.rmtree(self.profile, ignore_errors=True)


def filmed_fight(stage: Stage, film, seed: int, want) -> tuple[list[dict], bool]:
    """Film one fight. Answers its locks, counted on the film, and if the game kept the front."""
    files: list = []
    out = want.out / f"{want.acts}-seed-{seed}"
    filming = threading.Thread(target=lambda: files.extend(film.film(["Colossus", "Load Window"], out, want.seconds)))
    filming.start()
    front = Front(stage)
    if want.acts == "keys":
        front.start()
    record = stage.fight(seed=seed, acts=want.acts)
    front.playing = False
    filming.join()
    for file in stage.engine.shelf.attempts.glob(f"{record['n']}.*"):
        shutil.copy(file, out)
    shown = steps_on(files[0])
    # The film starts before the fight, and shows the step the last one ended on until the reset.
    start = next(i for i, step in enumerate(shown) if i and step < 60 and 18 <= shown[i + 20] - step <= 22)
    jumps = [b - a for a, b in zip(shown[start:], shown[start + 1:], strict=False) if b < 60 * record["seconds"] - 2]
    print(f"seed {seed}, {want.acts}: {record['result']} at {record['seconds']} s. Film: "
          f"{sum(j == 1 for j in jumps)} frames one step apart, {sum(j == 0 for j in jumps)} the same, "
          f"{sum(j > 1 for j in jumps)} skipped, notes {record.get('notes')}", flush=True)
    rows = []
    for one in locks(stage, record["n"]):
        first = next((i for i, step in enumerate(shown) if i >= start and step >= one["lock"]), None)
        last = next((i for i, step in enumerate(shown) if i >= start and step >= one["moved"]), None)
        if first is not None and last is not None:  # else the film ended first
            rows.append({"seed": seed, **one, "frames": last - first, "film": [first, last]})
    return rows, not record.get("notes")


def main() -> None:
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("acts", choices=("driver", "keys"))
    ask.add_argument("--out", type=Path, required=True)
    ask.add_argument("--locks", type=int, default=20)
    ask.add_argument("--seconds", type=float, default=62)
    ask.add_argument("--idle", type=float, default=120, help="wait until nobody has touched the PC for this long")
    want = ask.parse_args()
    film = film_tool()
    rows, seed = [], 0
    while len(rows) < want.locks and seed < 12:
        nobody_here(want.idle)
        with LoadWindow(), Stage("colossus", "?clock=1&seed=1", page(last=BLOCKS)) as stage:
            kept = True
            while kept and len(rows) < want.locks and seed < 12:
                seed += 1
                more, kept = filmed_fight(stage, film, seed, want)
                rows += more
    frames = [one["frames"] for one in rows[:want.locks]] or [0]
    (want.out / f"{want.acts}.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    for one in rows[:want.locks]:
        print(f"seed {one['seed']} lock at step {one['lock']:>4}, answer went in at {one['answer']:>4}, moved at "
              f"{one['moved']:>4}: film frames {one['film'][0]} to {one['film'][1]}, {one['frames']} apart")
    print(f"{want.acts}: {len(frames)} locks. Middle {statistics.median(frames)}, worst {max(frames)} frames "
          f"({max(frames) / 60:.3f} s). The limit is {LIMIT}: {'pass' if max(frames) <= LIMIT else 'FAIL'}")
    raise SystemExit(not (len(frames) >= want.locks and max(frames) <= LIMIT))


if __name__ == "__main__":
    main()

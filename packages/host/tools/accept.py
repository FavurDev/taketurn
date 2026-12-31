"""Accepts what goes out, as a player gets it: python tools/accept.py <folder with the wheels> [<folder with the window for this system>]

It installs the two wheels into an environment of its own, gets TakeTurn's own window, and plays a small web game in it by the commands that
a player or an agent types: open, state, an action, a real key, a picture, a script, a sign-in that has to last, and the end. It uses no Chrome, and
a data folder and a port of its own. It presses real keys and its window comes to the front, so run it where nobody works: on a runner or in a container.
"""

import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WINDOWS = sys.platform == "win32"
bad = 0
GAME = """<!doctype html><title>Steps</title><body style="background:#7df9a3;margin:0"><canvas id=c width=400 height=300></canvas>
<script type=module>
import { connectTakeTurn } from "/taketurn-endpoint.js";
const hero = { x: 0, keys: 0, down: 0 }, signed = document.cookie.includes("player=me");
let born = performance.now();
addEventListener("keydown", (event) => { if (event.code === "ArrowRight" && event.isTrusted) hero.keys++, hero.down = 1; });
addEventListener("keyup", (event) => { if (event.code === "ArrowRight") hero.down = 0; });
setInterval(() => { hero.x += hero.down * 5; const at = c.getContext("2d"); at.fillStyle = "#ff7a45"; at.fillRect(hero.x % 380, 100, 20, 20); }, 20);
const over = () => hero.x > 60;
connectTakeTurn({ name: "Steps", state: () => ({ time: (performance.now() - born) / 1000, over: over(), won: over(), player: { x: hero.x }, keys: hero.keys, signed }),
  actions: { right: { about: "One step to the right", run: () => { hero.x += 5; } } },
  tools: { reset: { run: () => { hero.x = 0; born = performance.now(); } } } });
</script>"""


class Site(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        if (asked := self.path.partition("?"))[0] == "/in":  # the player signs in
            self.send_response(302)
            self.send_header("Set-Cookie", "player=me; Max-Age=86400; SameSite=Lax")
            self.send_header("Location", f"/?{asked[2]}")
            return self.end_headers()
        return super().do_GET()


def ours() -> list[str]:
    """The programs of the window that run now."""
    listed = subprocess.run(["tasklist"] if WINDOWS else ["ps", "-axo", "stat,comm"], capture_output=True, text=True, errors="replace").stdout
    return [line for line in listed.splitlines() if "taketurn-window" in line or "TakeTurnWindow" in line]


def step(name: str, right, more="") -> None:
    global bad
    bad += not right
    print("ok   " if right else "FAIL ", name, "" if right else str(more)[:1500], flush=True)


def main(wheels: Path, window: Path | None) -> None:
    with tempfile.TemporaryDirectory(prefix="tt-", ignore_cleanup_errors=True) as made:
        work = Path(made).resolve()
        venv.create(work / "venv", with_pip=True)
        bin_ = work / "venv" / ("Scripts" if WINDOWS else "bin")
        library = next(wheels.glob("taketurn-*.whl"))
        fits = "win_amd64" if WINDOWS else "none-any"
        host = next(one for one in wheels.glob("taketurn_host-*.whl") if fits in one.name)
        subprocess.run([bin_ / "python", "-m", "pip", "install", "-q", "--disable-pip-version-check", "--only-binary", ":all:", library, host], check=True)  # a player has no compiler
        project, site = work / "game", work / "site"
        project.mkdir(), site.mkdir()
        (site / "index.html").write_text(GAME, encoding="utf-8")
        shutil.copy(ROOT / "packages" / "endpoint" / "taketurn-endpoint.js", site)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), lambda *a: Site(*a, directory=str(site)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        at = f"http://127.0.0.1:{server.server_port}"
        (project / "taketurn.json").write_text(json.dumps({"name": "Steps", "url": at, "acts": "keys", "keys": {"right": {"button": "right"}},
                                                         "wait": 60}))  # a new machine in the cloud takes 30 s for its first browser
        env = {**os.environ, "TAKETURN_HOST_DATA": str(work / "data"), "TAKETURN_PORT": os.environ.get("TAKETURN_PORT", "47858"), "PYTHONUTF8": "1"}

        def say(*words, timeout=150) -> dict:
            done = subprocess.run([bin_ / "taketurn-host", *map(str, words), "--json"], cwd=project, env=env, capture_output=True, text=True, encoding="utf-8", timeout=timeout)
            print("     ", "taketurn-host", *words, "->", (done.stdout or done.stderr).strip()[:300], flush=True)
            try:
                return json.loads(done.stdout.strip().splitlines()[-1])
            except (IndexError, ValueError):
                return {"ok": False, "error": done.stderr or "it said nothing"}

        try:
            if not WINDOWS:
                early = say("open", "--browser", "webview")
                step("without the window, open says how to get it", not early["ok"] and early.get("try") == "taketurn-host browser webview", early)
            got = say("browser", "webview", *(["--file", window] if window and not WINDOWS else []), timeout=600)
            step("the window comes and is chosen", got["ok"] and got["data"]["opens"] == "webview" and got["data"]["browsers"]["webview"]["ready"], got)
            if sys.platform == "linux" and os.environ.get("CI"):  # what `open` tells a player on Ubuntu to do
                helper = next((work / "data" / "own").glob("*/chrome-sandbox"))
                subprocess.run(["sudo", "chown", "root", helper], check=True)
                subprocess.run(["sudo", "chmod", "4755", helper], check=True)
            opened = say("open")
            step("the game opens in it and connects", opened["ok"] and opened["data"]["browser"]["name"] == "webview", opened)
            step("its state can be read", say("state").get("data", {}).get("player", {}).get("x") is not None)
            step("an action works", say("do", "right")["ok"])
            seen = say("state", "--picture")
            step("a picture comes", seen["ok"] and any(work.rglob("*.png")), seen)
            (project / "taketurn").mkdir(exist_ok=True)
            (project / "taketurn" / "script.py").write_text("from taketurn_host import rule, do\n\n\n@rule('Go right')\ndef go(s):\n    return do.right()\n")
            for _ in range(3):
                ran = say("run", "--seed", 1, timeout=120)
                if "not in front" not in str(ran["data"].get("notes") if ran["ok"] else ran):  # a window of the system's own can come over it
                    break
            step("a script plays it to the end", ran["ok"] and ran["data"].get("result") == "won", ran)
            state = say("state")
            step("and it did so with real keys", state["ok"] and state["data"]["keys"] >= 1, state)
            signs = say("open", at + "/in")
            step("the player signs in", signs["ok"] and say("state")["data"]["signed"] is True, signs)
            say("shutdown")
            again = say("open", at)
            step("the sign-in is there after a restart", again["ok"] and say("state")["data"]["signed"] is True, again)
        finally:
            say("shutdown")
            for log in (*(work / "data").glob("*.log"), *(work / "data").rglob("webview.log")) if bad else ():
                print(f"== {log.name}\n{log.read_text(encoding='utf-8', errors='replace')[-3000:]}")
            until = time.monotonic() + 20  # the last parts of the browser may still be ending, and on a slow computer that takes a moment
            while left := ours():
                if time.monotonic() > until:
                    break
                time.sleep(0.2)
            step("no program of the window is left", not left, left)
            server.shutdown()


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(), next(Path(sys.argv[2]).resolve().glob("*.tar.xz")) if len(sys.argv) > 2 else None)
    print("failed:", bad)
    sys.exit(1 if bad else 0)

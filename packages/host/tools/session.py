"""Fights around a coding agent's work on a script. The film needs the fights, and the agent's own transcript.

    uv run python -m tools.session colossus --out <folder> --script <script.py>            one fight on real keys
    uv run python -m tools.session colossus --out <folder> --script <script.py> --agent    the same with the game's own calls,
                                                                                           then an agent's turn, until a win

With --agent it keeps the game open after the first fight, writes `ready.txt` with the project's folder, and waits for a
fight that is won. A coding agent works in that folder through the `taketurn-host` command that lies there. Those fights
are played with the game's own calls, so the game need not be the window in front and the PC stays free. A fight on real
keys holds the game in front, because real keys only go there. Nothing here changes the script.
"""

import argparse
import shutil
import sys
import threading
from pathlib import Path

from tools.stage import Stage, until


def in_front(stage: Stage) -> None:
    while stage.host.thread.is_alive():
        if (engine := stage.engine) and engine.fight and (game := stage.host.link.game):
            stage.host.link.in_front(game.page)
        threading.Event().wait(0.05)


def main() -> None:
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("game")
    ask.add_argument("--out", type=Path, required=True)
    ask.add_argument("--script", type=Path, required=True)
    ask.add_argument("--agent", action="store_true")
    ask.add_argument("--wait", type=int, default=900, help="with --agent: seconds until we give up on a win")
    want = ask.parse_args()
    out = want.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with Stage(want.game, "?seed=1") as stage:
        stage.script.write_text(want.script.read_text(encoding="utf-8"), encoding="utf-8")
        if not want.agent:
            threading.Thread(target=in_front, args=(stage,), daemon=True).start()
        first = stage.fight(seed=1, acts="driver" if want.agent else "keys")
        print("first:", first["result"], "at", first["seconds"], "s, by", first["killedBy"], flush=True)
        if not want.agent and any("not in front" in note for note in first.get("notes") or ()):
            sys.exit("Another window came in front, so some keys never went out. Play it again.")
        if want.agent:
            host = Path(sys.executable).with_name("taketurn-host.exe")
            (stage.folder / "taketurn-host").write_text(
                f'#!/bin/sh\nTAKETURN_HOST_DATA="{(stage.root / "home").as_posix()}" exec "{host.as_posix()}" "$@"\n', encoding="utf-8", newline="\n")
            (out / "ready.txt").write_text(stage.folder.as_posix(), encoding="utf-8")
            try:
                until(lambda: any(one["result"] == "won" for one in stage.engine.shelf.list()), want.wait)
            except AssertionError:
                print("no win", flush=True)
        shutil.copytree(stage.folder / ".taketurn", out / "saved", dirs_exist_ok=True)
        shutil.copy(stage.script, out / "script-after.py")
        for one in stage.engine.shelf.list():
            print("fight", {key: one.get(key) for key in ("n", "result", "seconds", "killedBy", "acts", "versions", "notes")},
                  "same ending again:", stage.same_ending(one["n"])[1], flush=True)


if __name__ == "__main__":
    main()

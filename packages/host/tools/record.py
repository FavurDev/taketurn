"""Real runs for the clips, one after the other, kept in one folder.

    cd packages/host && uv run python -m tools.record <jobs.json> <folder> [name ...]

A job: {"name", "game", "script": file, "seed": 1, "level", "acts": "keys" or "driver",
        "change": [[seconds, file], ...]     save another script into the running fight at that second
        "stop": seconds                      end it there, for a game that never ends by itself
        "wait": seconds                      how long a run may take to end by itself. 200 if you leave it out
        "from": name, "at": seconds          take over that job's recording at that second. It must be in the same list, and before this one
        "without": [rule, ...]               leave these rules out of the script}
Paths are from the repo's top. Each run becomes <name>.tape.json, <name>.log.jsonl, <name>.json and <name>.py. Real keys go to the
window in front, so a run on keys needs the PC: take the turn first (build/side-by-side.md).
"""

import json
import re
import shutil
import sys
import threading
from pathlib import Path

from tools.session import in_front
from tools.stage import Stage, until

TOP = Path(__file__).resolve().parents[3]


def script(job: dict, file: str) -> str:
    text = (TOP / file).read_text(encoding="utf-8")
    for name in job.get("without", ()):
        text, found = re.subn(rf'@rule\("{re.escape(name)}".*?(?=\n@rule|\Z)', "", text, flags=re.S)
        assert found == 1, name
    return text


def play(stage: Stage, job: dict, numbers: dict) -> dict:
    stage.script.write_text(script(job, job["script"]), encoding="utf-8")
    before = len(stage.engine.shelf.list())
    ask = {"seed": job.get("seed", 1), "level": job.get("level"), "acts": job.get("acts", "keys"), "live": True}
    if "from" in job:
        ask |= {"from": numbers[job["from"]], "at": job["at"], "fast": True}
        del ask["seed"], ask["level"]
    stage.say("run", **{key: value for key, value in ask.items() if value is not None})
    clock = lambda: stage.say("state", path="time") if stage.engine.fight else 1e9  # noqa: E731
    for at, file in job.get("change", ()):
        until(lambda at=at: clock() >= at, 120)
        stage.script.write_text((TOP / file).read_text(encoding="utf-8"), encoding="utf-8")
    if "stop" in job:
        until(lambda: clock() >= job["stop"], 400)
        stage.say("stop")
    until(lambda: len(stage.engine.shelf.list()) > before and not stage.engine.fight, job.get("wait", 200))
    return stage.engine.shelf.list()[-1]


def again(stage: Stage, n: int) -> bool:
    """Does it replay to one ending? A run that we stopped has none saved, because the world went on. So it plays twice."""
    ending, same = stage.same_ending(n)
    return same if stage.engine.shelf.read(n).get("hash") else ending == stage.same_ending(n)[0]


def main() -> None:
    jobs, out, only = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")), Path(sys.argv[2]).resolve(), sys.argv[3:]
    out.mkdir(parents=True, exist_ok=True)
    for game in dict.fromkeys(job["game"] for job in jobs):
        mine = [job for job in jobs if job["game"] == game and (not only or job["name"] in only)]
        if not mine:
            continue
        with Stage(game, "?seed=1") as stage:
            if any(job.get("acts", "keys") == "keys" for job in mine):
                threading.Thread(target=in_front, args=(stage,), daemon=True).start()
            numbers = {}
            for job in mine:
                record = play(stage, job, numbers)
                n = numbers[job["name"]] = record["n"]
                attempts = stage.folder / ".taketurn" / "attempts"
                for end in ("tape.json", "log.jsonl", "json"):
                    shutil.copy(attempts / f"{n}.{end}", out / f"{job['name']}.{end}")
                shutil.copy(stage.script, out / f"{job['name']}.py")
                print(job["name"], {key: record.get(key) for key in ("result", "seconds", "killedBy", "acts", "notes")},
                      "same ending again:", again(stage, n), flush=True)


if __name__ == "__main__":
    main()

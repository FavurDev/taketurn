"""Drives one application in one session, as its own process with its own private storage.

The live test starts two of these at the same time. Each writes what it did to ``report.json`` in
its own folder.

Usage: python driver.py NAME COLOUR FOLDER ROUNDS
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import taketurn

APP = Path(__file__).with_name("app.py")


def words(name: str, rounds: int) -> list[str]:
    """Return the text of each round. Every character says whose it is."""
    letters = "abcdefgh" if name == "left" else "RSTUVWXY"
    return ["".join(letters[(start + i) % 8] for i in range(12)) for start in range(rounds)]


def wait_for(path: Path, timeout_s: float = 60.0) -> None:
    until = time.monotonic() + timeout_s
    while not path.exists():
        if time.monotonic() > until:
            raise TimeoutError(f"{path.name} never came")
        time.sleep(0.01)


def main() -> None:
    name, colour, folder_name, rounds = sys.argv[1:5]
    folder = Path(folder_name)
    storage = folder / "storage"
    storage.mkdir(mode=0o700)
    report: dict[str, object] = {"name": name, "pid": os.getpid(), "started": time.time()}
    turn = taketurn.TakeTurn(storage)
    try:
        launched = turn.window.launch(
            [sys.executable, str(APP), name, colour, str(folder / "keys.jsonl")],
            accessibility=True,
        )
        report["app_pid"] = launched.process_id
        report["members"] = sorted(launched.app.members())
        (folder / "ready").touch()
        wait_for(folder.parent / "go")
        rounds_done = []
        for index, word in enumerate(words(name, int(rounds))):
            began = time.time()
            builder = turn.interact(launched.session_id)
            builder.window.type_text(word)
            builder.wait(30)
            builder.window.click(at={"x": 960, "y": 540})
            builder.window.type_text(word.swapcase())
            builder.observe.screenshot(label=f"round-{index}")
            result = turn.execute(builder.run())
            steps = [step for step in result.steps if step.status != "ok"]
            deliveries = [
                step.value["delivery"]
                for step in result.steps
                if isinstance(step.value, dict) and "delivery" in step.value
            ]
            shots = [str(storage / step.artifact_ref) for step in result.steps if step.artifact_ref]
            rounds_done.append(
                {
                    "began": began,
                    "ended": time.time(),
                    "status": result.status,
                    "bad_steps": [str(step) for step in steps],
                    "deliveries": deliveries,
                    "shots": shots,
                }
            )
        report["rounds"] = rounds_done
        closed = launched.close()
        report["left"] = list(closed.left)
    finally:
        turn.shutdown()
        report["ended"] = time.time()
        (folder / "report.json").write_text(json.dumps(report), encoding="utf-8")


if __name__ == "__main__":
    main()

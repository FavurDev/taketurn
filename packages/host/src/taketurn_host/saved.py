"""A good run, saved as a test: https://taketurn.favur.dev/docs/attempts.md.

The library writes the test file and says if it passed. When one fails, we look for the step where it went wrong.
"""

import importlib.util
import json
import logging
import math
import re
import time
from pathlib import Path

from taketurn import EvidencePolicy
from taketurn.errors import TakeTurnError
from taketurn.facades.regression_facade import RegressionRunResult
from taketurn.regression.emitter import WindowTarget
from taketurn.regression.expectations import ExpectationSet, StructuredFieldExpectation

from taketurn_host.crash import told
from taketurn_host.engine import NO_TAPE, TAPE_MS, Engine
from taketurn_host.link import NOBODY
from taketurn_host.project import HostError
from taketurn_host.story import steps_a_second

log = logging.getLogger("taketurn_host")

NAME = re.compile(r"[a-z][a-z0-9_]{0,40}")
FIRST = ("over", "won", "killedBy")  # what a person asks first
SHOWN = 8
OURS = ("input", "control", "held", "time", "crash")  # they say how the run was played, not how the game went
KEPT = 60  # how many states a test keeps. More of a long run is too much for one answer
PAINT = 0.3  # seconds. The game draws the step it stopped on


def folder(engine: Engine) -> Path:
    return engine.link.project.folder / "taketurn" / "tests"


def names(engine: Engine) -> list[str]:
    return sorted(file.name.removesuffix(".tape.json") for file in folder(engine).glob("*.tape.json"))


def test(engine: Engine, args: dict) -> dict:
    """`test save <name>` keeps a run. `test` plays every saved one again, and `test <name>` plays one."""
    words = args.get("words") or []
    if words[:1] == ["save"]:
        if len(words) != 2:
            raise HostError("A saved test needs one name.", "taketurn-host test save <name>")
        return save(engine, words[1], args.get("attempt"))
    if len(words) > 1:
        raise HostError("Name one test, or none for all of them.", "taketurn-host test")
    there = names(engine)
    if not there:
        raise HostError("There is no saved test yet.", "taketurn-host test save <name>")
    if words and words[0] not in there:
        raise HostError(f'There is no test called "{words[0]}". There are: {", ".join(there)}.', "taketurn-host test")
    results = [check(engine, name) for name in words or there]
    return {"passed": all(one["result"] == "passed" for one in results), "tests": results}


TAPES = {"get_tape", "play_tape", "tape_result"}


def save(engine: Engine, name: str, n: int | None) -> dict:
    if engine.link.game and not TAPES <= engine.link.game.tools:  # no name would help
        raise HostError(*NO_TAPE)
    if not NAME.fullmatch(name) or name in ("save", "watch"):
        raise HostError(f'"{name}" cannot be the name of a test. Use small letters, numbers and _.',
                        "taketurn-host test save dodge")
    try:
        _ready(engine)
    except HostError as error:
        if error.answer["error"] != NOBODY[0]:
            raise
        raise HostError("No game plugged in, and I play the run once more in the game to save it as a test.",
                        "taketurn-host open, and then the same again") from None
    n = n or max((n for n in engine.shelf.numbers() if engine.shelf.tape(n)), default=None)
    tape = n and engine.shelf.tape(n)
    if not tape:
        raise HostError(f"There is no recording of attempt {n}." if n else "There is no recording yet.",
                        "taketurn-host attempts")
    record = engine.shelf.read(n) or {}
    began = time.monotonic()
    played = _play(engine, tape, marks=True)
    if time.monotonic() - began > 40:  # the whole test file has 60 s
        raise HostError("This run is too long for a test.", "a shorter attempt")
    if record.get("hash") and played["hash"] != record["hash"]:
        raise HostError(f"Attempt {n} ended at {record['hash']}, and playing it again ended at {played['hash']}. "
                        "A test needs a run that repeats.", f"taketurn-host replay {n}")
    where = folder(engine)
    where.mkdir(parents=True, exist_ok=True)
    file = where / f"test_{name}.py"
    _generate(engine, tape, played["hash"], file)
    (where / f"{name}.tape.json").write_text(json.dumps({
        **tape, "attempt": n, "result": record.get("result"), "hash": played["hash"],
        "marks": played["marks"], "states": played["states"]}), encoding="utf-8")
    return {"saved": name, "attempt": n, "result": record.get("result"), "hash": played["hash"],
            "file": file.relative_to(engine.link.project.folder).as_posix()}


def _ready(engine: Engine) -> None:
    if not TAPES <= engine.link.wait_for_game().tools:
        raise HostError(*NO_TAPE)
    engine.stop()


def _play(engine: Engine, tape: dict, marks: bool = False, steps: int | None = None) -> dict:
    """Play a tape as fast as it goes. With marks, also a mark for every step and the state once a second,
    or less often in a run of over a minute."""
    second = steps_a_second(tape)
    every = round(second * max(1, math.ceil(tape["steps"] / second / KEPT)))
    asked = engine._tape_args(tape, fast=True, **({"marks": True, "states": every} if marks else {}))
    if steps:
        asked |= {"steps": steps, "inputs": [one for one in tape["inputs"] if one[0] < steps]}
    engine.link._call(engine.link.fresh().page, "play_tape", asked, TAPE_MS)
    ended = engine.link.call("tape_result")
    states = ended.get("states") or []
    last = engine.link.call("get_state")  # the end is the state people ask about, and it rarely falls on a second
    return {"hash": ended["hash"], "marks": ended.get("marks") or [], "states": [*states, [tape["steps"], last]]}


def _generate(engine: Engine, tape: dict, ending: str, file: Path) -> None:
    """The library runs the tape once as an interaction, and writes that run as a pytest file."""
    tt, sid = engine.link.tt, engine.link.wait_for_game().page.sid
    asked = tt.interact(sid, evidence=EvidencePolicy(retention="always"))
    start = {"seed": tape["seed"], "level": tape.get("level", 1)}
    asked.instrument.call("reset", engine._reset_args(engine.link.game, **start), timeout_ms=5000)
    asked.instrument.call("play_tape", engine._tape_args(tape, fast=True), timeout_ms=TAPE_MS)
    asked.instrument.call("tape_result", {}, timeout_ms=5000)
    try:
        run = tt.runs.load(tt.execute(asked.run()).run_id)
        refs = {one.label for one in run.bindings} | ({run.window_target.target_key} if run.window_target else set())
        tt.regression.generate(
            run, output_path=file, session_mode="attach",
            expectations=ExpectationSet((StructuredFieldExpectation(step=3, pointer="/structured/hash", equals=ending),)),
            targets=tuple(WindowTarget(binding_ref=ref, title=engine.link.game.about["name"]) for ref in sorted(refs)))
    except TakeTurnError as error:
        log.warning("test save: %s", error)
        raise HostError(f"TakeTurn could not write this run as a test: {error}", "taketurn-host replay") from None


def check(engine: Engine, name: str, **more) -> dict:
    """One saved test, run by the library's own call against the game that is open. more: what a round adds."""
    _ready(engine)
    file = folder(engine) / f"test_{name}.py"
    saved = json.loads((folder(engine) / f"{name}.tape.json").read_text(encoding="utf-8"))
    seen = {}

    def runner(path: Path) -> RegressionRunResult:
        """The generated file, with our open connection in place of a new one: a page talks to one host."""
        failures = []
        try:
            spec = importlib.util.spec_from_file_location(f"_saved_{name}", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            result = module.run_regression(engine.link.tt, engine.link.wait_for_game().page.sid)
            ended = result.steps[-1].value if result.steps else None
            seen["hash"] = ((ended or {}).get("structured") or {}).get("hash") if isinstance(ended, dict) else None
            module.check_expectations(result)
        except Exception as error:  # a test file may raise anything, and each is a failed test
            failures.append(f"test_{name}: {type(error).__name__}: {error}")
        return RegressionRunResult(path, not failures, int(bool(failures)), 1, tuple(failures))

    ran = engine.link.tt.regression.run_regression(file, runner=runner)
    build = engine.link.call("get_tape").get("build")
    found = {"test": f"test_{name}", "name": name, "result": "passed" if ran.passed else "failed", "failures": list(ran.failures),
             "hash": {"saved": saved["hash"], "now": seen.get("hash")},
             "build": {"saved": saved.get("build"), "now": build}, **more}
    keep = engine.shelf.root / "tests" / name
    if ran.passed:
        (keep / "failure.json").unlink(missing_ok=True)  # it is put right
        return found
    keep.mkdir(parents=True, exist_ok=True)
    if seen.get("hash"):
        found |= _why(engine, saved, keep)
    (keep / "failure.json").write_text(json.dumps(found, indent=2), encoding="utf-8")
    return found


def _why(engine: Engine, saved: dict, keep: Path) -> dict:
    """The first step that went another way, what differs after it, and a picture of it."""
    now = _play(engine, saved, marks=True)
    pairs = zip(saved["marks"], now["marks"], strict=False)
    step = next((i for i, (was, one) in enumerate(pairs) if was != one), None)
    if step is None:  # saved before marks, or the run only ends sooner
        step = min(len(saved["marks"]), len(now["marks"])) or None
        if step is None or len(saved["marks"]) == len(now["marks"]):
            return {}
    later = [one for one in saved["states"] if one[0] > step] or saved["states"][-1:]
    for at, was in later:  # what changed may be back to normal a moment later, so go on until a value differs
        is_now = next((state for on, state in now["states"] if on == at), now["states"][-1][1])
        if changed := differs(was, is_now):
            break
    else:
        at = later[0][0]
    pressed = [one for one in saved["inputs"] if one[0] <= step]
    why = {"step": step, "t": round(step / steps_a_second(saved), 2), "state": {"at": at, "differs": changed},
           "lastInput": pressed[-1] if pressed else None}
    if crash := now["states"][-1][1].get("crash"):
        why["crash"] = told(crash, engine.link.game.page.origin) if engine.link.game else crash
    try:
        _play(engine, saved, steps=step + 1)
        time.sleep(PAINT)
        picture = engine.link.tt.observe.capture(engine.link.wait_for_game().page.sid, label=f"step {step}")
        (keep / f"step-{step}.png").write_bytes(picture.image_bytes)
        why["picture"] = (keep / f"step-{step}.png").relative_to(engine.link.project.folder).as_posix()
    except (TakeTurnError, HostError, OSError, TypeError) as error:  # the step is the news. The picture is extra
        log.warning("no picture of step %s: %s", step, error)
    return why


def differs(was: dict, now: dict) -> list[dict]:
    """The values that changed, the ones a person asks about first, then the biggest change."""
    old, new = _flat(was), _flat(now)
    found = [{"path": path, "saved": old.get(path), "now": new.get(path)}
             for path in [*old, *(path for path in new if path not in old)]
             if path.split(".")[0] not in OURS and old.get(path) != new.get(path)]

    def order(one: dict) -> tuple:
        if one["path"] in FIRST:
            return 0, FIRST.index(one["path"])
        numbers = [value for value in (one["saved"], one["now"])
                   if isinstance(value, int | float) and not isinstance(value, bool)]
        return 1, -abs(numbers[0] - numbers[1]) if len(numbers) == 2 else 0

    return sorted(found, key=order)[:SHOWN]


def _flat(value, path: str = "") -> dict:
    parts = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else None
    if parts is None:
        return {path: value}
    return {key: one for name, part in parts for key, one in _flat(part, f"{path}.{name}" if path else str(name)).items()}

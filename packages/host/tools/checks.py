"""The checks that need a real game in real Chrome, one at a time. Each prints its evidence.

    uv run python -m tools.checks ticks colossus

ticks <game>   60 s at 120 ticks a second: the ticks and the reads
saves          50 saves in one attempt, some broken
acts           the ways to act change in the middle of an attempt
joins          ten hand-overs from a recording to a script
rules          a new rule joins a running fight, five times, without the agent
speed <acts>   how long an action takes
pulled         the socket goes away in the middle of a read
outs           every way out, with real keys down
display        the input display on and off, at full and at slow speed: the same ending and the same caps
"""

import ctypes
import gc
import random
import sys
import threading
import time

from taketurn_host import system
from taketurn_host.attempts import spread
from tools.stage import Stage, until

KEYS = {"left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "space": 0x20}
WALK = 'from taketurn_host import *\n@rule("Walk")\ndef walk(s): return do.move(1, 1), do.dash()\n'


def down() -> list[str]:
    """The keys that Windows itself says are down now."""
    assert system.WINDOWS, "this reads the keyboard through Windows"
    return [name for name, code in KEYS.items() if ctypes.windll.user32.GetAsyncKeyState(code) & 0x8000]


def the_end(stage: Stage) -> dict:
    until(lambda: not stage.engine.fight, 90)
    return stage.engine.shelf.list()[-1]


def same(stage: Stage, n: int) -> None:
    ending, was = stage.same_ending(n)
    print(f"attempt {n} replayed: {ending}. {'Same ending' if was else 'NOT THE SAME ENDING'}")
    assert was


def ticks(game: str) -> None:
    with Stage(game) as stage:
        stage.say("run", live=True, seed=1)
        fight = stage.engine.fight
        began = time.perf_counter()
        one = the_end(stage)
        took = time.perf_counter() - began
        gaps = fight.ticks
        print(f"{game}: {one['result']} at {one['seconds']} s. {len(gaps)} ticks in {took:.1f} s, "
              f"{len(gaps) / (sum(gaps) / 1000):.1f} a second")
        print(f"from tick to tick, ms: {spread(gaps)}. Over 16 ms, as (tick, ms): "
              f"{[(i, round(ms, 1)) for i, ms in enumerate(gaps) if ms > 16]}")
        print(f"reads, ms: {one['readMs']}. Marked slow: {one.get('slowReads', False)}")


def saves() -> None:
    with Stage("colossus") as stage:
        good = stage.script.read_text(encoding="utf-8")
        broken = [good + '@rule("half', good.replace("s.player.health < 40", "s.player.hp < 40"), good + "\n1 / 0\n"]
        stage.say("run", live=True, seed=1)
        fight = stage.engine.fight
        chance, bad, gaps = random.Random(1), 0, fight.ticks
        for i in range(50):
            text = broken[i // 4 % 3] if i % 4 == 3 else good + f"# save {i}\n"
            bad += i % 4 == 3
            stage.script.write_text(text, encoding="utf-8")
            time.sleep(chance.uniform(0.3, 1.5))
        stage.script.write_text(good + "# the last\n", encoding="utf-8")
        assert stage.engine.fight is fight, "the attempt ended before the saves did"
        one = the_end(stage)
        kinds = [line["kind"] for line in stage.log(one["n"])]
        print(f"50 saves, {bad} broken, and one more. Went in: {kinds.count('script')}. Refused: "
              f"{kinds.count('bad save')}. Attempts: {stage.engine.shelf.numbers()}. {one['result']} at "
              f"{one['seconds']} s, {len(one['versions'])} versions. Unplugged: {kinds.count('plugged')}")
        loads = [line["loadMs"] for line in stage.log(one["n"], "script")]
        print(f"loadMs: {spread(loads)}. From tick to tick, ms: {spread(gaps)}. Reads: {one['readMs']}")
        same(stage, one["n"])


def acts() -> None:
    with Stage("colossus") as stage:
        stage.say("run", live=True, seed=1)
        fight = stage.engine.fight
        for way in ("keys", "driver", "both", "keys", "driver"):
            time.sleep(4)
            print(f"{fight.t:5.1f} s, {fight.acts}, down: {down()}. Then {stage.say('acts', acts=way)}")
            if way == "driver":
                time.sleep(0.05)
                print(f"        down now: {down()}")
                assert not down()
        one = the_end(stage)
        print(f"{one['result']} at {one['seconds']} s by {one['acts']}, notes {one.get('notes')}, down: {down()}")
        print(f"real presses: {sum(line['down'] for line in stage.log(one['n'], 'key'))}")
        assert not down()
        same(stage, one["n"])


def joins() -> None:
    with Stage("colossus") as stage:
        link, first = stage.host.link, stage.fight(seed=1)
        print(f"the recording: {first['result']} at {first['seconds']} s, {first['hash']}")
        same(stage, first["n"])
        old = stage.engine.shelf.tape(first["n"])
        text = stage.script.read_text(encoding="utf-8")
        stage.script.write_text(text.replace("keep=16", "keep=14"), encoding="utf-8")  # not the script that recorded

        def at(tape: dict, step: int) -> tuple:
            inputs = [line for line in tape["inputs"] if line[0] < step]
            ending = link.call("play_tape", {"seed": tape["seed"], "level": tape.get("level", 1), "steps": step,
                                             "inputs": inputs, "fast": True})
            hero = link.call("get_state")["player"]
            return ending["hash"], hero["x"], hero["z"]

        good = 0
        for i, seconds in enumerate((3, 8, 14, 19.5, 26, 33, 41, 47.25, 52, 57)):
            one = stage.fight(**{"from": first["n"]}, at=seconds, fast=i % 5 != 0)
            new, step = stage.engine.shelf.tape(one["n"]), round(seconds * 60)
            here, there = at(old, step - 1), at(new, step - 1)
            its = next((line[0] for a, line in zip(old["inputs"] + [None] * 9999, new["inputs"], strict=False)
                        if a != line), None)
            ending, was = stage.same_ending(one["n"])
            good += here == there and was and its >= step
            print(f"at {seconds:>5} s, step {step - 1}: recording {here}, joined {there}, "
                  f"{'the same' if here == there else 'NOT THE SAME'}. First input that is not the recording's: step "
                  f"{its}. {one['result']} at {one['seconds']} s, {ending}, "
                  f"{'same ending' if was else 'NOT THE SAME ENDING'}")
        print(f"{good} of 10")
        assert good == 10


def rules() -> None:
    with Stage("colossus") as stage:
        text = stage.script.read_text(encoding="utf-8")
        head, _, rest = text.partition('@rule("When a foot is over you')
        link = stage.host.link
        stage.say("run", live=True, seed=1)
        fight = stage.engine.fight
        for i in range(5):
            time.sleep(4)
            before = link.call("get_state")
            name = f"New rule {i + 1}"
            new = f'@rule("{name}", every=1)\ndef new(s): return do.move(around(s.player, s.boss, keep=16))\n\n\n'
            began = time.time()
            stage.script.write_text(f'{head}{new}@rule("When a foot is over you{rest}', encoding="utf-8")
            line = until(lambda name=name: [one for one in stage.log(fight.n, "rule") if one["rule"] == name])[0]
            after = link.call("get_state")
            fired = fight.first_step / 1000 + line["t"]
            load = stage.log(fight.n, "script")[-1]
            print(f"{name}: saved to fired {fired - began:.3f} s, loadMs {load['loadMs']}. Attempt "
                  f"{stage.engine.fight.n}, seed {before['seed']} and {after['seed']}, the game's clock "
                  f"{before['time']} and {after['time']}")
            assert stage.engine.fight is fight and before["seed"] == after["seed"] and after["time"] > before["time"]
        one = the_end(stage)
        print(f"{one['result']} at {one['seconds']} s")
        same(stage, one["n"])


def speed(way: str) -> None:
    with Stage("colossus") as stage:
        stage.say("run", live=True, seed=1, acts=way)
        fight = stage.engine.fight
        one = the_end(stage)
        print(f"{way}: actMs {spread(fight.act_ms)}. {one['result']} at {one['seconds']} s. Notes: {one.get('notes')}")
        print(f"all of them, ms: {[round(ms, 1) for ms in sorted(fight.act_ms)]}. Reads: {one['readMs']}")
        same(stage, one["n"])


def with_keys_down(check) -> None:
    """Run a check that needs real keys down. Another program may take the front, and then no key goes down at all.
    We never pull our window back: we close it, wait, and open a new one."""
    for _ in range(5):
        with Stage("colossus") as stage:
            stage.script.write_text(WALK, encoding="utf-8")
            stage.say("run", live=True, seed=1, acts="keys")
            try:
                until(lambda: len(down()) > 1, 2)
            except AssertionError:
                print(f"no key went down: {stage.engine.attempts({'last': 1})[0].get('notes')}. Once more")
            else:
                return check(stage)
        time.sleep(3)
    raise AssertionError("another program kept the front")


def pulled() -> None:
    with_keys_down(pull_three_times)


def pull_three_times(stage: Stage) -> None:
    from taketurn.instrument.ttic.connection import TticConnection

    link, real, pull = stage.host.link, stage.host.link._call, []

    def call(page, name, *more, **also):
        if name == "get_state" and pull:
            pull.clear()
            for one in gc.get_objects():
                if isinstance(one, TticConnection) and not one.is_closed and str(one.session_id) == page.sid:
                    one._receiver_task.get_loop().call_soon_threadsafe(one._socket._websocket.transport.abort)
        return real(page, name, *more, **also)

    link._call = call
    fight = stage.engine.fight
    for _ in range(3):
        until(down)
        began, ticks_before = time.monotonic(), len(fight.ticks)
        pull.append(1)
        until(lambda: not pull and not down())
        print(f"pulled at {fight.t:.3f} s: no key down after {(time.monotonic() - began) * 1000:.0f} ms", end="")
        until(down)
        print(f", plays again after {time.monotonic() - began:.2f} s, {len(fight.ticks) - ticks_before} ticks later")
    stage.say("stop")
    print(f"plugged: {[(line['t'], line['on']) for line in stage.log(fight.n, 'plugged')]}, down: {down()}")
    assert not down()
    stage.say("run", live=True, seed=2)
    until(lambda: stage.engine.fight.t > 0.5)
    print(f"next attempt: {stage.engine.fight.n}, seed 2, playing at {stage.engine.fight.t:.2f} s")
    stage.say("stop")


def outs() -> None:
    for way in ("stop", "a stuck rule", "the page is loaded again", "the tab is closed", "the host is stopped"):
        with_keys_down(lambda stage, way=way: leave(stage, way))


def leave(stage: Stage, way: str) -> None:
    held, began, page = down(), time.monotonic(), stage.host.link.game.page
    if way == "stop":
        stage.say("stop")
    elif way == "a stuck rule":
        stage.script.write_text(WALK.replace("return", "\n    while s.time > 1: pass\n    return"), encoding="utf-8")
        until(lambda: stage.log(1, "stuck"))
    elif way == "the page is loaded again":
        stage.host.link.call("reload")
    elif way == "the tab is closed":
        ctypes.windll.user32.PostMessageW(int(page.handle), 0x0010, 0, 0)  # WM_CLOSE, to our own window
    else:
        threading.Thread(target=stage.host.stop).start()
    until(lambda: not down())
    took = time.monotonic() - began
    time.sleep(0.3)
    print(f"{way}: {held} down before, none after {took:.2f} s, and 0.3 s later {down()}")
    assert not down()


def display() -> None:
    """A fight the script loses, so it is short. The caps come from the log, each on the step the replay had reached."""
    with Stage("colossus", "?late=500") as stage:
        n = stage.fight(seed=1)["n"]
        feed, put = stage.engine.feed, stage.engine.feed.put
        endings, lit = set(), []
        for shown in (False, True):
            if shown:
                stage.host.host.show("input", at=(1500, 40), scale=1)
                time.sleep(2)
            for speed in (1, 0.5):
                waiting, spans = [], []

                def hear(what, /, waiting=waiting, spans=spans, **line):
                    if what == "input":
                        waiting.append((line["control"], line["down"], round(line["t"], 3)))
                    elif what == "tick":
                        spans += [(*one, line["step"]) for one in waiting]
                        waiting.clear()
                    return put(what, **line)

                feed.put = hear
                answer = stage.say("replay", n=n, speed=speed)
                feed.put = put
                endings.add((answer["hash"], answer["was"]))
                lit.append(spans)
                print(f"display {'on' if shown else 'off'}, speed {speed}: {answer['hash']}, was {answer['was']}. {len(spans)} caps down or up")
        apart = [max(abs(a[3] - b[3]) for a, b in zip(lit[0], other, strict=True)) for other in lit[1:]]
        print(f"the same caps in the same order: {all([a[:3] for a in one] == [a[:3] for a in lit[0]] for one in lit)}. "
              f"Steps apart from the first, at most: {apart}")
        assert len(endings) == 1 and len(set(*endings)) == 1 and lit[0] and max(apart) <= 1


if __name__ == "__main__":
    name, *more = sys.argv[1:] or ["help"]
    if name not in ("ticks", "saves", "acts", "joins", "rules", "speed", "pulled", "outs", "display"):
        sys.exit(__doc__)
    globals()[name](*more)

"""A small game with no picture: 60 steps a second unless a test asks for another pace, a tape, a hold and an ending. A test sets the rest of its state."""

import hashlib
import json
import threading
import time
import uuid

from tests.stub_page import ACTIONS, StubPage

WORLD = {
    "player": {"health": 80, "dashReady": True},
    "boss": {"x": 0, "z": 0, "hitsIn": 9, "inDanger": False, "aim": {"x": 1, "z": 1}, "open": False,
             "weak": {"x": 0, "z": 1}},
    "packs": [{"x": 3, "z": 4}], "view": {"yaw": 0},
}


class StubGame(StubPage):
    """world: what the state says besides the hero's place. Change it at any time.

    ends: the step of the ending, and how it ends. levels: reset takes a level. seeds: it takes a seed.
    rate: its steps in a second. Its tape says so when that is not 60.
    """

    def __init__(self, port, ends=None, result="died", levels=False, tape=True, seeds=True, rate=60, notes=None, **options):
        self.ends, self.result, self.levels, self.has_tape, self.seeds = ends, result, levels, tape, seeds
        self.rate = rate
        self.slow_look = 0  # seconds before a read answers
        self.world = json.loads(json.dumps(WORLD))
        self.guard = threading.RLock()
        self.given = []  # every call with its arguments and when it came, but the reads
        self.crash, self.person, self.deaf = None, False, threading.Event()
        self.hurt = {}  # his health from these steps on
        self.shuts = False  # boss.hitsIn falls a little in every step
        self.refuse = None  # an action the game says no to
        self.slow_reset = self.loads_for = 0  # seconds: before reset answers, and after it, when nothing answers
        self.frozen = False  # its loop has stopped, and the page still answers
        self.build = "1"
        self.notes = notes or {}  # what describe says of its values
        self.loads = True  # its newest build. One that does not load never comes back
        self.slow_from = None  # a changed game: from this step he walks at half his pace
        self.marks = self.every = None
        self.acts = None
        self._new(1, 1)
        super().__init__(port, **options)

    def _new(self, seed, level):
        self.seed, self.level, self.step, self.x, self.z = seed, level, 0, seed / 10, 0.0
        self.way, self.inputs, self.queue, self.until, self.steps = (0, 0), [], [], 0, 0
        self.done, self.held, self.first_step = False, False, None
        self.last = time.monotonic()
        self.playing = False
        self.dashes = 0

    # `over` is the page's own word for "closed", so the game's end is `done`.

    def _apply(self, name, args):
        self.inputs.append([self.step, name, args])
        if name == "move":
            self.way = args[0], args[1]
        elif name == "dash":
            self.dashes += 1

    def _advance(self, steps):
        for _ in range(steps):
            if self.done:
                return
            if self.playing and self.until and self.step >= self.until:
                self.playing = False  # the hand-over
            if self.playing:
                while self.queue and self.queue[0][0] <= self.step:
                    _, name, args = self.queue.pop(0)
                    self._apply(name, args)
            self.first_step = self.first_step or round(time.time() * 1000)
            pace = 0.05 if self.slow_from is not None and self.step >= self.slow_from else 0.1
            self.x, self.z = self.x + self.way[0] * pace, self.z + self.way[1] * pace
            self.step += 1
            if self.shuts:
                self.world["boss"]["hitsIn"] = 9 - self.step / 60
            if self.hurt and self.step in self.hurt:
                self.world["player"]["health"] = self.hurt[self.step]
            if self.playing and self.marks is not None:
                self.marks.append(self._hash())
                if self.step % self.every == 0:
                    self.states.append([self.step, self._state()])
            last = self.steps if self.playing and not self.until else self.ends
            if last and self.step >= last:
                self.done = True

    def _catch_up(self):
        now = time.monotonic()
        if self.held or self.frozen:
            self.last = now
            return
        steps = int((now - self.last) * self.rate)
        self.last += steps / self.rate
        self._advance(steps)

    def _hash(self):
        return hashlib.sha256(json.dumps([self.step, round(self.x, 6), round(self.z, 6), self.dashes]).encode()
                              ).hexdigest()[:8]

    def _answer(self, message):
        if message["method"] == "tools/list":
            names = [*ACTIONS, "get_state", "describe", "set_acts", "reset", "taketurn.readiness", "hold",
                     "show_rules", "reload", *(["get_tape", "play_tape", "tape_result"] if self.has_tape else [])]
            return {"result": {"tools": [{"name": n, "inputSchema": {"type": "object"}} for n in names]}}
        if message["method"] != "tools/call":
            return self._offer(message)
        name, args = message["params"]["name"], message["params"].get("arguments", {})
        while self.deaf.is_set() and not self.over:
            time.sleep(0.01)
        if name == "get_state":
            time.sleep(self.slow_look)
        with self.guard:
            self._catch_up()
            if name != "get_state":
                self.given.append((name, args, time.monotonic()))
            body = self._do(name, args)
        failed = isinstance(body, str)
        return {"result": {"content": [{"type": "text", "text": body if failed else json.dumps(body)}],
                           "structuredContent": {"error": body} if failed else body, "isError": failed}}

    def _do(self, name, args):
        if name in ACTIONS:
            if self.done:
                return "The run is over. Call reset"
            if name == self.refuse:
                return "Dash is not ready. Ready in 0.7 s"
            self._apply(name, [round(args[key], 3) for key in ("x", "z")] if name == "move" else [])
            return {}
        if name == "get_state":
            return self._state()
        if name == "describe":
            takes = {**({"seed": {"type": "integer"}} if self.seeds else {}), **({"level": {"type": "integer"}} if self.levels else {})}
            return {"name": "Stub", "about": self.notes, "actions": ACTIONS, "tools": {"reset": {"args": takes}}}
        if name == "taketurn.readiness":
            return {"ready": True}
        if name == "set_acts":
            self.acts = args["acts"]
        if name == "hold":
            self.held = args["on"]
        if name == "reload":
            threading.Timer(0.02, self._load_again).start()
            return {"reloading": True}
        if name == "reset":
            time.sleep(self.slow_reset)
            self.crash = None
            if self.loads_for:
                self.deaf.set()
                threading.Timer(self.loads_for, self.deaf.clear).start()
            self._new(args.get("seed", 1), args.get("level", 1))
        if name == "get_tape":
            return {"game": "stub", "build": self.build, "seed": self.seed, "level": self.level, "steps": self.step,
                    "firstStepAt": self.first_step, "inputs": self.inputs,
                    **({} if self.rate == 60 else {"stepsPerSecond": self.rate})}
        if name == "play_tape":
            self._new(args["seed"], args["level"])
            self.queue, self.until, self.steps = list(args["inputs"]), args.get("until", 0), args["steps"]
            self.playing = True
            self.marks, self.states, self.every = [] if args.get("marks") else None, [], args.get("states") or 60
            if args.get("fast"):
                self._advance(self.until or self.steps)
                if not self.until:
                    return {"done": True, "hash": self._hash(), "summary": {}}
            return {"started": True}
        if name == "tape_result":
            kept = {"marks": self.marks, "states": self.states} if self.marks else {}
            return {"done": True, "hash": self._hash(), "summary": {}, **kept} if self.done else {"done": False}
        return {}

    def _load_again(self):
        """The same window with a new page in it."""
        self.id, self.over = uuid.uuid4().hex[:8], not self.loads
        with self.guard:
            self._new(1, 1)
            self.crash, self.frozen = None, False
        self.hang_up()

    def _state(self):
        world = json.loads(json.dumps(self.world))
        world["player"] = {"x": self.x, "z": self.z, **world["player"]}
        control = "tape" if self.playing else "person" if self.person else "script"
        if self.playing and self.until and self.step >= self.until:
            control = "script"
        ended = self.done and not self.playing
        return {**world, "time": round(self.step / self.rate, 3), "over": ended, "won": ended and self.result == "won",
                "killedBy": "ring" if ended and self.result == "died" else None, "seed": self.seed,
                "control": control, "held": self.held, "crash": self.crash}

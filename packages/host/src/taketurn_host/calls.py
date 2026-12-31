"""The agent's calls: what it says will happen, and how that went. https://taketurn.favur.dev/docs/packages

A call with a check is judged by the host, from the game's own state, so nobody marks their own work. One without a check stays
an open question until the agent says how it went.
"""

from taketurn_host.look import word
from taketurn_host.parts import PATH, at, clean, size
from taketurn_host.project import HostError

TESTS = ("is", "not", "above", "below", "rises", "falls")
MOST = 280  # letters, of a call or a comment
OPEN = 3  # calls at a time. More than that is no longer a story
WRONG = "predict with a text, and with path and test when the host should check it"


def short(text, what: str) -> str:
    kept = clean(text) if isinstance(text, str) else ""
    if not kept or len(kept) > MOST:
        raise HostError(f"{what} is one line of 1 to {MOST} letters.", "say it shorter" if kept else "say something")
    return kept


class Call:
    def __init__(self, text: str, check: dict | None, until, any_time: bool, state: dict, turn, t: float):
        self.text, self.check, self.any_time = text, check, any_time
        self.until, self.turn, self.t = until, turn, t
        self.state, self.how = "open", None  # open, then right, wrong or told
        self.early = False  # it was made before the match that it is about
        self.was = at(state, check["path"]) if check else None

    def judge(self, state: dict, turn, t: float, over: bool) -> bool:
        """True when this look settled it."""
        if self.state != "open" or not self.check:
            return False
        true, due = self._true(state), over or (self._later(turn) if self.until == "turn" else t - self.t >= self.until if self.until != "end" else False)
        if not (due or true and self.any_time):
            return False
        self.state = "right" if true else "wrong"
        path, now = self.check["path"], at(state, self.check["path"])
        self.how = f"{path.split('.')[-1]}: {word(self.was)}, then {word(now)}" if self.was != now else f"{path.split('.')[-1]}: still {word(now)}"
        return True

    def _later(self, turn) -> bool:
        return turn is not None and turn != self.turn

    def due(self, turn, over: bool) -> bool:
        """An open one that the agent has to settle itself."""
        return self.state == "open" and not self.check and (over or self._later(turn))

    def _true(self, state: dict) -> bool:
        now, how, value = at(state, self.check["path"]), self.check["test"], self.check["value"]
        if how in ("is", "not"):
            return (now == value and isinstance(now, bool) == isinstance(value, bool)) == (how == "is")
        now, before = size(now), size(self.was)
        if now is None:
            return False
        if how in ("rises", "falls"):
            return before is not None and (now - before if how == "rises" else before - now) >= (value or 1e-9)
        return now > value if how == "above" else now < value

    def says(self) -> dict:
        return {"text": self.text, "state": self.state, **({"how": self.how} if self.how else {})}


class Calls:
    """The calls of one match."""

    def __init__(self):
        self.all: list[Call] = []

    @property
    def last(self) -> Call | None:
        return self.all[-1] if self.all else None

    def open(self) -> list[Call]:
        return [one for one in self.all if one.state == "open"]

    def score(self) -> dict:
        judged = [one for one in self.all if one.state in ("right", "wrong")]
        return {"right": sum(one.state == "right" for one in judged), "of": len(judged)}

    def make(self, args: dict, state: dict, turn, t: float) -> Call:
        text, path, test, value = short(args.get("text"), "A call"), args.get("path"), args.get("test"), args.get("value")
        until = "turn" if args.get("until") is None else args["until"]
        if until not in ("turn", "end") and (isinstance(until, bool) or not isinstance(until, int | float) or not 0 < until <= 3600):
            raise HostError('until is "turn", "end" or a number of seconds.', WRONG)
        if turn is None and until == "turn":  # a game without turns
            until = "end"
        if (path is None) != (test is None):
            raise HostError("A check needs a path and a test, or neither.", WRONG)
        if path is not None:
            if not isinstance(path, str) or not PATH.fullmatch(path) or at(state, path) is None:
                raise HostError(f'The state has no "{str(path)[:60]}" now, so I could not check that.', "get_state, and take a path from it")
            if test not in TESTS:
                raise HostError(f"test is one of: {', '.join(TESTS)}.", WRONG)
            if test in ("above", "below") and (isinstance(value, bool) or not isinstance(value, int | float)):
                raise HostError(f"{test} needs a number as its value.", WRONG)
            if test in ("rises", "falls") and value is not None and (isinstance(value, bool) or not isinstance(value, int | float)):
                raise HostError(f"{test} takes a number, how far at least, or no value.", WRONG)
            if test not in ("is", "not") and size(at(state, path)) is None:
                raise HostError(f"{path} is no number, so {test} says nothing about it.", 'the test "is"')
        if len(self.open()) >= OPEN:
            raise HostError(f"{OPEN} calls are open already.", "wait for one, or say how one went with resolve_call")
        call = Call(text, {"path": path, "test": test, "value": value} if path else None, until, args.get("any_time") is True, state, turn, t)
        self.all.append(call)
        return call

    def settle(self, args: dict) -> Call:
        """The agent says how one without a check went."""
        call = next((one for one in self.all if one.state == "open" and not one.check), None)
        if not call:
            raise HostError("No call of yours waits for an answer.", "predict")
        call.how = short(args.get("how"), "What happened")
        right = args.get("right")
        call.state = "told" if right is None else "right" if right else "wrong"
        return call

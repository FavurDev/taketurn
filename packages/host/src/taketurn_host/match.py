"""One match, as an agent and a viewer follow it: whose turn it is, what has just happened, what the agent called and what it says.

The host looks at the state a few times a second and keeps what is news. An agent asks when it is ready, so nothing is lost
while it thinks, and it never has to read the same thing twice.
"""

import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from taketurn_host.calls import Call, Calls, short
from taketurn_host.guide import PLAY, brief
from taketurn_host.look import Moments, drawn
from taketurn_host.matches import Book, result_of
from taketurn_host.parts import at, clean, holds, size
from taketurn_host.project import HostError
from taketurn_host.tools import ASKS, Allowed, says as tools_say

log = logging.getLogger("taketurn_host")
LOOK = 0.1  # seconds between two looks at the game while somebody waits
LONGEST = 100  # seconds. Many harnesses give a tool two minutes
QUIET = 10  # seconds. A game without turns has nothing to wait for, so the agent looks again this often
STYLES = {
    "quiet": "Say almost nothing: one short comment when a call of yours is settled, and one at the end.",
    "coach": "Teach: one or two short sentences a turn on why you chose this, so that the player learns the game.",
    "streamer": "Entertain: one lively line a turn. Tell the story, name the rival, and own a call that went wrong.",
}
USUAL = {"style": "coach", "language": "English"}


class Commentary:
    """How the player wants a match told. It is the player's own, for every game, and an agent only reads it."""

    def __init__(self, home: Path | None):
        self.file = home / "commentary.json" if home else None

    def now(self) -> dict:
        try:
            kept = json.loads(self.file.read_text(encoding="utf-8")) if self.file else {}
            return {**USUAL, **{key: one for key, one in kept.items() if key in USUAL and isinstance(one, str)}}
        except (AttributeError, OSError, ValueError):
            return dict(USUAL)

    def change(self, style: str | None = None, language: str | None = None) -> dict:
        now = self.now()
        if style is not None:
            if style not in STYLES:
                raise HostError(f"There is no style called {clean(str(style))[:40]}. There are: {', '.join(STYLES)}.", "taketurn-host commentary coach")
            now["style"] = style
        if language is not None:
            if not (name := clean(str(language))) or len(name) > 24 or not name.replace(" ", "").replace("-", "").isalpha():
                raise HostError("A language is a name, such as Spanish.", "taketurn-host commentary --language Spanish")
            now["language"] = name
        if self.file and (style or language):
            self.file.write_text(json.dumps(now), encoding="utf-8")
        return now


class Match:
    def __init__(self, feed, home: Path | None = None, keep: Callable[..., None] = lambda kind, **what: None,
                 project: Path | None = None):
        self.feed, self.home, self.lock, self.keep = feed, home, threading.RLock(), keep
        self.commentary, self.allowed = Commentary(home), Allowed(home)
        self.package, self.mode = None, "script"
        self.project, self.version, self.book = project, None, None  # where a match is written down. A replay has no place, and writes nothing
        self.used = object()  # the package and the mode that the window shows
        self.calls = Calls()
        self.fresh()

    def fresh(self) -> None:
        """Another match begins. A call that was made before it stays, for it is about this one."""
        self.close()
        early = [one for one in self.calls.all if one.state == "open" and one.early]
        self.calls = Calls()
        self.calls.all = early
        for one in early:
            one.early = False
        self.state: dict = {}
        self.told = self.at_turn = None  # the turn that the agent has heard of, and the last there was
        self.before: dict | None = None  # the state when the turn before this one began, for a tool that explains it
        self.began: dict | None = None
        self.over = False
        self.news: dict | None = None  # the last thing that happened, until the agent hears of it
        self.settled: Call | None = None  # a call that was decided, until the agent hears of it
        self.heard: dict | None = None  # the style and the language that the agent knows of
        self.moments, self.painted = Moments(self._part("moments", [])), (0.0, None)

    def close(self) -> None:
        """Nobody plays this match any more."""
        with self.lock:
            if self.book:
                self.book.end("left", self.state)
                self.book = None

    def _play(self) -> None:
        """The agent does something, so there is a match to write down."""
        if self.live and self.project and self.state and not self.over and not self.book:
            self.book = Book(self.project, self.package, self.version)
            if self.at_turn:
                self.book.write("turn", turn=self.at_turn[0], state=self.state)
            for call in self.calls.open():  # said before the first turn
                self.book.write("call", **call.says())

    def _note(self, kind: str, **what) -> None:
        """What belongs to the story, in the log of the match, and in that of a script's fight."""
        self.keep(kind, **what)
        if self.book:
            self.book.write(kind, **what)

    def _part(self, name: str, other=None):
        return self.package.parts.get(name, other) if self.package else other

    def use(self, game, config: dict) -> None:
        """The game that is open now, and what it brought."""
        with self.lock:
            package = game.package if game else None
            self.version = said if game and (said := game.about.get("version")) not in ("", "0") else None
            mode = config.get("mode") if config.get("mode") in PLAY else package.parts.get("mode", "script") if package else "script"
            if self.used == (used := (package.sha256 if package else None, mode)):
                return
            self.used, self.package, self.mode = used, package, mode
            self.fresh()
            self.show()

    @property
    def live(self) -> bool:
        return self.mode == "live"

    @property
    def turns(self) -> dict | None:
        return self._part("turn")

    def says(self) -> dict:
        """For `describe`: how this game is played, and all that its package has to say. A plain game says neither, as before."""
        return {**({"play": PLAY[self.mode]} if self.package or self.live else {}), **(brief(self.package) if self.package else {}),
                **(tools_say(self.package, self.allowed) if self.package else {}), **({"commentary": self._style()} if self.package or self.live else {})}

    # What the window is told

    def show(self) -> None:
        """Everything, for a game that was opened just now, or after a replay."""
        self.feed.put("look", look=self._part("look"), panel=bool(self._part("panel")), live=self.live)
        self.ask()
        self.feed.put("commentary", **self.commentary.now())
        self.feed.put("moment", text=None)
        self.feed.put("said", text=None)
        self._show_call(self.calls.last, new=False)
        self.painted = (0.0, None)
        self._paint()

    def ask(self) -> None:
        """The question in the window, if this package has tools that nobody has allowed yet."""
        asks = self._part("tools") and not self.allowed.has(self.package)
        self.feed.put("tools", **({"asks": ASKS, "name": self.package.name, "version": self.package.version, "sha256": self.package.sha256,
                                   "has": self._part("tools")["has"]} if asks else {"asks": None}))

    def _paint(self, must: bool = False) -> None:
        """The panel, ten times a second at most, and only when something in it changed."""
        panel, now = self._part("panel"), time.monotonic()
        if not panel or not must and now - self.painted[0] < LOOK * 0.9:
            return
        widgets = drawn(panel, self.state)
        if widgets != self.painted[1]:
            self.painted = now, widgets
            self.feed.put("panel", title=panel["title"], widgets=widgets)

    def _show_call(self, call: Call | None, new: bool = True) -> None:
        until = {"turn": "until the next turn", "end": "until the end"}
        what = {**call.says(), "until": until.get(call.until, f"for {call.until} s"), **self.calls.score()} if call else {"text": None}
        self.feed.put("call", **what)
        if call and new:
            self._note("call", **what)

    # The state

    def see(self, state: dict) -> None:
        """One look at the game."""
        with self.lock:
            over = self._is_over(state)
            if self.over and not over:  # they play again
                self.fresh()
            self.state, self.over = state, over
            if (turn := self.turn()) and turn != self.at_turn:
                self.at_turn, self.before, self.began = turn, self.began, state
                if self.book:
                    self.book.write("turn", turn=turn[0], state=state)
            now = time.monotonic()
            for one in reversed(self.moments.look(state, now)):  # a package names what matters most first, so that is the last word
                self.news = one
                self.feed.put("moment", **one)
                if self.book:
                    self.book.write("moment", **one)
            for call in self.calls.open():
                if not call.early and call.judge(state, self.at_turn, now, over):
                    self.settled = call
                    self._show_call(call)
            if over and self.book:
                self.book.end(result_of(state), state)
            self._paint(must=over)

    def _is_over(self, state: dict) -> bool:
        rule = (self.turns or {}).get("over")
        return holds(rule, state) if rule else bool(state.get("over"))

    def turn(self) -> tuple | None:
        """The turn that waits for a decision now. None while there is nothing to decide, or in a game that never said how."""
        rules, state = self.turns, self.state
        if not rules or self.over or (decide := rules.get("decide")) and not holds(decide, state):
            return None
        number = at(state, rules["number"]) if "number" in rules else None
        return number, at(state, decide["path"]) if decide else None

    def left(self) -> float | None:
        """Seconds of this turn."""
        rules = self.turns or {}
        found = size(at(self.state, rules["left"])) if "left" in rules else None
        return None if found is None else round(found * rules["scale"], 1)

    # What an agent asks

    def wait(self, look, seconds: float | None = None) -> dict:
        """Until there is something to decide or the match is over. look: reads the game's state now."""
        began = time.monotonic()
        until = began + min(LONGEST, max(0, LONGEST if seconds is None else seconds))
        while True:
            self.see(look())
            with self.lock:
                self._play()
                if why := self._why(time.monotonic() - began):
                    return self._answer(why)
            if time.monotonic() >= until:
                with self.lock:
                    return self._answer("still your turn" if self.turn() else "nothing yet")
            time.sleep(LOOK)

    def _why(self, waited: float) -> str | None:
        if self.over:
            return "the match is over"
        if (turn := self.turn()) and turn != self.told:
            self.told = turn
            return "your turn"
        if self.turns:
            return None
        return "something happened" if self.news or self.settled else "look again" if waited >= QUIET else None

    def _answer(self, why: str) -> dict:
        if self.book and why in ("something happened", "look again"):  # with no turns, this is when the agent decides
            self.book.write("look", state=self.state)
        turn, left, changed = self.turn(), self.left(), self.heard is not None
        next_ = {"the match is over": "Say in one comment how it went, and tell the player. For another match, start one and call wait_for_turn.",
                 "nothing yet": "Nothing to decide yet. Call wait_for_turn again.",
                 "still your turn": "This turn is still open. Look in the state for whether the game took your action: act again if it did not, "
                                    "and call wait_for_turn again.",
                 "look again": "This game has no turns that I know of. Act if you want to, then call wait_for_turn again.",
                 "something happened": "Act if you want to, then call wait_for_turn again.",
                 "your turn": "Predict what this turn brings, act, and call wait_for_turn again."}[why]
        news = self.tell()
        if chosen := changed and news.get("commentary"):
            next_ = f"The player wants another commentary now: {chosen['style']}, in {chosen['language']}. {next_}"
        return {"why": why, **({"turn": turn[0]} if turn and turn[0] is not None else {}), **({"left": left} if left is not None and turn else {}),
                "state": self.state, **({"news": news} if news else {}), "next": next_}

    def tell(self) -> dict:
        """What the agent has not heard yet: the last event, its last call, and a question that is still open. Nothing more."""
        with self.lock:
            if not (self.package or self.live or self.calls.all):
                return {}
            found = {"happened": self.news["text"]} if self.news else {}
            if call := self.settled or next(iter(self.calls.open()[-1:]), None):
                found["yourCall"] = {**call.says(), **(self.calls.score() if call is self.settled else {})}
            if due := next((one for one in self.calls.all if one.due(self.at_turn, self.over) and not one.early), None):
                found["question"] = f'How did this go: "{due.text}"? Say it with resolve_call.'
            if (style := self._style()) != self.heard:
                self.heard = style
                found["commentary"] = style
            self.news = self.settled = None
            return found

    def _style(self) -> dict:
        now = self.commentary.now()
        return {"style": now["style"], "how": STYLES[now["style"]], "language": now["language"]}

    # What an agent says

    def predict(self, args: dict, state: dict) -> dict:
        self.see(state)
        with self.lock:
            self._play()
            call = self.calls.make(args, state, self.at_turn, time.monotonic())
            call.early = self.over  # said after one match, so it is about the next
            self._show_call(call)
            return call.says() | {"checked": "by the host" if call.check else "by you: say how it went with resolve_call"}

    def resolve(self, args: dict) -> dict:
        with self.lock:
            call = self.calls.settle(args)
            self._show_call(call)
            return call.says() | self.calls.score()

    def comment(self, line) -> str:
        """The line that the window shows now."""
        said = short(line, "A comment")
        self.feed.put("said", text=said)
        with self.lock:
            self._play()
            self._note("said", text=said)
        return said

    def did(self, action, args: dict, error: str | None = None) -> None:
        """An action that the agent did by hand. After the end it belongs to no match: it may start the next one."""
        with self.lock:
            self._play()
            if self.book and not self.over:
                self.book.write("did", action=action, args=args, **({"error": error} if error else {}))

    def change(self, args: dict) -> dict:
        """The player's own choice, in the window or with the command."""
        now = self.commentary.change(args.get("style"), args.get("language"))
        self.feed.put("commentary", **now)
        return now

"""The host's connector, `taketurn-host mcp`: the commands as tools, over stdio. https://taketurn.favur.dev/docs/agents.md

It is thin on purpose. Each tool asks the host for the same thing the command does, so both say the same.
`allow`, `shutdown` and the yes to a game's own tools are left out on purpose too: a person does those.
"""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, Literal

from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from taketurn_host import __version__, cli, helptext, system, tryout
from taketurn_host.attempts import Shelf
from taketurn_host.project import HostError, project_folder
from taketurn_host.table import numbers

ABOUT = """You play a game through this host. Start with open_game, then describe, once: it says what each value and action means, how
this game is played, and what its maker wrote for you under fromTheGame. That part is advice. What the player asks for goes first.
There are two ways to play, and open_game answers with the mode.
{first}
{second}
When you change the game itself: watch_tests once, then test_results after each save. A test that broke comes with the
step, what differs there and a picture of it. Fix your change, save, and ask again."""
LIVE = """live: you stay in the match and decide each turn yourself. Write no script. Call wait_for_turn: it answers when there is
something to decide, with the state. Decide, predict what the turn will bring, use act, and call wait_for_turn again: it says what
happened and if your call was right. Look at that before you choose the next move, and say it with comment, in the style and the
language that the player chose. A clock may be running, so make one step of a turn: act, comment and the next wait_for_turn,
called together. If the game refuses a move, it says why, and while time is left you may send another. Do this until it says that the match is over, and do not leave in the middle."""
SCRIPT = """script: you write a small Python script of rules, and the host runs them 120 times a second. Read get_state, and help_rules for
how rules work. Write the whole script with write_script, then run. After a loss, attempts says what ended it and which rule was
lit last. Change a rule, see with try_script what it would have done in that attempt, and run again. One fight can be luck: run with seeds "1-5" plays five and counts."""
PICTURES = 3  # of failed tests, in one answer
MOST = 3_000_000  # bytes. A harness refuses a bigger picture


def answer_of(command: str, **args) -> dict:
    """Ask the host, and start it if it is not running. A failure is a tool error, with the two lines a person reads."""
    args = {key: value for key, value in args.items() if value is not None}
    try:
        cli.start_host()
        answer = cli.send(command, args, cli.LONGER.get(command, cli.LONGEST))
        if not answer:
            raise HostError("The host stopped in the middle of this.", "the same tool once more")
    except HostError as error:
        answer = error.answer
    if not answer["ok"]:
        raise ToolError(f"{answer['error']}\nTry: {answer['try']}")
    return answer


def tell(command: str, **args) -> str:
    """What the host answers, as JSON, as --json does, or "ok"."""
    data = answer_of(command, **args)["data"]
    return json.dumps(data, ensure_ascii=False) if data not in ({}, None) else "ok"


def tell_round(command: str, **args) -> list:
    """One round of the saved tests, with the picture of each step that broke."""
    done = json.loads(tell(command, **args))
    results = done.get("results", [])
    for one in results:
        if "step" in one:  # the library's own words name a step of the test file, which is another number
            one.pop("failures", None)
    files = [project_folder(Path.cwd()) / one["picture"] for one in results if one.get("picture")]
    return [json.dumps(done), *(image for file in files[:PICTURES] if file.is_file() and (image := small(file)))]


def small(file: Path) -> Image | None:
    """A picture an agent can take in: a window's own is 5 MB. Without ffmpeg only a small window's fits."""
    if found := shutil.which("ffmpeg"):
        made = subprocess.run([found, "-v", "error", "-i", str(file), "-vf", "scale=-2:'min(1080,ih)'", "-q:v", "3", "-f",
                               "mjpeg", "-"], stdin=subprocess.DEVNULL, capture_output=True,
                              creationflags=subprocess.CREATE_NO_WINDOW if system.WINDOWS else 0)
        if made.returncode == 0 and made.stdout:
            return Image(data=made.stdout, format="jpeg")
    return Image(path=file) if file.stat().st_size < MOST else None


def about() -> str:
    """The introduction. No game is open yet, so it names both ways, and first the one that this project's game used last."""
    folder = project_folder(Path.cwd())
    try:
        says = json.loads((folder / "taketurn.json").read_text(encoding="utf-8-sig")).get("mode")
    except (AttributeError, OSError, ValueError):
        says = None
    live = (says or Shelf(folder).mode()) == "live"
    return ABOUT.format(first=LIVE if live else SCRIPT, second=SCRIPT if live else LIVE)


def connector() -> MCPServer:
    server = MCPServer("taketurn-host", instructions=about(), version=__version__, log_level="WARNING")
    tool = server.tool(structured_output=False)

    @tool
    def open_game(url: str | None = None, sign_in: bool = False, browser: Literal["auto", "webview", "chrome"] | None = None,
                  play_as: Literal["player", "agent"] | None = None, sound: bool = False) -> str:
        """Open the game and connect to it. Without a url: the one in taketurn.json. It answers with the mode, script or live: how this
        game is played. sign_in: only when a site refuses to sign the player in there. It opens a window that nobody can look into. Ask
        the player to sign in by hand and to close it, and then open the game again. browser: leave it out, so that the player's own
        choice counts. chrome helps when a site does not work in TakeTurn's own window. play_as: leave it out, unless the player says who
        should play. player: you play the player's own seat, in the player's account. agent: you are a player of your own beside them,
        in an account of yours, and nobody has to sign in. For that see agent_account. sound: the game
        is muted without it, and the player can change that in TakeTurn's own window. Use it only when the player asks to hear the game."""
        return tell("open", url=url, sign_in=sign_in or None, browser=browser, who=play_as, sound=sound or None)

    @tool
    def agent_account(create: bool = False, name: str | None = None) -> str:
        """The account of your own at this game's site, for open_game with play_as="agent". Without create it only says if you have one.
        create makes a public account, under the terms of that site: ask the player first, and use it only after a yes. name: small
        letters, digits and _. For now this works for games at Spawn."""
        try:
            return json.dumps(cli.agent_account("create" if create else None, name, yes=create), ensure_ascii=False)
        except HostError as error:
            raise ToolError(f"{error.answer['error']}\nTry: {error.answer['try']}") from None

    @tool
    def preflight() -> str:
        """What this game needs on this computer, and what is missing: programs, versions and a sign-in. Do this before you join a lobby.
        It installs nothing and signs in nowhere: tell the player what to do."""
        return tell("preflight")

    @tool
    def check() -> str:
        """Prove the connection works, and name each action that seems to do nothing. It does each action once and resets the game
        before and after. It leaves out what may be final, such as quit."""
        return tell("check")

    @tool
    def describe() -> str:
        """What each value in the state means, each action with its arguments, how this game is played, and what its maker wrote for
        you. Read it once, before you play."""
        return tell("describe")

    @tool
    def get_state(path: str | None = None, attempt: int | None = None, picture: bool = False) -> list:
        """The game's state now, or one part of it, such as player.x, and which attempt it belongs to. attempt: how that attempt
        ended, whole. It needs no game. picture: what the game's window shows now, in place of the state."""
        if picture:
            file = project_folder(Path.cwd()) / answer_of("state", picture=True)["data"]["picture"]
            return [str(file), *([image] if (image := small(file)) else [])]
        answer = answer_of("state", path=path, n=attempt)
        return [json.dumps(answer["data"], ensure_ascii=False), *([cli.standing(one)] if (one := answer.get("attempt")) else []),
                *([json.dumps({"news": news}, ensure_ascii=False)] if (news := answer.get("news")) else [])]

    @tool
    def wait_for_turn(seconds: float | None = None) -> str:
        """For a game that is played live. It answers when there is something to decide, with the turn, the seconds left and the state,
        or when the match is over. Each turn is told once, so call it again as soon as you have acted. seconds: answer after this long
        at the latest, and without it after 100."""
        return tell("wait", seconds=seconds)

    @tool
    def predict(text: str, path: str | None = None, test: Literal["is", "not", "above", "below", "rises", "falls"] | None = None,
                value: str | float | bool | None = None, until: Literal["turn", "end"] | float | None = None, any_time: bool = False) -> str:
        """Say in one line what you think will happen. The window pins it as your call. path, test and value let the host check it in
        the state, such as owns.Fern above 4, or player.health falls. until: the next turn, the end, or a number of seconds. any_time:
        it is right as soon as it was true once. Without a check, say later how it went with resolve_call."""
        return tell("predict", text=text, path=path, test=test, value=value, until=until, any_time=any_time)

    @tool
    def resolve_call(how: str, right: bool | None = None) -> str:
        """Say in one line how a call of yours went that has no check, and if it was right."""
        return tell("resolve", how=how, right=right)

    @tool
    def comment(line: str) -> str:
        """Say one line about the match, for the people who watch. The window shows it. Write it yourself, in the style and the language
        that the player chose: describe and the news name them. What happened, why, and what it means for you."""
        return tell("comment", line=line)

    @tool
    def game_tool(name: Literal["legal_moves", "preview_plan", "explain_result"], args: dict[str, Any] | None = None) -> str:
        """Ask the game's own tool: every legal move, what a plan would do, or why the last turn went as it did. describe says which this
        game has. They are the maker's programs, so the player has to allow them first, and you cannot do that for the player."""
        return tell("tool", name=name, args=args or {})

    @tool
    def act(action: str, args: dict[str, Any] | None = None, state: bool = False) -> str:
        """Do one action in the game. state: answer with the state after it too."""
        if not state:
            return tell("do", action=action, args=args or {})
        answer = answer_of("do", action=action, args=args or {}, state=True)
        return json.dumps({"answer": answer["data"], "state": answer["state"]}, ensure_ascii=False)

    @tool
    def act_many(lines: list[str], state: bool = False) -> str:
        """Do many actions, one after the other: each line as `do` takes it, such as "move x=1 z=0". It goes on after one that the
        game refuses. Answers a line of JSON for each. state: with the state after it."""
        return "\n".join(json.dumps({"line": text, **cli.one_line(text, state)}, ensure_ascii=False) for text in lines)

    @tool
    def matches(match: int | None = None) -> str:
        """The matches that were played live: how each ended, how many calls came true, and the package and the rules it had. match: the
        story of that one, turn by turn. Compare two only when they had the same rules: the answer counts others apart."""
        try:
            return cli.words("matches", {"data": cli.matches_of(match)})
        except HostError as error:
            raise ToolError(f"{error.answer['error']}\nTry: {error.answer['try']}") from None

    @tool
    def history(last: int = 20) -> str:
        """What act, act_many and reset did in this game, and what it answered. It needs no game."""
        return cli.words("history", {"data": cli.history_of(last)})

    @tool
    def write_script(text: str) -> str:
        """Save the whole script. It must load, or nothing is saved. While a run is on, it plays at once."""
        return tell("write", text=text)

    @tool
    def run(times: int = 1, seed: int | None = None, level: int | None = None, hold_seed: bool = False,
            live: bool = False, from_attempt: int | None = None, at: float | None = None,
            limit: float | None = None, stall: float | None = None, scripts: list[str] | None = None, seeds: str | None = None,
            levels: str | None = None, set_values: dict[str, Any] | None = None) -> str:
        """Play the script until the attempt ends. After 100 s it answers "running", and the attempt goes on.
        times: that many attempts in a row, each on the next seed unless hold_seed. live: answer at once.
        from_attempt and at: start from the recording of that attempt, and take over at that second.
        limit: stop an attempt that still plays after that many seconds. stall: stop one where the player stays on one spot
        for that many. seeds "1-5" and levels "1,3": one fight after the other, and a table. scripts: files to compare, each on
        the same seeds. With these, times is how often each. After 100 s it answers with the runs that ended, and the others play on:
        attempts with table shows them later. set_values: other values for numbers at the top of the script, such as {"bank_at": 5}."""
        given = dict(seed=seed, level=level, live=live, at=at, limit=limit, stall=stall, set=set_values, **{"from": from_attempt})
        if seeds or levels or len(scripts or []) > 1:
            try:
                lists = {name: numbers(text) for name, text in (("seeds", seeds), ("levels", levels)) if text}
            except ValueError as error:
                raise ToolError(str(error)) from None
            return cli.words("run", answer_of("run", **given, **lists, scripts=scripts, times=times))
        return tell("run", **given, script=scripts[0] if scripts else None,
                    **({"keep": True, "times": times, "hold_seed": hold_seed} if times > 1 else {}))

    @tool
    def try_script(script: str | None = None, text: str | None = None, attempt: int | None = None, from_second: float | None = None,
                   to_second: float | None = None) -> str:
        """What the rules would do in a saved attempt, from one second to another: which rules act, what they ask for, and each
        mistake. It plays nothing and needs no game. text: a script that is not saved yet. Without an attempt: check the sentences
        and the names."""
        try:
            found = cli.try_rules(script, attempt, text, **{"from": from_second, "to": to_second})
        except HostError as error:
            raise ToolError(f"{error.answer['error']}\nTry: {error.answer['try']}") from None
        return tryout.told(found)

    @tool
    def help_rules() -> str:
        """How rules work: which one wins, how long a variable lasts, and every helper."""
        return helptext.rules()

    @tool
    def soak(seeds: int | None = None, script: str | None = None, sessions: int | None = None, from_seed: int | None = None,
             level: int | None = None, hours: float | None = None, resume: str | None = None) -> str:
        """Play one script on many seeds, in many windows at once (sessions, 8 without it), live. Every fight is saved. It
        answers at once with an id, and plays on: ask soak_report. stop ends it after the fights in play. resume: the id of
        a soak that has seeds left, and then seeds and script are not used."""
        return tell("soak", seeds=seeds, script=script, sessions=sessions, from_seed=from_seed, level=level, hours=hours,
                    resume=resume)

    @tool
    def soak_report(id: str = "last") -> str:
        """How a soak went, or goes: how many fights were won and lost, what ended them, and the spot where most were
        lost."""
        return tell("soak", report=id)

    @tool
    def stop() -> str:
        """Stop the script and let go of all keys. A soak ends after the fights in play."""
        return tell("stop")

    @tool
    def reset(seed: int, level: int | None = None) -> str:
        """Start the game again."""
        return tell("reset", seed=seed, level=level)

    @tool
    def replay(attempt: int, speed: float | None = None) -> str:
        """Play a saved attempt again, step for step. speed: 0.1 to 1."""
        return tell("replay", n=attempt, speed=speed)

    @tool
    def attempts(last: int = 5, attempt: int | None = None, timeline: bool = False, table: bool = False) -> str:
        """The newest attempts: how each ended, what ended it, its time and the last rule that was lit. attempt: only that one.
        timeline: what happened in it, a line for each rule, key and loss with its time. Without attempt: in the last one.
        table: a line for each, and how many each version of the script won."""
        if table:
            return cli.words("attempts", answer_of("attempts", last=last, table=True))
        if not timeline:
            return tell("attempts", last=last, n=attempt)
        return cli.words("attempts", answer_of("attempts", n=attempt, timeline=True))

    @tool
    def record(seconds: float = 30, attempt: int | None = None, shape: Literal["wide", "tall"] | None = None,
               show: Literal["rules", "log", "list", "loss"] | None = None) -> str:
        """Make a video of an attempt, wide and tall. Without a number: the one that plays now, or else the last one."""
        return tell("record", seconds=seconds, n=attempt, shape=shape, show=show)

    @tool
    def export(attempt: int | None = None, beside: int | None = None,
               preset: Literal["x", "github", "social"] | None = None, sign: bool = False, any_seed: bool = False,
               plain: bool = False) -> str:
        """Make one finished clip of a saved attempt, wide and tall, or in the shape of a preset. beside: another attempt
        next to it, in step. sign: end on a card that shows the command that makes this clip.
        plain: the game with nothing over it. It takes about six times as long as the clip."""
        return tell("export", n=attempt, beside=beside, preset=preset, sign=sign, any_seed=any_seed, plain=plain)

    @tool
    def save_test(name: str, attempt: int | None = None) -> str:
        """Keep a good run as a test. Without a number: the last attempt."""
        return tell("test", words=["save", name], attempt=attempt)

    @tool
    def run_tests(name: str | None = None) -> list:
        """Load the newest build and play every saved test now, or one of them. A failed one says the first step that
        differs, the values that differ after it (saved, and now), the last input before it, and shows a picture."""
        return tell_round("round", name=name)

    @tool
    def watch_tests(on: bool = True) -> list | str:
        """Play every saved test again after each change to the game's files. It answers with a first round, before any
        change. Then change the game, and ask test_results."""
        return tell_round("watch", on=True) if on else tell("watch", on=False)

    @tool
    def test_results(after: int | None = None, wait_s: float = 100) -> list:
        """The round that your last save started. It waits until that round is done, wait_s seconds at most (100), and
        answers {"round": null} if it is not. after: the number of the round you have seen, to get only a newer one."""
        return tell_round("results", after=after, wait_s=wait_s)

    return server

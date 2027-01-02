"""The commands a person or an agent types. Each one asks the host, and starts it when it is not running."""

import argparse
import difflib
import getpass
import json
import math
import os
import random
import re
import shlex
import socket
import sys
import textwrap
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from taketurn_host import __version__, agents, system
from taketurn_host.agents import WHO
from taketurn_host.browsers import NAMES
from taketurn_host.project import ENDPOINTS, HostError, add_endpoint, own_host, project_folder
from taketurn_host.helptext import MORE, SEEDS, keys, rules
from taketurn_host.story import changes, ended
from taketurn_host.table import numbers, told as table

# Never through a proxy: the host is on this computer.
WEB = urllib.request.build_opener(urllib.request.ProxyHandler({}))
DEMOS = ("no-game", "permission", "no-script", "no-rules", "running", "new-rule", "writing", "dead", "won", "paused",
         "held", "replay", "recording", "hand-over", "person", "refused", "unplugged", "minimized", "bad-script",
         "crashed", "error-rule", "trying")
# A long run, played once for each shape or slowly. Or every saved test. A host that stops ends the wait at once
LONGER = {"record": 3600, "export": 3600, "replay": 3600, "watch": 600, "round": 600, "test": 600}
# What the host reads from a name in the state, when `check` finds that a game uses it for something else
OURS = {"held": "a world that is stopped", "control": "who plays: script, person or tape", "crash": "an error in the game"}
FAILED, PASSED = "255;122;69", "125;249;163"  # the brand's play and signal
TYPED = {"Call wait_for_turn": "Run taketurn-host wait", "call wait_for_turn": "run taketurn-host wait", "wait_for_turn": "taketurn-host wait",
         "resolve_call": "taketurn-host resolve", "with write_script": "in taketurn/script.py", "help_rules": "taketurn-host help rules"}
CALLED = {"webview": "TakeTurn's own window", "chrome": "Google Chrome"}
# What some people type, and where it is
ELSEWHERE = {"picture": "state --picture", "screenshot": "state --picture", "status": "state", "reload": "open", "restart": "reset",
             "start": "open", "act": "do", "actions": "describe", "press": "do", "play-script": "run", "log": "attempts --timeline",
             "timeline": "attempts --timeline", "quit": "shutdown", "close": "shutdown"}
JSON = ('With --json, each command prints one line: {"ok": true, "data": ...}. When it fails: {"ok": false, "error": what happened, '
        '"try": what to do, "code": the library\'s number for it, or null}, and the exit code is 1.')
STOPS = 60  # seconds. Chrome may take 8 s to write its profile, and a busy PC much longer
LONGEST = 120  # seconds. open waits for a dev server, then for the page


def read_host_json(home: Path) -> dict:
    """The running host's pid, port and token. Empty when there is none."""
    try:
        return json.loads((home / "host.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def place() -> Path:
    """The folder of the host that this project's commands go to: the project's own one while that runs, or else the one for all."""
    home = system.data_folder()
    own = own_host(project_folder(Path.cwd()), home)
    return own if runs(own) else home


def all_places() -> list[tuple[Path, str]]:
    """Each host that runs on this computer: its folder, and the app it was started in, or "" for ours."""
    home, seen, found = system.data_folder(), set(), []
    if home.name == f"port-{system.given_port()}":  # a host on a port of its own has its folder in the one for all
        home = home.parent
    for app, at in [("", home), *system.in_other_apps(home).items()]:
        for file in [at / "host.json", *at.glob("*/host/host.json"), *at.glob("port-*/host.json"), *at.glob("port-*/*/host/host.json")]:
            token = read_host_json(file.parent).get("token")
            if token and token not in seen and runs(file.parent) and ask("version", {}, 5, file.parent):
                seen.add(token)  # an app may see its own copy at two places
                found.append((file.parent, app))
    return found


def runs(home: Path) -> bool:
    """A host wrote its host.json here, and its program is still there."""
    pid = read_host_json(home).get("pid")
    return isinstance(pid, int) and bool(system.program_name(pid))


def ask(command: str, args: dict, timeout: float | None = LONGEST, home: Path | None = None) -> dict | None:
    """One request to the host. None when no host is there."""
    try:
        host = read_host_json(home or place())
        # Windows takes 2 s to say that a local port is closed. An open one answers in under 1 ms.
        socket.create_connection(("127.0.0.1", host["port"]), timeout=1).close()
        body = json.dumps({"project": str(project_folder(Path.cwd())), "args": args}).encode()
        request = urllib.request.Request(
            f"http://127.0.0.1:{host['port']}/api/{command}", body,
            {"Content-Type": "application/json", "Authorization": f"Bearer {host['token']}"})
        with WEB.open(request, timeout=timeout) as answer:
            return json.load(answer)
    except urllib.error.HTTPError:  # another program has the port now
        return None
    except (OSError, ValueError, KeyError):
        return None


def send(command: str, args: dict, timeout: float | None = LONGEST) -> dict | None:
    """ask, and when another project's game is open, open starts a host for this project alone. Its other commands then find that one."""
    answer = ask(command, args, timeout)
    if command == "open" and answer and (other := answer.get("beside")):
        try:
            start_host(own=True)
        except HostError as error:
            return error.answer
        if (answer := ask(command, args, timeout)) and answer["ok"]:
            answer["data"]["beside"] = other
    return answer


def typed(answer, key: str = ""):
    """The host names the connector's tools in what it tells an agent. At a terminal each one has another name."""
    if isinstance(answer, dict):
        return {name: one if name == "state" else typed(one, name) for name, one in answer.items()}
    if isinstance(answer, str) and key in ("next", "question", "checked", "play", "try"):
        for tool, word in TYPED.items():
            answer = answer.replace(tool, word)
    return answer


def older(one: str, other: str) -> bool:
    """1.0.0 is older than 1.0.1. A version that is no three numbers is not compared."""
    try:
        return tuple(map(int, one.split("."))) < tuple(map(int, other.split(".")))
    except ValueError:
        return False


def start_host(own: bool = False) -> None:
    """Start the host unless it runs. own: one for this project alone, beside the others."""
    folder, home = project_folder(Path.cwd()), place()
    if own:
        home = own_host(folder, system.data_folder())
    if there := ask("version", {}, 5, home):
        if older(there["data"], __version__):  # an update leaves the program that runs as it was
            raise HostError(f"The host that runs is still version {there['data']}, and this is {__version__}.",
                            "taketurn-host shutdown, then the same command. It closes the game that is open")
        return
    home.mkdir(parents=True, exist_ok=True)
    old = read_host_json(home)  # left by a host that did not stop well. Asking it again would only take time.
    log = home / "host.log"
    host = system.start([sys.executable, "-m", "taketurn_host", "serve", *(["--own", str(folder)] if home != system.data_folder() else [])], log,
                        leave=True)
    until = time.monotonic() + 30
    while read_host_json(home) == old or not ask("version", {}, 5, home):
        if host.poll() is not None:
            last = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-1:]
            try:
                why = json.loads(last[0])
            except (IndexError, ValueError):
                why = {"error": "The host could not start.", "try": f"look at the end of {log}"}
            raise HostError(why["error"], why["try"])
        if time.monotonic() > until:
            raise HostError("The host did not start in 30 seconds.", f"look at the end of {log}")
        time.sleep(0.05)


def value(text: str):
    """The value in k=v: JSON when it is JSON, else the text itself."""
    try:
        return json.loads(text)
    except ValueError:
        return text


def seed(text: str) -> int:
    """A number, or `random` for one that nobody chose. The attempt says which it was."""
    return random.randint(1, 999_999) if text == "random" else int(text)


def several(text: str) -> list[int]:
    """1-5 or 1,3."""
    try:
        return numbers(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from None


def seeds(text: str) -> list[int]:
    """The same. One number alone could mean how many, as in soak, so ask."""
    if text.isdecimal():
        raise argparse.ArgumentTypeError(f"is that one seed, or how many? For one: --seed {text}. For more: --seeds 1-{max(int(text), 2)}")
    return several(text)


def pair(text: str) -> tuple:
    key, equals, given = text.partition("=")
    if not key or not equals:
        raise argparse.ArgumentTypeError(f"{text} is not name=value")
    return key, value(given)


def words(command: str, answer: dict) -> str:
    """What a person reads when it worked."""
    data = answer["data"]
    second = f"Connected on try {tries} of 3.\n" if (tries := answer.get("connectTries", 1)) > 1 else ""
    if command == "browser":
        lines = [f"Web games open in {CALLED[data['opens']]}" + (", because auto picks that here." if data["chosen"] == "auto" else ".")]
        lines += [f"{CALLED[name]}: {'ready' if one['ready'] else one['error'] + ' To get it: ' + one['try']}" for name, one in data["browsers"].items()]
        if "open" in data:
            lines.append(f"The game that is open now is in {CALLED[data['open']]}{' ' + data['version'] if data['version'] else ''}.")
        return "\n".join(lines)
    if command == "agent":
        if "forgot" in data:
            return (f"{data['forgot']} and its key are gone from this computer. The account itself is still at {data['site']}.")
        if not data["account"]:
            return f"Your agent has no account at {data['site']} here. To make one: taketurn-host agent create"
        return f"Your agent is {data['account']} at {data['site']}: {data['page']}\nTo play with it: taketurn-host open --as agent"
    if command == "open" and "signIn" in data:
        return (f"A normal window for {data['signIn']} is open. Sign in there yourself: I cannot see into it.\n"
                "Then close that window, and: taketurn-host open")
    if command == "open":
        if "beside" in data:
            second = f"The game of {data['beside']} is open too, so this one has a host of its own.\n{second}"
        if data["switchedFrom"]:
            second = f"Switched from {data['switchedFrom']}.\n{second}"
        its = data.get("package") or {}
        brought = f"\nIt brings a package for me: {its['name']} {its['version']}." if "sha256" in its else \
            f"\n{packaged(its)}" if its.get("status") == "failed" else ""
        brought += "\nIt is played live: decide each turn yourself. Read describe, then: taketurn-host wait\nA clock may be running, so answer a turn in one step: taketurn-host do ... ; taketurn-host comment ... ; taketurn-host wait" * (data.get("mode") == "live")
        brought += "".join(f"\nMissing: {one}." for one in data.get("missing", []))
        if data.get("sound") is False:
            brought += "\nIt is muted. To hear it: " + ("Unmute, under the game" if data["browser"]["name"] == "webview" else
                                                      f"taketurn-host open {'--as agent ' * ('account' in data)}--sound")
        if "account" in data:
            second += f"Playing as {data['account']}, the agent's own account.\n"
        return f"{second}Connected to {data['name']}. I can see: {', '.join(data['sees']) or 'nothing yet, as the game shares no values before it starts'}.{brought}"\
            f"{chr(10) + 'Click the game before you play with real keys: another window is in front.' if data.get('behind') else ''}"
    if command == "check":
        was, now = (f"{one:.2f}" if type(one) in (int, float) else json.dumps(one, ensure_ascii=False) for one in (data["from"], data["to"]))
        if was == now:  # too small a step for two decimals
            was, now = data["from"], data["to"]
        ours = "".join(f'\nYour state has "{name}". TakeTurn uses that name for {OURS[name]}. Give yours another name.'
                       for name in data["clashes"])
        return "\n".join([f"{second}{data['changed']} went from {was} to {now}. It works.{ours}", *checked(data)])
    if command == "do":  # a game may answer an action, such as with what somebody said
        return "ok" if data in (None, True, {}, {"ok": True}) else data if isinstance(data, str) else json.dumps(data, indent=2, ensure_ascii=False)
    if command == "help":
        return data
    if command == "history":
        return did(data)
    if command == "matches":
        from taketurn_host.matches import told as retold

        return retold(data)
    if command == "try":
        from taketurn_host.tryout import told as tried

        return tried(data)
    if command == "attempts" and "scripts" in data:
        return table(data)
    if command == "attempts" and "timeline" in data:
        from taketurn_host.timeline import told

        return f"{line(data['attempt'])}\n{told(data['timeline'])}"
    if command == "attempts" and len(data) > 1:  # one alone is shown whole, as run shows it
        return "\n".join("\n  ".join([f"{line(one)} Last rule: {one['lastRule']}." if one.get("lastRule") else line(one),
                                      *one.get("notes", [])]) for one in data) + recorded(data)
    if command == "package":
        return data["said"] if "said" in data else previewed(data) if "picture" in data else made(data) if "made" in data else packaged(data)
    if command == "preflight":
        if not data["checked"]:
            return "This game asks for nothing more."
        lines = [f"{'ok     ' if one['ok'] else 'missing'}  {one['what']}{f' {one['found']}' if one['found'] else ''}{f', needs {one['needs']}' if one.get('needs') else ''}"
                 + (f". To fix it: {one['do']}" if "do" in one else "") for one in data["checked"]]
        return "\n".join([*lines, "Ready to play." if data["ready"] else "Not ready yet."])
    if command in ("predict", "resolve"):
        how = f" {data['how']}." if data.get("how") else ""
        said = {"open": f"Pinned. It is checked {data.get('checked')}.", "right": "It came true.", "wrong": "It did not come true.", "told": "Noted."}
        return said[data["state"]] + how
    if command == "comment":
        return "The window shows it."
    if command == "commentary":
        return f"{data['style'].capitalize()}, in {data['language']}. An agent hears of it at its next look."
    if command == "shutdown":
        return "\n".join([stopped(data), *(line for one in data.get("each", [data]) for line in still_there(one))])
    if command == "run" and data.get("live"):
        where = ", ".join([f"attempt {data['n']}", *places(data, data["level"] not in (None, 1))])
        return f"Playing {where}. Save the script and it changes at once.{no_key(data)}"
    if command == "run" and "scripts" in data:
        return listed(data)
    if command == "run" and "versions" in data:
        return one_run(data)
    if command == "run" and "attempts" in data:
        return "\n".join([*("\n  ".join([line(one), *one.get("notes", [])]) for one in data["attempts"]), *["Still playing."] * (data["result"] == "running"),
                          *([f"It stopped there. {data['why']}"] if "why" in data else [])])
    if command == "reset":
        return f"Ready. {', '.join(places(data, data['level'] is not None)).capitalize()}.".replace(" .", "")
    if command == "hold":
        return "World stopped." if data["on"] else "Playing."
    if command in ("pause", "resume"):
        return "Paused." if data["on"] else "Playing."
    if command == "demo":
        return f"Showing {data['title']}."
    if command == "acts":
        return f"Using {data['acts']}.{no_key(data)}"
    if command == "measure":
        ms = data["readMs"]
        return (f"{ms['count']} reads. Middle {ms['middle']} ms. 95%: {ms['p95']}. 99%: {ms['p99']}. "
                f"Slowest {ms['worst']}. Late: {ms['late']}.")
    if command == "replay":
        return replayed(data)
    if command == "bundle":
        crash, how = data["crash"], {"died": "was lost", "won": "was won"}.get(data["result"], "was stopped")
        how = f"crashed at step {crash['step']}" if crash and crash.get("step") else f"{how} at step {data['steps']}"
        return (f"Packed {data['name']}, {data['bytes'] / 1e6:.1f} MB. It {how}.\n"
                f"Play it anywhere with: taketurn-host play {data['name']}")
    if command == "play":
        if data["same"]:
            crash = data["crash"]
            said = f"Same crash, step {crash.get('step')}: {crash['message']}. " if data["wasCrash"] else ""
            return f"{said}Same ending: {data['hash']}."
        if not data["was"]:
            return f"It ended at {data['hash']}. The file has no ending to compare."
        return f"A different ending: {data['hash']}, not {data['was']}."
    if command == "record":
        lines = ["Saved:", *(f"  {file}" for file in data["files"])]
        if data["sameEnding"] is False:
            lines.append("The game changed since that attempt, so it did not end as it did then.")
        if data.get("cut"):
            lines.append(f"The video stops at {data['cut']} s, and the run goes on after that: a video is never longer.")
        return "\n".join(lines)
    if command == "export":
        return "\n".join(["Saved:", *(f"  {file}" for file in data["files"])])
    if command == "test":
        return tested(data)
    if command in ("round", "watch", "results"):
        return tested({"tests": data["results"]})
    if command == "add-endpoint":
        how = "" if data["for"] == "web" else " The first lines say how to use it."
        return f"Added {' and '.join(data['added'])}.{how}"
    if command == "stop" and "soak" in data:
        many = data["playing"]
        return (f"The soak ends after the {f'{many} fights' if many != 1 else 'fight'} in play. "
                f"Go on later with: taketurn-host soak --resume {data['soak']}")
    if command == "soak":
        from taketurn_host.soak import words as reported

        return reported(data)
    if command in ("stop", "allow"):
        return {"stop": "Stopped.", "allow": "Added."}[command]
    return json.dumps(data, indent=2, ensure_ascii=False)


def recorded(attempts: list[dict]) -> str:
    """Which ones can be played again."""
    names = [str(one["n"]) for one in attempts if one.get("tape")]
    return f"\nWith a recording, for replay and test save: {', '.join(names)}." if names else ""


def stopped(data: dict) -> str:
    """What shutdown did. It must not say that it stopped a host when it reached none."""
    if "elsewhere" not in data:
        return f"Unplugged {len(data['each'])} hosts." if "each" in data else "Unplugged."
    if not (others := data["elsewhere"]):
        return "No host is running."
    apps = sorted({one["app"] for one in others if one["app"]})
    where = f", started in {' and '.join(apps)}" if apps else ""
    return (f"No host runs for this project, so I stopped nothing. {'One host runs' if len(others) == 1 else f'{len(others)} hosts run'} elsewhere{where}.\n"
            "To stop every host on this computer, and the games in them: taketurn-host shutdown --all")


def still_there(found: dict) -> list[str]:
    """What shutdown leaves open, and why."""
    lines = []
    if name := found.get("game"):
        lines.append(f"{name} is closed too." if found["closed"] else
                     f"{name} did not close. It may ask you something in its window." if found["asked"] else
                     f"{name} still runs: I did not start it. Close its window, or next time: taketurn-host shutdown --game")
    if url := found.get("server"):
        lines.append(f"{url} still answers. Your start command left something behind, such as a container. Stop it the way you do by hand.")
    return lines


def did(data: dict) -> str:
    """Each `do` and reset, a line each."""
    lines = []
    for one in data["did"]:
        args = " ".join(f"{key}={given if isinstance(given, str) else json.dumps(given)}" for key, given in one["args"].items())
        said = one.get("error") or "" if "error" in one or one["action"] == "reset" else words("do", {"data": one["answer"]})
        lines.append(f"{one['n']:>4}  {time.strftime('%H:%M:%S', time.localtime(one['at']))}  "
                     + " ".join(filter(None, [one["action"], args])) + (f": {textwrap.shorten(said, 200, placeholder='...')}" if said else ""))
    if not lines:
        return ("Nobody did an action by hand yet. To do one: taketurn-host do <action>\n"
                "What a script did: taketurn-host attempts 1 --timeline, with the attempt's number")
    if len(lines) < data["of"]:
        lines.append(f"The last {len(lines)} of {data['of']}. More: taketurn-host history --last {data['of']}")
    return "\n".join(lines)


def checked(data: dict) -> list[str]:
    """What check saw of each action. One that seems to do nothing may only be not possible yet, so nothing here says broken."""
    each, lines = {}, []
    for one in data.get("tried", []):
        each.setdefault(one["action"], []).append(one)
    if works := [name for name, all_ in each.items() if name != data["action"] and any(one["saw"] for one in all_)
                 and not any("ended" in one for one in all_)]:
        lines.append(f"The state changed after {', '.join(works)} too.")
    quiet = []
    for name, all_ in each.items():
        lines += [one["ended"]["words"] for one in all_ if "ended" in one]
        no = [one for one in all_ if not one["saw"] and "ended" not in one]
        if refused := next((one["refused"] for one in no if one.get("refused")), None):
            lines.append(f"{name} did not run. The game said: {refused}")
        elif len(all_) > 1 and no:
            ways = ", ".join(" ".join(f"{key}={given}" for key, given in one["args"].items()) for one in no)
            lines.append(f"{name}: I tried {len(all_)} ways, and saw nothing change for {ways}. "
                         "Something may have been in the way there.")
        elif no:
            quiet.append(name)
    if quiet:
        lines.append(f"I saw nothing change after {', '.join(quiet)}. Some actions work only at the right moment.")
    left = {}
    for one in data.get("left", []):
        left.setdefault(one["why"], []).append(one["action"])
    lines += [f"I left out {', '.join(names)}: {why}." for why, names in left.items()]
    if len(data.get("tried", [])) > 1 and not data.get("closed"):
        lines.append(f"That took {data['seconds']} s, and the game starts again now.")
    return lines


def listed(data: dict) -> str:
    """The table of a list of runs, and how far the list is."""
    done, of = len(data["attempts"]), data["of"]
    lines = [table(data)] if done else []
    if data["result"] == "running":
        lines.append(f"{done} of {of} runs are done, and the others play on. All of them, later: taketurn-host attempts --table --last {of}")
    elif done < of:
        why = data.get("why") or (" ".join(data["attempts"][-1].get("notes") or []) if done else "")
        lines.append(f"The list stopped after {done} of {of} runs. {why}".rstrip())
    return "\n".join(lines)


def places(data: dict, level: bool) -> list[str]:
    """The level and the seed of a game that starts, and which of them are the ones of the last attempt."""
    last = [data.get("asLast"), data.get("seedAsLast")]
    if level and all(last):
        return [f"level {data['level']} and seed {data['seed']}, as last time"]
    names = [f"level {data['level']}"] * level, [f"seed {data['seed']}"] * (data["seed"] is not None)
    return [name + ", as last time" * bool(same) for one, same in zip(names, last, strict=True) for name in one]


def line(attempt: dict) -> str:
    """One attempt, for a person."""
    by = f", by {textwrap.shorten(str(attempt['killedBy']), 60, placeholder='...')}" if attempt["killedBy"] else ""
    level, seed = attempt.get("level"), attempt["seed"]
    where = f", level {level}" * (level not in (None, 1)) + f", seed {seed}" * (seed is not None) + " as last time" * attempt.get("seedAsLast", False)
    said = f"Attempt {attempt['n']}{where}: {ended(attempt['result'])} at {attempt['seconds']} s{by}."
    low = "".join(f" Lowest {path}: {one['lowest']:g}." for path, one in (attempt.get("ranges") or {}).items() if one.get("watch"))
    low += "".join(f" Highest {path}: {one['highest']:g}." for path, one in list((attempt.get("ranges") or {}).items())[:3] if not one.get("watch"))
    return f"{said}{low} {changes(attempt.get('changed') or {})}".rstrip()


def one_run(attempt: dict) -> str:
    """The run that has just ended, in a few lines. What it took and read is in `attempts --last 1`."""
    crash, wrong = attempt.get("crash") or {}, [one["rule"] for one in attempt.get("marks", []) if one["off"] or one["errors"]]
    where = f", {crash['where']}" if crash.get("where") else ""
    return "\n".join([
        line(attempt), *[f"The game crashed: {crash.get('message')}{where}"] * bool(crash),
        *[f"Rules that acted: {'; '.join(attempt.get('acted', ()))}."] * bool(attempt.get("acted")),
        *[f"Rules that failed: {'; '.join(wrong)}."] * bool(wrong), *attempt.get("notes", []),
        f"What led to it: taketurn-host attempts {attempt['n']} --timeline. " * (attempt["result"] == "died") + "All of it: taketurn-host attempts --last 1"])


def standing(one: dict) -> str:
    if one.get("replay"):
        return f"This is a replay of attempt {one['n']}."
    return f"Attempt {one['n']} is playing." if one["playing"] else f"Attempt {one['n']} is over: {ended(one['result'])} at {one['seconds']} s."


def next_step(attempt: dict, script: str | None) -> str:
    """One fight says little. What to type for more, with the script that was typed."""
    more = "--seeds 1-5" if attempt["seed"] is not None else "--keep-trying --times 5"
    level = f"--level {attempt['level']} " if attempt.get("level") not in (None, 1) else ""
    return f"One fight can be luck. Play five and count: taketurn-host run {f'{script} ' if script else ''}{level}{more}"


def no_key(data: dict) -> str:
    """The actions with no real key, said before a rule needs one."""
    names = data.get("noKey")
    return f"\ntaketurn.json has no key for: {', '.join(names)}. With real keys, a rule cannot do that." if names else ""


def replayed(data: dict) -> str:
    said = f"Replayed attempt {data['n']}. "
    if not data["was"]:  # it was stopped before its end, so the game gave no hash then
        said += f"It ended at {data['hash']}. The attempt itself has no ending to compare."
    elif data["was"] == data["hash"]:
        said += f"Same ending: {data['hash']}."
    else:
        said += f"NOT the same ending: {data['hash']}, and it was {data['was']}."
    if data["build"] != data["wasBuild"]:
        said += f"\nThe game changed since: it is build {data['build']}, and it was {data['wasBuild']}."
    if "wasRules" in data:
        said += f"\nIts rules changed since: they are {data['rules'] or 'not named'}, and they were {data['wasRules'] or 'not named'}."
    return said


def tested(data: dict) -> str:
    """What a person reads."""
    if "saved" in data:
        how = {"died": "a loss", "won": "a win"}.get(data["result"], f'"{data["result"]}"')
        warning = f"Attempt {data['attempt']} ended in {how}. A test should record a good run. Saved anyway.\n"
        return f"{warning * (data['result'] != 'won')}Saved attempt {data['attempt']} as {data['file']}. It ends at {data['hash']}."
    lines = []
    for one in data["tests"]:
        changed = one.get("changed") or []
        if one.get("loaded") is False:
            after = changed[0] + f" and {len(changed) - 1} more" * (len(changed) > 1) if changed else ""
            lines += [f"FAILED to load, after {after} changed" if after else "FAILED to load",
                      *(f"  {why}" for why in one["failures"])]
            continue
        if one["result"] == "passed":
            lines.append(f"PASSED test_{one['name']}, {one['hash']['now']}")
        elif "step" not in one:
            lines += [f"FAILED test_{one['name']}", *(f"  {why}" for why in one["failures"])]
        else:
            lines += [f"FAILED test_{one['name']}, step {one['step']}",
                      f"  {one['t']} s in. Saved ending {one['hash']['saved']}. This run {one['hash']['now']}."]
            if crash := one.get("crash"):
                where = f", {crash['where']}" if crash.get("where") else ""
                lines.append(f"  The game crashed: {crash['message']}{where}")
            if differs := one["state"]["differs"]:
                lines.append("  " + "   ".join(
                    f"{is_['path']}: saved {json.dumps(is_['saved'])}, now {json.dumps(is_['now'])}." for is_ in differs))
            if one["lastInput"]:
                step, action, args = [*one["lastInput"], []][:3]
                key = "".join(f" {arg}" for arg in args if isinstance(arg, str) and len(arg) <= 20)  # keyDown Space
                lines.append(f"  Last input before it: step {step}, {action}{key}.")
            if one.get("picture"):
                lines.append(f"  Picture: {one['picture']}")
        if one["result"] == "failed" and changed:
            lines.append(f"  Changed since the last green round: {', '.join(changed)}")
        if (build := one.get("build")) and build["saved"] != build["now"]:
            lines.append(f"  The game changed since: it is build {one['build']['now']}, and it was {one['build']['saved']}.")
    return "\n".join(lines)


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="taketurn-host", description="Runs an agent's rules against a running game.", epilog=JSON)
    top.add_argument("--version", action="version", version=f"taketurn-host {__version__}")
    commands = top.add_subparsers(dest="command", required=True, metavar="command")

    def add(name: str, about: str, after: str = "") -> argparse.ArgumentParser:
        one = commands.add_parser(name, help=about, description=about, epilog=after)
        one.add_argument("--json", action="store_true", help='print the whole answer as JSON: {"ok": true, "data": ...}, '
                         'or {"ok": false, "error", "try", "code"}')
        return one

    open_ = add("open", "Open the game and connect to it")
    open_.add_argument("url", nargs="?", help="the game's address, or its own program, such as build/Game.exe. Without it: url in taketurn.json")
    open_.add_argument("--sign-in", dest="sign_in", action="store_true", help="first a window where you sign in yourself. Close it, and "
                       "open the game. The sign-in is kept for that site. In Chrome: only for a game with \"link\": \"field\"")
    open_.add_argument("--as", dest="who", choices=WHO, help="player: in the player's own account, which is how it is without this. "
                       "agent: beside the player, in an account of the agent's own: taketurn-host agent. With --sign-in it signs in anew")
    open_.add_argument("--browser", choices=NAMES, help="which one shows a web game, this time. Without it: what taketurn-host browser says")
    open_.add_argument("--sound", action="store_true", help="start a web game with its sound on. Without it, it is muted")
    open_.add_argument("--film", metavar="VIEWS", help="open these views for a recording: side,values,strip,keys,input")
    open_.add_argument("--input-display", dest="input", choices=["on", "off"], help="with --film. On without it")
    browser = add("browser", "Say which browser shows web games, or choose one for every open after this",
                  "webview: a window of TakeTurn's own, which looks the same for every game and keeps your sign-ins for itself. "
                  "chrome: Google Chrome, with a profile for TakeTurn. auto: the one that is proven on this system. "
                  "Each keeps its own sign-ins, so you may have to sign in once more after a change")
    browser.add_argument("name", nargs="?", choices=NAMES)
    browser.add_argument("--file", help="with webview, on Linux and macOS: the window's own file, when you got it another way than by this command")
    agent = add("agent", "Say which account your agent has at this game's site, or make it one",
                "Without a word it only says. create: a new public account. use: one that your agent has already, and it asks for the key. "
                "forget: take the key and the sign-in away from this computer. The account stays at its site, and without its key nobody "
                "gets in again. For now this works for games at Spawn")
    agent.add_argument("what", nargs="?", choices=["create", "use", "forget"])
    agent.add_argument("name", nargs="?", help="with create: the account's name, of small letters, digits and _")
    agent.add_argument("--yes", action="store_true", help="the player said yes already")
    add("demo", "Show one state of the window, with sample data").add_argument("state", choices=DEMOS)
    add("check", "Prove the connection works, and name each action that seems to do nothing",
        "It starts the game again before and after, and does each action once, a direction eight ways. That takes up to half a second "
        "for each. It leaves out an action whose name or note says that it may be final, such as quit or delete a save")
    state = add("state", "Print the game's state, and say which game is open and which attempt it belongs to")
    state.add_argument("path", nargs="?", help="one part of it, such as player.x")
    state.add_argument("--attempt", dest="n", type=int, metavar="N", help="how attempt N ended. It needs no game")
    state.add_argument("--picture", action="store_true", help="a picture of the game's window now, as a file")
    add("describe", "Print what each value and action means")
    add("preflight", "Say what the open game needs on this computer, and what is missing. It installs nothing")
    package = add("package", "Say what the open game brought for the host, or make such a package", "Make one: "
                  "https://taketurn.favur.dev/docs/packages")
    package.add_argument("what", nargs="?", choices=["build", "check", "preview", "trust", "distrust"], help="build: pack a folder into one file that your game hands over. "
                         "check: read a folder or a file as the host does, and name each mistake. preview: a picture of TakeTurn's window as the package dresses it, "
                         "with the state of the open game. trust: allow the tools of the open game's package to run. distrust: take that back. "
                         "Without it: the open game's package")
    package.add_argument("folder", nargs="?", help="the package's folder. Without it: taketurn/package")
    package.add_argument("--out", metavar="FILE", help="with build and preview. Without it: taketurn-package.zip, and .taketurn/preview.png")
    package.add_argument("--state", metavar="FILE", help="with preview, when no game is open: a state as JSON, such as: taketurn-host state > state.json")
    package.add_argument("--story", action="store_true", help="with preview: a call, a quote and news in the picture too. They take room from the panel")
    do = add("do", "Do one action in the game, or many")
    do.add_argument("action", help="its name, or - to read many: one action a line, as you would type it here")
    do.add_argument("args", nargs="*", type=pair, metavar="name=value")
    do.add_argument("--state", action="store_true", help="print the state after it too")
    wait = add("wait", "Wait for the next turn of a game that you play live, and print what there is to decide")
    wait.add_argument("--seconds", type=float, metavar="S", help="answer after this long at the latest. Without it: 100")
    predict = add("predict", "Say what will happen, and pin it in the window until it is settled",
                  "Such as: taketurn-host predict \"Fern takes the corner\" --check owns.Fern above 4")
    predict.add_argument("text", help="one line")
    predict.add_argument("--check", nargs="+", metavar="WORD", help="a value of the state, a test and what for: is, not, above, below, rises or "
                         "falls. The host then says if it came true. Without it, say so yourself with resolve")
    predict.add_argument("--until", help="turn, end, or a number of seconds. Without it: the next turn")
    predict.add_argument("--any-time", action="store_true", help="it is right as soon as it was true once. Without it, it must be true at the end")
    resolve = add("resolve", "Say how a prediction went that has no check")
    resolve.add_argument("how", help="what happened, in one line")
    verdict = resolve.add_mutually_exclusive_group()
    verdict.add_argument("--right", action="store_const", const=True, help="it came true")
    verdict.add_argument("--wrong", dest="right", action="store_const", const=False, help="it did not")
    add("comment", "Say one line about the match. The window shows it").add_argument("line")
    commentary = add("commentary", "How you want a match told: the style, and the language of the agent's lines")
    commentary.add_argument("style", nargs="?", choices=["quiet", "coach", "streamer"])
    commentary.add_argument("--language", metavar="NAME", help="such as Spanish")
    history = add("history", "List what `do` did in this game, and what the game answered. It needs no game")
    history.add_argument("--last", type=int, default=20, metavar="N", help="only the last N. Without it: 20")
    run = add("run", "Play a script until the attempt ends, or several scripts on a list of seeds", f"{SEEDS} {MORE}. "
              "To play hundreds of fights in many windows: taketurn-host soak")
    run.add_argument("scripts", nargs="*", metavar="script", help="without it: taketurn/script.py. Two or more play in turns, "
                     "each on the same seeds")
    run.add_argument("--seeds", type=seeds, metavar="LIST", help="1-5 or 1,3: one fight after the other, and then a table")
    run.add_argument("--levels", type=several, metavar="LIST", help="1-5 or 1,3: every seed on each level")
    run.add_argument("--set", type=pair, action="append", metavar="name=value", help="another value for a number at the top of the "
                     "script, for this run")
    run.add_argument("--seed", type=seed, metavar="N", help="which fight, or random. Without it: the same as last time")
    run.add_argument("--level", type=int, help="without it: the same as last time")
    run.add_argument("--acts", choices=["driver", "keys", "both"], help="how actions reach the game")
    run.add_argument("--live", action="store_true", help="answer at once, and change the script while it plays")
    run.add_argument("--keep-trying", dest="keep", action="store_true", help="attempts in a row, until a win. With --times N: all N")
    run.add_argument("--times", type=int, help="with --keep-trying: play this many, won or lost. With --seeds: how often each")
    run.add_argument("--wait", action="store_true", help="answer when the last attempt has ended, however long it takes")
    run.add_argument("--limit", type=float, metavar="S", help="stop an attempt that still plays after S seconds of the game's own time. "
                     "While that stands still, or when the state has no time, the PC's seconds count")
    run.add_argument("--stall", type=float, metavar="S", help="stop an attempt where the player stays on one spot for S seconds")
    run.add_argument("--hold-seed", action="store_true", help="with --keep-trying: the same seed each time")
    run.add_argument("--from", type=int, metavar="N", help="start from the recording of attempt N")
    run.add_argument("--at", type=float, metavar="S", help="with --from: the script takes over at S seconds")
    run.add_argument("--fast", action="store_true", help="with --from: skip there")
    try_ = add("try", "Check a script without a game, or see what it would do in a saved attempt",
               f"It ends with an error when it finds a mistake. {MORE}")
    try_.add_argument("script", nargs="?", help="without it: taketurn/script.py")
    try_.add_argument("--attempt", type=int, metavar="N", help="give the rules the states of attempt N")
    try_.add_argument("--from", type=float, metavar="S", help="from this second on")
    try_.add_argument("--to", type=float, metavar="S", help="until this one")
    add("help", "How rules and keys work, offline: help rules, help keys").add_argument("topic", nargs="?", choices=["rules", "keys"])
    soak = add("soak", "Play one script on many seeds, in many windows at once, and count where it loses")
    soak.add_argument("script", nargs="?", help="without it: taketurn/script.py")
    soak.add_argument("--seeds", type=int, metavar="N", help="how many")
    soak.add_argument("--from-seed", type=int, metavar="N", help="the first one. Without it: 1")
    soak.add_argument("--sessions", type=int, metavar="N", help="how many windows at once. Without it: 8")
    soak.add_argument("--level", type=int)
    soak.add_argument("--hours", type=float, metavar="H", help="start no new fight after this long")
    soak.add_argument("--report", metavar="ID", help="say how a soak went. The newest one: last")
    soak.add_argument("--resume", metavar="ID", help="play the seeds that are left")
    add("stop", "Stop the script and let go of all keys. A soak ends after the fights in play")
    reset = add("reset", "Start the game again")
    reset.add_argument("--seed", type=seed, metavar="N", help="a number, or random")
    reset.add_argument("--level", type=int)
    add("acts", "Change how actions are sent").add_argument("acts", choices=["driver", "keys", "both"])
    add("hold", "Stop the world, or let it go on").add_argument("on", choices=["on", "off"])
    add("pause", "Freeze the game and the script")
    add("resume", "Go on after a pause")
    past = add("matches", "List the matches that an agent played live, or tell the story of one. It needs no game")
    past.add_argument("n", type=int, nargs="?", metavar="match", help="tell this one turn by turn: what the agent called, did and said")
    attempts = add("attempts", "List the attempts, or show one")
    which = attempts.add_mutually_exclusive_group()  # both ways to name it: with nothing there, the plain one must not undo the other
    which.add_argument("n", type=int, nargs="?", default=argparse.SUPPRESS, metavar="attempt", help="show this one whole")
    which.add_argument("--attempt", dest="n", type=int, metavar="N", help="the same")
    attempts.add_argument("--last", type=int, metavar="N", help="only the last N")
    attempts.add_argument("--timeline", action="store_true", help="what happened in it, a line for each rule, key and loss. "
                          "Without a number: the last one")
    attempts.add_argument("--table", action="store_true", help="a line for each attempt, and how many each version of the script won")
    replay = add("replay", "Play an attempt again, step for step")
    replay.add_argument("n", type=int, nargs="?", help="without it: the last one")
    replay.add_argument("--speed", type=float, help="0.1 to 1. 0.25 is four times slower")
    replay.add_argument("--fast", action="store_true", help="with no picture")
    record = add("record", "Make a video of an attempt, wide and tall")
    record.add_argument("seconds", type=float, nargs="?", help="how long, up to 600. Without it: all of the attempt, or its first 600 seconds")
    record.add_argument("--attempt", dest="n", type=int, metavar="N",
                        help="a saved one. Without it: the one that plays now, or else the last one")
    record.add_argument("--shape", choices=["wide", "tall"], help="only this one")
    record.add_argument("--show", choices=["rules", "log", "list", "loss"], help="beside the game: the rules, each key "
                        "with its rule, the list of attempts, or why this one ended")
    record.add_argument("--input-display", dest="input", choices=["on", "off"], help="the keys. On without it")
    record.add_argument("--input-at", dest="at", choices=["left", "right"], help="which corner")
    export = add("export", "Make one finished clip of an attempt, or of two side by side")
    export.add_argument("n", type=int, nargs="?", metavar="attempt", help="without it: the last one")
    export.add_argument("--beside", type=int, metavar="M", help="put attempt M next to it, in step")
    export.add_argument("--preset", choices=["x", "github", "social"], help="the shape and size that place takes. "
                        "Without it: wide and tall")
    export.add_argument("--plain", action="store_true", help="the game and nothing over it: no name, rule or keys")
    export.add_argument("--sign", action="store_true", help="end on a card that shows this command")
    export.add_argument("--any-seed", action="store_true", help="with --beside: two different fights, both seeds named")
    bundle = add("bundle", "Pack one attempt into one file that plays anywhere")
    bundle.add_argument("n", type=int, nargs="?", metavar="attempt",
                        help="without it: the last one that crashed, or else the last one")
    bundle.add_argument("--out", metavar="FILE", help="without it: <game>-<attempt>.ttrun")
    play = add("play", "Play a packed attempt, on this computer or any other")
    play.add_argument("file")
    play.add_argument("--speed", type=float, help="0.1 to 1. 0.25 is four times slower")
    test = add("test", "Play every saved test again, or save a good run as one: test save <name>")
    test.add_argument("words", nargs="*", metavar="name", help="one test. Or: save <name>. Or: watch, to play them all "
                      "after every change to the game")
    test.add_argument("--attempt", type=int, metavar="N", help="with save: without it, the last one")
    test.add_argument("--once", action="store_true", help="with watch: one round on the newest build, then stop")
    test.add_argument("--name", metavar="TEST", help="with watch: only this one")
    measure = add("measure", "Time the reads of the attempt that plays")
    measure.add_argument("what", choices=["reads"])
    measure.add_argument("--count", type=int, default=10_000)
    add("allow", "Let a public address connect").add_argument("origin")
    endpoint = add("add-endpoint", "Copy the endpoint file for your engine into a game")
    endpoint.add_argument("folder")
    endpoint.add_argument("--for", choices=list(ENDPOINTS), help="Without it, the files in the folder decide")
    add("mcp", "The host's connector: the same commands as tools, for an agent's harness")
    add("serve", "The process the other commands talk to. They start it for you").add_argument("--own", metavar="FOLDER", help=argparse.SUPPRESS)
    shutdown = add("shutdown", "Stop the host and everything it started. A game that you started yourself stays open")
    shutdown.add_argument("--game", action="store_true", help="ask that game to close too. It is asked, never forced")
    shutdown.add_argument("--all", action="store_true", help="stop every host on this computer, also one that was started in another app")
    return top


def elsewhere(argv: list[str]) -> str | None:
    """What to type in place of a command that does not exist."""
    name = argv[0] if argv else "-"
    known = parser()._subparsers._group_actions[0].choices
    if name.startswith("-") or name in known:
        return None
    close = difflib.get_close_matches(name, known, n=1)
    return f"There is no command {name}.\nTry: taketurn-host {ELSEWHERE.get(name) or (close[0] if close else '--help')}"


def main(argv: list[str] | None = None) -> int:
    if not sys.stdout.isatty() and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # a pipe on Windows has a code page, which lacks most letters
    if wrong := elsewhere(sys.argv[1:] if argv is None else argv):
        print(wrong, file=sys.stderr)
        return 2
    given = vars(parser().parse_args(argv))
    command, as_json = given.pop("command"), given.pop("json")
    if command == "serve":
        from taketurn_host.host import main as serve  # the library takes a moment to load. Only this one needs it.

        return serve(given["own"])
    if command == "mcp":
        from taketurn_host.connector import connector

        connector().run()
        return 0
    if command == "export":  # the signed card shows this, letter for letter
        given["typed"] = " ".join(["taketurn-host", *(sys.argv[1:] if argv is None else argv)])
    if command == "do":
        given["args"] = dict(given["args"])
        if given["action"] == "-":
            return do_lines(sys.stdin, given["state"], as_json)
    if command == "run":
        if len(given["scripts"]) < 2:
            given["script"] = next(iter(given.pop("scripts")), None)
        given["set"] = dict(given["set"] or [])
    if command == "predict":
        path, test, *more = (given.pop("check") or [None, None]) + [None]
        until = value(given["until"]) if given["until"] else None
        given |= {"path": path, "test": test, "value": value(more[0]) if more[0] is not None else None, "until": until}
    if command == "hold":
        given["on"] = given["on"] == "on"
    if command == "test":
        once, name = given.pop("once"), given.pop("name")
        if given["words"] == ["watch"]:
            return watch_tests(name, once, as_json)
        if once or name:
            parser().error("--once and --name go with: test watch")
    if command == "package" and given["what"] != "preview" and (given["state"] or given["story"]):
        parser().error("--state and --story go with: package preview")
    if command == "soak" and not given["report"]:
        return soak(given, as_json)
    try:
        if command == "shutdown":
            answer = _shutdown(given["game"], given["all"])
        elif command == "bundle":
            answer = {"ok": True, "data": _bundle(**given)}
        elif command == "play":
            answer = {"ok": True, "data": _play(**given)}
        elif command == "package" and given["what"] in ("trust", "distrust"):
            answer = {"ok": True, "data": trust(given["what"] == "trust")}
        elif command == "package" and given["what"] == "preview":
            answer = preview_package(**{key: one for key, one in given.items() if key != "what"})
        elif command == "package" and given["what"]:
            answer = {"ok": True, "data": make_package(given["what"], given["folder"], given["out"])}
        elif command == "agent":
            answer = {"ok": True, "data": agent_account(**given)}
        elif command == "help":
            answer = {"ok": True, "data": {"rules": rules, "keys": keys}[given["topic"]]() if given["topic"] else parser().format_help()}
        elif command == "try":
            answer = {"ok": True, "data": try_rules(**given)}
        elif command == "history":
            answer = {"ok": True, "data": history_of(given["last"])}
        elif command == "matches":
            answer = {"ok": True, "data": matches_of(given["n"])}
        elif command == "add-endpoint":  # it copies a file, so it needs no host
            answer = {"ok": True, "data": add_endpoint(Path(given["folder"]).resolve(), given["for"])}
        else:
            if command == "browser" and ((file := given.pop("file")) or given["name"] == "webview"):
                get_window(Path(file).resolve() if file else None)
            start_host()
            answer = _wait(command, given)
            if not answer:
                raise HostError("The host stopped in the middle of this.", f"taketurn-host {command}")
    except HostError as error:
        answer = error.answer
    except KeyboardInterrupt:  # Ctrl+C. The host is another program, so tell it.
        if command in ("run", "replay", "measure", "record", "export", "play"):
            command, answer = "stop", ask("stop", {}, timeout=10) or {"ok": True, "data": {}}
        else:
            return 130
    answer = typed(answer)
    if as_json:
        print(json.dumps(answer))
    elif answer["ok"]:
        print(words(command, answer))
        if "state" in answer:  # do --state
            print(json.dumps(answer["state"], indent=2, ensure_ascii=False))
        if one := answer.get("attempt"):  # apart from the state, which a program may read
            game = answer.get("open")
            print(standing(one) + (f" {game['name']} is open{', at ' * bool(game['address'])}{game['address']}." if game else ""), file=sys.stderr)
        if news := answer.get("news"):
            print(json.dumps({"news": news}, ensure_ascii=False), file=sys.stderr)
        if command == "describe" and answer["data"].get("saved"):
            print("No game is open. This is what it said the last time.", file=sys.stderr)
        if command == "run" and answer["data"].get("result") in ("won", "died"):  # apart from the attempt, which is JSON
            print(next_step(answer["data"], given.get("script")), file=sys.stderr)
    else:
        print(f"{answer['error']}\nTry: {answer['try']}", file=sys.stderr)
    return 0 if answer["ok"] and not (
        command == "test" and answer["data"].get("passed") is False
        or command == "try" and answer["data"]["mistakes"]
        or command == "play" and answer["data"].get("same") is False
        or command == "run" and any(one.get("pageLost") for one in answer["data"].get("attempts") or [answer["data"]])) else 1


def do_lines(lines, state: bool, as_json: bool) -> int:
    """`do -`: each line as it comes, so a program can write one, read the answer, and write the next. It goes on after a line that
    fails, and then ends with 1."""
    failed = False
    for text in lines:
        if not text.strip() or text.lstrip().startswith("#"):
            continue
        answer = one_line(text, state)
        failed |= not answer["ok"]
        if as_json:
            print(json.dumps({"line": text.strip(), **answer}), flush=True)
            continue
        said = words("do", answer) if answer["ok"] else f"{answer['error']} Try: {answer['try']}"
        print(f"{text.strip()}: {said}", flush=True)
        if "state" in answer:
            print(json.dumps(answer["state"], ensure_ascii=False), flush=True)
    return int(failed)


def one_line(text: str, state: bool = False) -> dict:
    """One action as it is typed, such as move x=1 z=0."""
    try:
        name, *given = shlex.split(text)
        args = dict(pair(one) for one in given)
    except (ValueError, argparse.ArgumentTypeError) as error:
        return HostError(f"I cannot read this line: {error}.", "one action a line, such as: move x=1 z=0").answer
    try:
        start_host()
        return ask("do", {"action": name, "args": args, "state": state}) or HostError(
            "The host stopped in the middle of this.", "taketurn-host do").answer
    except HostError as error:
        return error.answer


def get_window(file: Path | None) -> None:
    """The first time that a player on Linux or a Mac chooses our own window. Windows has it from the start."""
    from taketurn_host import fetch
    from taketurn_host.webview import WebView

    if not system.WINDOWS and not WebView.program():
        fetch.get(file, lambda text: print(text, file=sys.stderr, flush=True))


def matches_of(n: int | None) -> dict:
    """This is in the project's own folder too."""
    from taketurn_host.matches import matches

    return matches(project_folder(Path.cwd()), n)


def history_of(last: int) -> dict:
    """No host is needed for this: it is in the project's own folder."""
    from taketurn_host.attempts import Shelf

    found = Shelf(project_folder(Path.cwd())).history()
    return {"did": found[-last:] if last > 0 else [], "of": len(found)}


def watch_tests(name: str | None, once: bool, as_json: bool) -> int:
    """`test watch`: print each round as it ends, until Ctrl+C. The host watches, so an agent sees the same rounds."""
    def ask_host(command: str, **given) -> dict:
        answer = _wait(command, given)
        if not answer:
            raise HostError("The host stopped.", "taketurn-host test watch")
        if not answer["ok"]:
            raise HostError(answer["error"], answer["try"], answer.get("code"))
        return answer["data"]

    def show(done: dict) -> None:
        print(json.dumps(done) if as_json else colored(tested({"tests": done["results"]})), flush=True)

    try:
        start_host()
        if once:
            done = ask_host("round", name=name)
            show(done)
            return 1 if done["failed"] else 0
        done = ask_host("watch", on=True, name=name)
        if not as_json:
            tests = f"{len(done['tests'])} test{'s' * (len(done['tests']) > 1)}"
            print(f"Watching {', '.join(done['watching'])}, with {tests}. Ctrl+C stops it.", flush=True)
        after = done["round"] or 0
        while True:
            if done["round"]:
                after = done["round"]
                show(done)
            done = ask_host("results", after=after, wait_s=60, each=True)
    except HostError as error:
        print(json.dumps(error.answer)) if as_json else print(
            f"{error.answer['error']}\nTry: {error.answer['try']}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        ask("watch", {"on": False}, timeout=30)
        return 0


def soak(given: dict, as_json: bool) -> int:
    """Start a soak and follow it to its end. The host plays it, so it goes on when this program is closed. Ctrl+C ends it after the
    fights in play, and Ctrl+C once more stops waiting for them."""
    from taketurn_host.soak import progress, words as reported

    def ask_host(command: str, args: dict) -> dict:
        answer = _wait(command, {key: value for key, value in args.items() if value is not None})
        if not answer:
            raise HostError("The host stopped in the middle of this.", "taketurn-host soak --resume last")
        if not answer["ok"]:
            raise HostError(answer["error"], answer["try"], answer.get("code"))
        return answer["data"]

    def say(text: str, end: str = "\n") -> None:
        if not as_json:
            print(text, end=end, flush=True)

    asked, screen, told = False, sys.stdout.isatty(), time.monotonic()
    try:
        start_host()
        begun = ask_host("soak", given)
        say(f"Soak {begun['id']}: {begun['left']:,} fights on {begun['sessions']} windows. Ctrl+C ends it after the fights in play.")
        while True:
            try:
                time.sleep(1)
                now = ask_host("soak", {"report": begun["id"]})
                if not now["running"]:
                    break
                if screen:
                    say(f"\r{progress(now)}  ", end="")
                elif time.monotonic() - told > 60:  # a line a minute, for a log
                    told = time.monotonic()
                    say(progress(now))
            except KeyboardInterrupt:
                if asked:
                    say(f"\nIt still plays. See it with: taketurn-host soak --report {begun['id']}")
                    return 130
                asked = True
                say("\n" + words("stop", {"data": ask_host("stop", {})}))
    except HostError as error:
        print(json.dumps(error.answer)) if as_json else print(
            f"{error.answer['error']}\nTry: {error.answer['try']}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    say("\r" * screen + reported(now))
    if as_json:
        print(json.dumps({"ok": True, "data": now}))
    return 0


def colored(text: str) -> str:
    """FAILED in the brand's orange and PASSED in its mint, on a screen that shows colors."""
    if not sys.stdout.isatty() or "NO_COLOR" in os.environ:
        return text
    os.system("")  # an old Windows console shows colors only after this
    for word, color in (("FAILED", FAILED), ("PASSED", PASSED)):
        text = re.sub(rf"^{word}", f"\x1b[1;38;2;{color}m{word}\x1b[0m", text, flags=re.MULTILINE)
    return text


def _bundle(n: int | None, out: str | None) -> dict:
    """No host is needed for this: the attempt is in the project's own folder."""
    from taketurn_host.bundle import pack
    from taketurn_host.project import Project

    folder = project_folder(Path.cwd())
    return pack(folder, Project(folder, system.data_folder()).config(), n, out)


def try_rules(script: str | None, attempt: int | None, text: str | None = None, **when) -> dict:
    """No host is needed for this either. text: a script that is not saved yet."""
    from taketurn_host.project import Project
    from taketurn_host.tryout import tryout

    folder = project_folder(Path.cwd())
    name = script or Project(folder, system.data_folder()).config().get("script") or "taketurn/script.py"
    return tryout(folder, name, text, attempt, start=when["from"], stop=when["to"])


def _play(file: str, speed: float | None) -> dict:
    """Open the game a file carries, play its run with the rules and keys lit, and compare how it ends."""
    from taketurn_host.bundle import ending, unpack

    folder, about = unpack(Path(file).resolve())
    start_host()
    os.chdir(folder)  # from here it is a project like any other, and the host finds it by its folder

    def ask_host(command: str, given: dict) -> dict:
        answer = _wait(command, given)
        if not answer:
            raise HostError("The host stopped in the middle of this.", f"taketurn-host play {file}")
        if not answer["ok"]:
            raise HostError(answer["error"], answer["try"], answer.get("code"))
        return answer["data"]

    ask_host("open", {"url": None})
    now = ask_host("replay", {"n": about["attempt"], "speed": speed, "fast": False})
    return ending(about, now, ask_host("state", {"path": None}).get("crash"))


def read_package(folder: str | None) -> tuple:
    """The ZIP of a folder, or a ZIP itself, and what the host reads in it. Nothing in it is run."""
    from taketurn_host import packages

    place = Path(folder or "taketurn/package").resolve()
    try:
        data = place.read_bytes() if place.is_file() else packages.pack(place)
        return data, packages.read(data)
    except packages.BadPackage as error:
        raise HostError(f"This package does not work. {error}.", "fix that, then the same once more. What goes in one: "
                        "https://taketurn.favur.dev/docs/packages") from None


def make_package(what: str, folder: str | None, out: str | None) -> dict:
    """`package build` and `package check`. No host is needed."""
    data, made = read_package(folder)
    file = Path(out or "taketurn-package.zip").resolve() if what == "build" else None
    if file:
        file.write_bytes(data)
    return {"made": str(file) if file else None, **made.says(), "size": made.size, "files": sorted(made.files), "notes": list(made.notes)}


def preview_package(folder: str | None, out: str | None, state: str | None, story: bool) -> dict:
    """`package preview`. The state is the open game's, and else the file's. It starts no host and opens no game."""
    from taketurn_host.preview import preview, read_state

    package = read_package(folder)[1]
    answer = ask("state", {}) or {"ok": False}
    if answer["ok"]:
        now, source = answer["data"], "the open game"
    elif state:
        now, source = read_state(state), state
    else:
        raise HostError("No game of this project is open, so I have no state to show in the panel.",
                        "taketurn-host open, or give a saved one: taketurn-host package preview --state state.json")
    # The host tells its news once. It must not get lost here while an agent plays
    news = {"news": answer["news"]} if answer.get("news") else {}
    return {"ok": True, "data": preview(package, now, source, story, out, project_folder(Path.cwd())), **news}


def trust(yes: bool) -> dict:
    """`package trust`: a person at a terminal reads what it means, and types yes. An agent's shell has no terminal, so it cannot."""
    from taketurn_host.tools import ASKS, NAMES, Allowed

    start_host()
    answer = ask("package", {}) or HostError("The host stopped in the middle of this.", "the same once more").answer
    if not answer["ok"]:
        raise HostError(answer["error"], answer["try"])
    its, allowed = answer["data"], Allowed(system.data_folder())
    if not its.get("tools"):
        raise HostError("The open game brings no tools.", "taketurn-host package")
    if not yes:
        return {"said": "Its tools do not run any more." if allowed.drop(its["sha256"]) else "Its tools were not allowed."}
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise HostError("Only the player can allow a game's tools, and there is no person at this terminal.",
                        "the button in TakeTurn's window, or type this yourself: taketurn-host package trust")
    print(textwrap.fill(ASKS, 100), f"{its['name']} {its['version']}, SHA-256 {its['sha256']}", f"Its files, to look at: {its['path']}",
          *(f"  {name}: {NAMES[name]}" for name in its["tools"]), sep="\n")
    if input("Type yes to allow exactly this version: ").strip().lower() != "yes":
        return {"said": "Nothing was allowed."}
    allowed.add(its)
    return {"said": f"Allowed: the tools of {its['name']} {its['version']}. If the package changes, I ask again."}


def agent_account(what: str | None, name: str | None, yes: bool) -> dict:
    """`agent`: the account of the agent's own. It needs no host and no open game."""
    from taketurn_host.project import Project

    home = system.data_folder()
    url = Project(project_folder(Path.cwd()), home).config().get("url")
    now = agents.says(home, url)
    if what == "create":
        if not now["account"]:
            _sure(yes, f"This makes a public account for your agent at {now['site']}, under the terms of that site. Everybody can see its name.")
        return agents.create(home, url, name)
    if what == "use":
        return agents.use(home, url, getpass.getpass(f"The key of your agent's account at {now['site']}: ") if sys.stdin.isatty() else sys.stdin.readline())
    if what == "forget":
        if now["account"]:
            _sure(yes, f"This takes the key of {now['account']} away from this computer. Without it nobody gets into that account again, "
                       f"unless it is linked to a person at {now['site']}.")
        return agents.forget(home, url)
    return now


def _sure(yes: bool, what: str) -> None:
    """A person at a terminal answers here. An agent asks the player first, and says so with --yes."""
    if yes:
        return
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise HostError(f"{what} So the player has to say yes first.", "ask the player, and then the same with --yes")
    print(what)
    if input("Type yes to go on: ").strip().lower() != "yes":
        raise HostError("Nothing was changed.", "taketurn-host agent")


def packaged(data: dict) -> str:
    """What the open game brought, for a person."""
    if data["status"] == "none":
        return "This game brings no package. It plays all the same."
    if data["status"] == "failed":
        return f"The game's package does not work, so I play without it. {data['error']}."
    tools = [f"Its tools: {', '.join(data['tools'])}. They run after you allow them: taketurn-host package trust"] if data.get("tools") else []
    lines = [f"{data['name']}, package {data['id']} {data['version']}, from {'the game' if data['from'] == 'game' else data['from']}.",
             f"Its files, to look at: {data['path']}", f"SHA-256: {data['sha256']}", *tools]
    return "\n".join([*lines, *(f"Left out: {one}." for one in data.get("notes", []))])


def made(data: dict) -> str:
    """What `package build` and `package check` say."""
    lines = [f"{data['name']}, package {data['id']} {data['version']}: {len(data['files'])} files, {data['size'] / 1000:.1f} KB.",
             *(f"Left out: {one}." for one in data["notes"])]
    return "\n".join([*lines, *([f"Wrote {data['made']}."] if data["made"] else [] if data["notes"] else ["It works."])])


def previewed(data: dict) -> str:
    """What `package preview` says."""
    lines = [f"Picture: {data['picture']}", f"The state in it is from {data['state']}.", *(f"Left out: {one}." for one in data["notes"])]
    if data["tooTall"]:
        lines.append(f"The panel is {data['tooTall']} px too tall for the window, so it scrolls.")
    if not data["story"]:
        lines.append("In a match, a call, a quote and news take room too. To see that, add --story.")
    return "\n".join(lines)


def _wait(command: str, given: dict) -> dict | None:
    """Ask on another thread. On Windows, Ctrl+C cannot end a wait for a socket."""
    if command == "run" and given.get("level") is None and not any(given.get(name) for name in ("levels", "live", "from")):
        said = ask("attempts", {"last": 1}, 10) or {}  # before it plays, or five runs on the wrong level are done by the time you see it
        if last := said.get("ok") and said["data"]:
            level = last[0].get("level")
            if level not in (None, 1):
                print(f"Level {level}, as last time. To choose: --level 1", file=sys.stderr, flush=True)
    answers = []
    longest = None if given.get("wait") else LONGER.get(command, LONGEST)
    asking = threading.Thread(target=lambda: answers.append(send(command, given, longest)), daemon=True)
    asking.start()
    many = bool(given.get("scripts") or given.get("seeds") or given.get("levels"))
    if many and given.get("wait"):  # it may take an hour, and to wait must not look like to hang
        print("Playing one run after the other, until the last one. How far it is: taketurn-host attempts --table", file=sys.stderr, flush=True)
    said = time.monotonic() + 5 if command == "run" and not given.get("live") and not given.get("wait") else math.inf
    far = time.monotonic() + 3 if command == "export" else math.inf
    waits_at = time.monotonic() + 0.3 if command == "open" and not given.get("url") and not _address() else math.inf
    while asking.is_alive():
        asking.join(0.1)
        if asking.is_alive() and time.monotonic() > waits_at:
            print("I know no address for this game, so I wait for one that joins by itself. If your game runs already, that takes a few seconds. If not, start it now.", file=sys.stderr, flush=True)
            waits_at = math.inf
        if time.monotonic() > far:  # apart from the answer, which may be JSON
            if text := ((ask("progress", {}, timeout=5) or {}).get("data") or {}).get("said"):
                print(text, file=sys.stderr, flush=True)
            far = time.monotonic() + 10
        if time.monotonic() > said:  # an agent's own command may be stopped before the attempt ends
            print("Playing one run after the other. The table comes after 100 s, with the runs that ended by then. To wait for "
                  "all of them, add --wait." if many else
                  "Playing. The answer comes when it ends. To get one at once, add --live, then ask: "
                  "taketurn-host attempts --last 1",
                  file=sys.stderr, flush=True)
            said = math.inf
    return answers[0] if answers else None


def _address() -> str | None:
    """The address in taketurn.json. The host names a mistake in that file."""
    from taketurn_host.project import Project

    try:
        return Project(project_folder(Path.cwd()), system.data_folder()).config().get("url")
    except HostError:
        return "unknown"


def _shutdown(game: bool = False, every: bool = False) -> dict:
    """Stop this project's host. every: each one on this computer. game: a game that somebody started by hand too."""
    if every:
        if each := [answer["data"] if answer["ok"] else {} for home, _ in all_places() if (answer := _stop(home, game))]:
            return {"ok": True, "data": {"each": each} if len(each) > 1 else each[0]}
    elif answer := _stop(place(), game):
        return answer if answer["ok"] else {"ok": True, "data": {}}
    return {"ok": True, "data": {"elsewhere": [{"app": app, "pid": read_host_json(home).get("pid")} for home, app in all_places()]}}


def _stop(home: Path, game: bool) -> dict | None:
    """Ask the host to stop, and wait until it has: the last thing it does is take host.json away. None when no host is there."""
    pid = read_host_json(home).get("pid")
    answer = ask("shutdown", {"game": game}, 40, home)
    if answer:
        until = time.monotonic() + STOPS
        while (home / "host.json").exists():
            if time.monotonic() > until:
                raise HostError(f"The host did not stop in {STOPS} seconds. It is process {pid}, and it may still wait for a window to close.",
                                f"look if a window of the game is still open, and close it. Or end process {pid}")
            time.sleep(0.05)
    return answer

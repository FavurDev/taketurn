"""A package's own tools. They are code, so the player says yes first, and only for exactly that package."""

import json
import shutil
import threading
import time
import urllib.request

import pytest

from taketurn_host import cli, tools
from taketurn_host.connector import connector
from taketurn_host.packages import read
from taketurn_host.project import HostError
from taketurn_host.tools import Allowed, run
from tests.stub_match import FILES, KIT, zipped
from tests.test_connector import use
from tests.test_match import match, window  # noqa: F401

GOOD = """import json, sys
asked = json.load(sys.stdin)
state, before = asked["state"], asked["before"]
if asked["tool"] == "legal_moves":
    print(json.dumps([{"plot": n} for n in range(state["sap"])]))
elif asked["tool"] == "explain_result":
    print(json.dumps({"gained": state["owns"]["you"] - before["owns"]["you"] if before else None}))
else:
    print(json.dumps({"plan": asked["args"], "costs": 2}))
"""
HAS = ["legal_moves", "preview_plan", "explain_result"]
ALL = {"tools": {"run": "tools/garden.py", "has": HAS}}


def package(code=GOOD, **parts):
    return read(zipped(KIT | ALL | parts, FILES | {"tools/garden.py": code}))


def yes(home, one) -> Allowed:
    allowed = Allowed(home)
    allowed.add(one.says())
    return allowed


def test_nothing_runs_before_the_player_says_yes_and_a_changed_package_asks_again(tmp_path):
    mark = tmp_path / "ran"
    code = f"open({str(mark)!r}, 'w').close()\nprint('{{}}')\n"
    first, changed = package(code), package(code + "# one more line\n")
    allowed = Allowed(tmp_path)
    with pytest.raises(HostError, match="has not allowed"):
        run(first, allowed, "legal_moves", {}, {}, None, tmp_path)
    assert not mark.exists()
    allowed.add(first.says())
    assert run(first, allowed, "legal_moves", {}, {}, None, tmp_path) == {"fromTheGame": {}} and mark.exists()
    mark.unlink()
    with pytest.raises(HostError, match="has not allowed"):
        run(changed, allowed, "legal_moves", {}, {}, None, tmp_path)
    assert not mark.exists() and allowed.drop(first.sha256) and not allowed.has(first) and not allowed.drop(first.sha256)


@pytest.mark.parametrize("code, why", [
    ("import sys\nsys.exit('no such plot')", "no such plot"), ("print('hello')", "no JSON"), ("print(3)", "no JSON"), ("print('[' * 9000)", "no JSON"),
    ("print('x' * 99999)", "no JSON|more than 64 KB"), ("while True: print('x' * 9999, flush=True)", "more than 64 KB")])
def test_a_tool_that_fails_says_so_and_takes_nothing_down(tmp_path, code, why):
    one = package(code)
    with pytest.raises(HostError, match=why):
        run(one, yes(tmp_path, one), "legal_moves", {}, {}, None, tmp_path)


@pytest.mark.flaky(reruns=3)
def test_a_tool_that_never_ends_is_stopped(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "LONGEST", 0.5)
    one, began = package("while True: pass"), time.monotonic()
    with pytest.raises(HostError, match="more than 0.5 s"):
        run(one, yes(tmp_path, one), "legal_moves", {}, {}, None, tmp_path)
    assert time.monotonic() - began < 18


def test_a_tool_gets_nothing_of_the_players(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_SECRET_TOKEN", "hush")
    one = package("import json, os, sys\nprint(json.dumps([dict(os.environ), sys.path, os.getcwd()]))")
    env, path, folder = run(one, yes(tmp_path, one), "legal_moves", {}, {}, None, tmp_path)["fromTheGame"]
    assert "MY_SECRET_TOKEN" not in env and "PATH" not in {name.upper() for name in env}
    assert not [one for one in path if "site-packages" in one] and "taketurn-tool-" in folder


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_a_tool_in_javascript_reads_its_own_folder_only(tmp_path):
    (tmp_path / "secret.txt").write_text("hush")
    code = ("import { readFileSync } from 'node:fs';\nconst asked = JSON.parse(readFileSync(0, 'utf8'));\nlet saw = 'nothing';\n"
            f"try {{ saw = readFileSync({json.dumps(str(tmp_path / 'secret.txt'))}, 'utf8'); }} catch {{}}\n"
            "console.log(JSON.stringify({ tool: asked.tool, saw }));\n")
    one = read(zipped(KIT | {"tools": {"run": "tools/garden.mjs", "has": HAS}}, FILES | {"tools/garden.mjs": code}))
    assert run(one, yes(tmp_path, one), "preview_plan", {}, {}, None, tmp_path) == {"fromTheGame": {"tool": "preview_plan", "saw": "nothing"}}


@pytest.mark.parametrize("wrong", [
    {"run": "tools/none.py", "has": HAS}, {"run": "../x.py", "has": HAS}, {"run": "guide/start.md", "has": HAS}, {"run": "tools/garden.py", "has": ["shell"]},
    {"run": "tools/garden.py", "has": []}, {"run": "tools/garden.py", "has": HAS, "args": ["-c"]}])
def test_only_the_three_names_and_a_file_of_the_package(wrong):
    made = package(tools=wrong)
    assert "tools" not in made.parts and made.notes


def post(page, token, command, **args):
    request = urllib.request.Request(f"http://127.0.0.1:{page.host.host.port}/api/{command}", json.dumps({"project": ".", "args": args}).encode(),
                                     {"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(request))


def test_an_agent_cannot_say_yes_for_the_player_and_the_player_can(match):  # noqa: F811
    page = match(kit=KIT | ALL, files=FILES | {"tools/garden.py": GOOD})
    page.host.run("wait")
    (told, _), (refused, failed) = use(("describe", {}), ("game_tool", {"name": "legal_moves"}))
    assert json.loads(told)["gameTools"]["allowed"] is False and failed and "has not allowed" in refused
    asked = window(page)["tools"]
    assert asked["has"] == HAS and "can do what any program" in asked["asks"]
    host = page.host.host
    refused = post(page, host.token, "trust", sha256=asked["sha256"])
    assert not refused["ok"] and "Only the player" in refused["error"], "the token of the commands is an agent's too"
    assert not post(page, host.view, "trust", sha256="0" * 64)["ok"], "another package than the one that was shown"
    assert not host.match.allowed.has(host.match.package)
    assert post(page, host.view, "trust", sha256=asked["sha256"])["ok"]
    assert window(page)["tools"]["asks"] is None
    page.grow(you=2)
    page.host.run("wait")
    (moves, _), (plan, _), (why, _) = use(("game_tool", {"name": "legal_moves"}), ("game_tool", {"name": "preview_plan", "args": {"plots": [4]}}),
                                          ("game_tool", {"name": "explain_result"}))
    assert len(json.loads(moves)["fromTheGame"]) == 5 and json.loads(plan)["fromTheGame"]["plan"] == {"plots": [4]}
    assert json.loads(why)["fromTheGame"] == {"gained": 2}, "it saw the state when the turn before began"


def test_the_connector_has_no_tool_that_says_yes():
    import asyncio

    names = {tool.name for tool in asyncio.run(connector().list_tools())}
    assert "game_tool" in names and not [name for name in names if "trust" in name or "allow" in name]


def test_the_command_needs_a_person_at_a_terminal(match, monkeypatch, capsys):  # noqa: F811
    page = match(kit=KIT | ALL, files=FILES | {"tools/garden.py": GOOD})
    allowed, its = page.host.host.match.allowed, page.host.host.match.package
    assert cli.main(["package", "trust"]) == 1 and "no person at this terminal" in capsys.readouterr().err
    for one in ("stdin", "stdout"):
        monkeypatch.setattr(getattr(cli.sys, one), "isatty", lambda: True, raising=False)
    answers = iter(["y", "yes"])
    monkeypatch.setattr("builtins.input", lambda words: next(answers))
    assert cli.main(["package", "trust"]) == 0 and not allowed.has(its), "only the whole word"
    assert cli.main(["package", "trust"]) == 0 and allowed.has(its) and its.sha256 in capsys.readouterr().out
    assert cli.main(["package", "distrust"]) == 0 and not allowed.has(its)


@pytest.mark.flaky(reruns=3)
@pytest.mark.exact
def test_a_slow_tool_holds_up_no_other_command(match):  # noqa: F811
    page = match(kit=KIT | ALL, files=FILES | {"tools/garden.py": "import time\ntime.sleep(4.5)\nprint('{}')"})
    page.host.host.match.allowed.add(page.host.host.match.package.says())
    busy = threading.Thread(target=lambda: page.host.run("tool", name="legal_moves"))
    busy.start()
    time.sleep(0.2)
    began = time.monotonic()
    assert page.host.run("state")["ok"] and time.monotonic() - began < 3
    busy.join()

"""An account of the agent's own: how it is made and kept, and that a game opens signed in with it, in Chrome and in TakeTurn's own window.

Spawn is tests/stub_spawn.py here, and the keychain is a dictionary. No test reaches either of the real ones.
"""

import asyncio
import json
import threading
import types

import pytest
from keyring.errors import KeyringError
from mcp import Client

from taketurn_host import agents, chrome, cli, system, webview
from taketurn_host.connector import connector
from taketurn_host.project import HostError
from tests.stub_spawn import GAME, Spawn, switches
from tests.test_field import home, runtime, site, table  # noqa: F401

REAL = agents.vault  # conftest.py puts another in its place for every test


class Vault(dict):
    """A keychain. forgets: it takes all and keeps nothing. locked: it says no."""

    forgets = locked = False

    def _open(self):
        if self.locked:
            raise KeyringError("locked")

    def set_password(self, service, name, key):
        self._open()
        if not self.forgets:
            self[service, name] = key

    def get_password(self, service, name):
        self._open()
        return self.get((service, name))

    def delete_password(self, service, name):
        self._open()
        self.pop((service, name), None)


@pytest.fixture
def vault(monkeypatch):
    made = Vault()
    monkeypatch.setattr(agents, "vault", lambda: made)
    return made


@pytest.fixture
def spawn(site, vault, monkeypatch):  # noqa: F811
    made = Spawn(site, monkeypatch)
    monkeypatch.setattr(agents, "SITES", {made.url: agents.Spawn("Spawn", made.url)})
    return made


def written(*folders) -> bytes:
    """All that is in these folders, but for what a browser keeps for itself: its own history has each address that it showed."""
    return b"".join(file.read_bytes() for folder in folders for file in folder.rglob("*") if file.is_file() and "browsers" not in file.parts)


# The account


def test_a_new_account_has_its_key_in_the_keychain_and_nowhere_else(tmp_path, spawn, vault):
    assert agents.says(tmp_path, spawn.url) == {"site": "Spawn", "account": None, "page": None}
    made = agents.create(tmp_path, spawn.url + GAME, "ada_plays")
    assert made == agents.says(tmp_path, spawn.url) == {"site": "Spawn", "account": "@@ada_plays", "page": f"{spawn.url}/@@ada_plays"}
    assert vault == {("taketurn-host", f"{spawn.url} @@ada_plays"): "sak_secret1"}, "and the trial entry is gone"
    assert b"ada_plays" in written(tmp_path) and b"sak_" not in written(tmp_path)


def test_a_name_is_made_up_when_none_is_given(tmp_path, spawn):
    assert agents.NAME.fullmatch(agents.create(tmp_path, spawn.url)["account"].removeprefix("@@"))


def test_a_second_account_is_never_made(tmp_path, spawn):
    agents.create(tmp_path, spawn.url, "one")
    with pytest.raises(HostError, match="has an account at Spawn: @@one"):
        agents.create(tmp_path, spawn.url, "two")
    assert spawn.agents == {"one"}


@pytest.mark.parametrize("wrong", ["forgets", "locked"])
def test_no_account_is_made_when_its_key_could_not_be_kept(tmp_path, spawn, vault, wrong):
    setattr(vault, wrong, True)
    with pytest.raises(HostError, match="keychain"):
        agents.create(tmp_path, spawn.url)
    assert not spawn.asked and not vault


def test_a_keychain_that_is_a_plain_file_is_none(monkeypatch):
    import keyring

    plain = type("PlaintextKeyring", (), {"__module__": "keyrings.alt.file"})()
    monkeypatch.setattr(keyring, "get_keyring", lambda: plain)
    with pytest.raises(HostError, match="no keychain"):
        REAL()


@pytest.mark.parametrize(("status", "code", "says"), [
    (409, "username_taken", "has that name already"), (429, "signup_rate_limited", "internet address today"),
    (429, "signup_floor_reached", "no more new accounts"), (500, "token_mint_failed", r"said no \(500\)"), (200, None, "no useful answer")])
def test_what_the_site_says_no_to_is_said_in_plain_words(tmp_path, spawn, vault, status, code, says):
    spawn.refuse = status, {"error": code}
    with pytest.raises(HostError, match=says):
        agents.create(tmp_path, spawn.url, "ada")
    assert not vault and agents.says(tmp_path, spawn.url)["account"] is None


@pytest.mark.parametrize("name", ["Ada", "a b", "../x", "a" * 31])
def test_a_name_of_another_kind_is_not_even_sent(tmp_path, spawn, name):
    with pytest.raises(HostError, match="small letters"):
        agents.create(tmp_path, spawn.url, name)
    assert not spawn.asked


def test_an_account_that_is_there_comes_in_by_its_key_and_a_persons_does_not(tmp_path, spawn, vault):
    spawn.agents.add("rook")
    spawn.keys["sak_rook"] = "rook"
    with pytest.raises(HostError, match="a person's account"):
        agents.use(tmp_path, spawn.url, "sak_person")
    with pytest.raises(HostError, match="does not take the key"):
        agents.use(tmp_path, spawn.url, "sak_wrong")
    assert not vault
    assert agents.use(tmp_path, spawn.url, " sak_rook\n")["account"] == "@@rook"
    assert list(vault.values()) == ["sak_rook"]


def test_a_key_never_follows_the_site_to_another_address(tmp_path, spawn, site):  # noqa: F811
    spawn.agents.add("rook")
    spawn.keys["sak_rook"] = "rook"
    agents.use(tmp_path, spawn.url, "sak_rook")
    spawn.asked.clear()
    spawn.moved = f"{site.other}/api/agent/v1/login-link"
    with pytest.raises(HostError, match=r"said no \(307\)"):
        agents.Account(tmp_path, spawn.url).door(tmp_path / "p", spawn.url + GAME)
    assert len(spawn.asked) == 1, "it was asked once, and nobody was asked after that"


def test_a_door_at_another_site_stays_shut(tmp_path, spawn):
    agents.create(tmp_path, spawn.url)
    spawn.elsewhere = "https://example.com"
    with pytest.raises(HostError, match="another kind"):
        agents.Account(tmp_path, spawn.url).door(tmp_path / "p", spawn.url + GAME)


def test_forget_takes_the_key_and_the_agents_browsers_and_leaves_the_players(tmp_path, spawn, vault):
    agents.create(tmp_path, spawn.url, "ada")
    theirs = [one.profile_for(agents.root(tmp_path), spawn.url) for one in (chrome, webview)]
    ours = [one.profile_for(tmp_path, spawn.url) for one in (chrome, webview)]
    for one in theirs + ours:
        (one / "d").mkdir(parents=True)
    assert agents.forget(tmp_path, spawn.url) == {"site": "Spawn", "forgot": "@@ada"}
    assert not vault and not any(one.exists() for one in theirs) and all(one.exists() for one in ours)
    assert agents.says(tmp_path, spawn.url)["account"] is None


def test_a_browser_that_still_closes_is_waited_for_and_one_that_stays_open_is_not_taken_away(tmp_path, monkeypatch):
    profile = tmp_path / "p"
    (profile / "d").mkdir(parents=True)
    held = iter([True, False, True, False])
    monkeypatch.setattr(agents.system, "in_use", lambda where: where == profile / "d" and next(held, False))
    agents.clear(profile, "https://a.test")
    assert not profile.exists() and next(held) is True, "it looked twice"
    profile.mkdir()
    monkeypatch.setattr(chrome, "CLOSES", 0.2)
    monkeypatch.setattr(agents.system, "in_use", lambda where: where == profile)
    with pytest.raises(HostError, match="open already"):
        agents.clear(profile, "https://a.test")
    assert profile.exists()


def test_a_game_at_another_site_has_no_such_account(tmp_path, spawn):
    for ask in (agents.says, agents.create, agents.forget):
        with pytest.raises(HostError, match="only at Spawn"):
            ask(tmp_path, "https://example.com/game")


def test_the_only_site_that_we_know_is_spawn():
    assert list(agents.SITES) == ["https://www.spawn.co"]


# The command and the connector


@pytest.fixture
def say(home, folder, spawn, capsys):  # noqa: F811
    (folder / "taketurn.json").write_text(json.dumps({"url": spawn.url + GAME}))

    def say(*words):
        code = cli.main(list(words))
        out = capsys.readouterr()
        return code, out.out + out.err

    return say


def test_the_command_makes_no_account_without_a_yes(say, spawn):
    assert say("agent") == (0, "Your agent has no account at Spawn here. To make one: taketurn-host agent create\n")
    code, said = say("agent", "create", "ada")
    assert code == 1 and "public account" in said and "ask the player" in said and not spawn.asked
    assert say("agent", "create", "ada", "--yes") == (0, f"Your agent is @@ada at Spawn: {spawn.url}/@@ada\nTo play with it: taketurn-host open --as agent\n")
    code, said = say("agent", "forget")
    assert code == 1 and "nobody gets into that account again" in said and "@@ada" in say("agent")[1]
    assert "gone from this computer" in say("agent", "forget", "--yes")[1]


def test_a_person_at_a_terminal_answers_there(say, spawn, monkeypatch):
    for stream in ("stdin", "stdout"):
        monkeypatch.setattr(getattr(cli.sys, stream), "isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda _: "no")
    assert say("agent", "create")[0] == 1 and not spawn.asked
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    assert say("agent", "create")[0] == 0 and len(spawn.agents) == 1


def test_a_key_comes_from_the_input_and_is_never_a_word_of_the_command(say, spawn, vault, monkeypatch):
    spawn.agents.add("rook")
    spawn.keys["sak_rook"] = "rook"
    monkeypatch.setattr(cli.sys, "stdin", types.SimpleNamespace(isatty=lambda: False, readline=lambda: "sak_rook\n"))
    code, said = say("agent", "use")
    assert code == 0 and "@@rook" in said and "sak_" not in said and list(vault.values()) == ["sak_rook"]


def test_an_agent_can_ask_and_create_through_the_connector(say, spawn):
    async def ask():
        async with Client(connector()) as host:
            first = await host.call_tool("agent_account", {})
            second = await host.call_tool("agent_account", {"create": True, "name": "ada"})
            third = await host.call_tool("agent_account", {"create": True})
            return [(one.is_error, one.content[0].text) for one in (first, second, third)]

    first, second, third = asyncio.run(ask())
    assert json.loads(first[1])["account"] is None and json.loads(second[1])["account"] == "@@ada"
    assert third[0] and "has an account" in third[1] and "sak_" not in str((first, second, third))


# The game


def test_the_agent_plays_beside_the_player_and_signs_in_once(table, spawn, vault):  # noqa: F811
    """Nobody types anything. The game opens signed in, the next open needs no new door, and the player's own browser is as it was."""
    agents.create(table.host.host.home, spawn.url, "ada")
    opened = table.open(GAME + "?room=7", account="agent")
    assert opened["name"] == "Plots" and opened["account"] == "@@ada" and spawn.games == ["ada"]
    assert len(spawn.doors) == 1 and switches(spawn.doors[0])["room"] == "7" and switches(spawn.doors[0])["taketurn"] == "1"
    state = table.host.run("state")
    assert state["open"] == {"name": "Plots", "address": spawn.url + GAME + "?room=7", "account": "@@ada"}

    assert table.open(GAME, account="agent")["account"] == "@@ada"
    assert spawn.games == ["ada", "ada"] and len(spawn.doors) == 1

    opened = table.open(GAME)  # the player's account is what it is without a word
    assert "account" not in opened and "account" not in table.host.run("state")["open"] and spawn.games[-1] == "nobody"

    said = json.dumps([opened, state])
    table.host.stop()
    kept = written(table.host.host.home, table.host.folder)
    assert not any(secret in said or secret.encode() in kept for secret in ("sbk_once", "sak_secret"))


def test_a_first_open_that_waits_for_a_yes_to_the_site_has_signed_in_already(table, spawn, monkeypatch):  # noqa: F811
    """The usual first time: the game is there and may not connect yet. A second door would meet a browser that holds an account."""
    agents.create(table.host.host.home, spawn.url, "ada")
    allows = type(table.host.link).allows
    monkeypatch.setattr(type(table.host.link), "allows", lambda self, one: False)
    refused = table.open(GAME, ok=False, click=False, account="agent")
    assert "wants to connect" in refused["error"] and "signing in" not in refused["error"]
    monkeypatch.setattr(type(table.host.link), "allows", allows)
    assert table.open(GAME, account="agent")["account"] == "@@ada" and spawn.games == ["ada", "ada"] and len(spawn.doors) == 1


def test_a_browser_that_was_killed_signs_in_again(table, spawn):  # noqa: F811
    """It may have lost the sign-in, and then the agent would play as a guest while we say its name."""
    agents.create(table.host.host.home, spawn.url, "ada")
    table.open(GAME, account="agent")
    system.end(table.host.host.surface.program)
    table.host.host.surface.wait(10)
    assert table.open(GAME, account="agent")["account"] == "@@ada"
    assert spawn.games == ["ada", "ada"] and len(spawn.doors) == 2


def test_signing_in_anew_starts_with_an_empty_browser(table, spawn):  # noqa: F811
    agents.create(table.host.host.home, spawn.url, "ada")
    table.open(GAME, account="agent")
    clicking = threading.Thread(target=table.click)
    clicking.start()
    answer = table.host.run("open", browser=table.runtime, who="agent", sign_in=True)
    clicking.join()
    assert answer["ok"], answer
    assert spawn.games == ["ada", "ada"] and len(spawn.doors) == 2


def test_the_agent_plays_with_sound_and_the_way_to_it_keeps_the_agent(table, spawn):  # noqa: F811
    agents.create(table.host.host.home, spawn.url, "ada")
    muted = table.open(GAME, account="agent")
    assert muted["sound"] is False
    assert "taketurn-host open --as agent --sound" in cli.words("open", {"data": muted | {"browser": {"name": "chrome", "version": "1"}}})
    clicking = threading.Thread(target=table.click)
    clicking.start()
    answer = table.host.run("open", browser=table.runtime, who="agent", sound=True)
    clicking.join()
    assert answer["ok"], answer
    assert (answer["data"]["account"], answer["data"]["sound"]) == ("@@ada", True) and "muted" not in cli.words("open", answer)


def test_with_no_account_the_game_that_is_open_stays_open(table, spawn):  # noqa: F811
    table.open(GAME)
    answer = table.host.run("open", browser=table.runtime, who="agent")
    assert not answer["ok"] and "no account at Spawn yet" in answer["error"] and "ask the player" in answer["try"]
    assert table.state()

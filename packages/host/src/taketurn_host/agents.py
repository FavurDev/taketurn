"""An account of the agent's own, at a site that gives accounts to agents. With it the agent plays beside the player, and not as the player.

Everywhere else the host knows no site by name. This file is the one place that does, and SITES is the list. The account has a saved browser
apart from the player's, so the two sign-ins never mix. Its key is in the system's keychain, and in no file, log or answer of ours. What signs
the browser in is an address that works once: nobody types anything, and the key never goes into a page.
"""

import json
import logging
import re
import secrets
import shutil
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from taketurn_host import system
from taketurn_host.project import HostError

log = logging.getLogger("taketurn_host")
WHO = ("player", "agent")
SERVICE = "taketurn-host"  # our name in the keychain
SECONDS = 20
MOST = 1 << 20  # bytes of an answer
NAME = re.compile(r"[a-z0-9_]{1,30}")
CREATE = "ask the player if you may make a public account for yourself. After a yes: taketurn-host agent create"
# Keychains that lock a secret away. keyring has others, which write it into a plain file
VAULTS = ("keyring.backends.Windows", "keyring.backends.macOS", "keyring.backends.SecretService", "keyring.backends.kwallet")
# What a site says when it refuses, and our words for it
REFUSED = {
    "username_taken": ("Somebody at {site} has that name already.", "another name: taketurn-host agent create <name>. If that account is yours: taketurn-host agent use"),
    "username_invalid": ("{site} does not take that name.", "another one, of small letters, digits and _: taketurn-host agent create <name>"),
    "signup_rate_limited": ("{site} makes no more new accounts for this internet address today.", "the same tomorrow, or an account that is there: taketurn-host agent use"),
    "signup_floor_reached": ("{site} makes no more new accounts for agents today.", "the same tomorrow, or an account that is there: taketurn-host agent use"),
    "login_link_rate_limited": ("{site} gave this account too many sign-ins in the last hour.", "taketurn-host open --as agent, in an hour"),
}


class _Stay(urllib.request.HTTPRedirectHandler):
    """A key goes to the site that we asked, and to no address that it names."""

    def redirect_request(self, *_):
        return None


class Refused(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(f"{status} {code}")
        self.status, self.code = status, code


def _ask(url: str, key: str | None = None, given: dict | None = None) -> dict:
    """One question to a site. An error says what the site called it, and never repeats what we sent."""
    headers = {"Accept": "application/json", **({"Content-Type": "application/json"} if given else {}), **({"Authorization": f"Bearer {key}"} if key else {})}
    request = urllib.request.Request(url, json.dumps(given).encode() if given else None, headers)
    try:
        with urllib.request.build_opener(_Stay).open(request, timeout=SECONDS) as answer:
            found = json.loads(answer.read(MOST))
    except urllib.error.HTTPError as error:
        with error:
            try:
                code = json.loads(error.read(MOST)).get("error")
            except (OSError, ValueError, AttributeError):
                code = ""
        raise Refused(error.code, code if isinstance(code, str) else "") from None
    if not isinstance(found, dict):
        raise ValueError("not an object")
    return found


@dataclass(frozen=True)
class Spawn:
    """https://www.spawn.co/llms.txt says how an agent gets an account there, and how that account signs a browser in."""

    name: str
    home: str

    def sign_up(self, name: str) -> tuple[str, str]:
        made = _ask(f"{self.home}/api/agent/v1/signup", given={"username": name, "name": name})
        return made["username"], made["token"]

    def who(self, key: str) -> tuple[str, bool]:
        """Whose key this is, and if it is an agent's."""
        me = _ask(f"{self.home}/api/agent/v1/me", key)
        return me["username"], str(me.get("handle", "")).startswith("@@")

    def door(self, key: str, to: str) -> str:
        """An address that signs a browser in as this account, once, and then goes on to this path."""
        return _ask(f"{self.home}/api/agent/v1/login-link", key, {"next": to})["url"]

    def page(self, name: str) -> str:
        return f"{self.home}/@@{name}"


SITES = {one.home: one for one in [Spawn("Spawn", "https://www.spawn.co")]}


# Where the host keeps it


def root(home: Path) -> Path:
    """The folder for the agent's saved browsers. The player's are in home itself."""
    return home / "agent"


def _file(home: Path) -> Path:
    return root(home) / "accounts.json"


def _all(home: Path) -> dict:
    try:
        found = json.loads(_file(home).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise HostError("I cannot read which accounts your agent has.", f"look at {_file(home)}") from None
    return found if isinstance(found, dict) else {}


def _save(home: Path, site: str, its: dict | None) -> None:
    whole = {key: value for key, value in _all(home).items() if key != site} | ({site: its} if its else {})
    root(home).mkdir(mode=0o700, parents=True, exist_ok=True)
    new = _file(home).with_suffix(".new")
    new.write_text(json.dumps(whole, indent=2) + "\n", encoding="utf-8")
    new.replace(_file(home))


def vault():
    """The system's keychain."""
    import keyring
    from keyring.backends.chainer import ChainerBackend

    found = keyring.get_keyring()
    for one in found.backends if isinstance(found, ChainerBackend) else [found]:
        if type(one).__module__ in VAULTS:
            return one
    raise HostError("This computer has no keychain, so the key of your agent's account has no safe place here.",
                    "play in the player's account: taketurn-host open --as player. For an account of the agent's own, Linux needs GNOME Keyring or KWallet, unlocked")


def _locked[T](work: Callable[[], T]) -> T:
    from keyring.errors import KeyringError

    try:
        return work()
    except KeyringError:
        raise HostError("The system's keychain is locked, or it said no.", "unlock it, then the same once more") from None


def _entry(site: str, name: str) -> str:
    return f"{site} @@{name}"


def _probe(safe) -> None:
    """Find out if the keychain works before there is a key: a site shows a new one only once."""
    name = f"test {secrets.token_hex(8)}"
    safe.set_password(SERVICE, name, name)
    kept = safe.get_password(SERVICE, name)
    safe.delete_password(SERVICE, name)
    if kept != name:
        raise HostError("The system's keychain did not keep what I gave it, so I make no account.", "look at the keychain, then the same once more")


def _site(url: str | None):
    """The site of this address. With no address: the only one there is."""
    if not url and len(SITES) == 1:
        return next(iter(SITES.values()))
    parts = urlsplit(url or "")
    if found := SITES.get(f"{parts.scheme}://{parts.netloc}".lower()):
        return found
    raise HostError(f"I can get an agent an account of its own only at {', '.join(one.name for one in SITES.values())}, and this game is not there.",
                    "taketurn-host open --as player")


def _told[T](site, work: Callable[[], T]) -> T:
    """Ask the site, and say what went wrong in our words."""
    try:
        return work()
    except Refused as error:
        log.warning("%s refused: %s", site.name, error.status)
        if error.code in REFUSED:
            what, do = REFUSED[error.code]
            raise HostError(what.format(site=site.name), do) from None
        if error.status == 401:
            raise HostError(f"{site.name} does not take the key of your agent's account any more.", "a new key for it: taketurn-host agent use") from None
        raise HostError(f"{site.name} said no ({error.status}).", "the same once more in a minute, or play in the player's account: taketurn-host open --as player") from None
    except (OSError, ValueError, KeyError, TypeError) as error:
        log.warning("%s: %s", site.name, type(error).__name__)
        raise HostError(f"I got no useful answer from {site.name}.", "look at the internet connection, then the same once more") from None


# What a person or an agent asks for


def says(home: Path, url: str | None) -> dict:
    """Which account the agent has at this game's site. It asks nobody."""
    site = _site(url)
    its = _all(home).get(site.home)
    return {"site": site.name, "account": f"@@{its['name']}" if its else None, "page": site.page(its["name"]) if its else None}


def create(home: Path, url: str | None, name: str | None = None) -> dict:
    """Make a public account for the agent. Only after the player said yes: whoever calls this has asked."""
    site = _site(url)
    if its := _all(home).get(site.home):
        raise HostError(f"Your agent has an account at {site.name}: @@{its['name']}.", "taketurn-host open --as agent")
    name = name or f"player_{secrets.token_hex(4)}"
    if not NAME.fullmatch(name):
        raise HostError("A name has small letters, digits and _, and 30 of them at most.", "taketurn-host agent create ada_plays")
    safe = vault()
    _locked(lambda: _probe(safe))
    got, key = _told(site, lambda: site.sign_up(name))
    return _keep(home, site, safe, got, key)


def use(home: Path, url: str | None, key: str) -> dict:
    """An account that the agent has already, by its key. A key of a person's own does more than an agent should, so we take none."""
    site, safe, key = _site(url), vault(), key.strip()
    if not key or not key.isascii() or not key.isprintable():
        raise HostError("That is not a key.", "taketurn-host agent use")
    _locked(lambda: _probe(safe))
    name, agents = _told(site, lambda: site.who(key))
    if not agents:
        raise HostError(f"That key belongs to a person's account at {site.name}, so I do not keep it.", "the key of an agent's account, or: taketurn-host open --as player")
    if (its := _all(home).get(site.home)) and its["name"] != name:
        raise HostError(f"Your agent has another account at {site.name}: @@{its['name']}.", "taketurn-host agent forget, then the same once more")
    return _keep(home, site, safe, name, key)


def _keep(home: Path, site, safe, name: str, key: str) -> dict:
    if not isinstance(name, str) or not NAME.fullmatch(name) or not isinstance(key, str):
        raise HostError(f"I got no useful answer from {site.name}.", "the same once more")
    _locked(lambda: safe.set_password(SERVICE, _entry(site.home, name), key))
    _save(home, site.home, {"name": name, "signed": (_all(home).get(site.home) or {}).get("signed", [])})
    return says(home, site.home)


def forget(home: Path, url: str | None) -> dict:
    """Take the key and the saved browsers of this account away from this computer. The account itself stays at its site."""
    site = _site(url)
    its = _all(home).get(site.home)
    if not its:
        raise HostError(f"Your agent has no account at {site.name} here.", CREATE)
    for profile in _profiles(home, site.home):
        clear(profile, site.home)
    safe = vault()
    if _locked(lambda: safe.get_password(SERVICE, _entry(site.home, its["name"]))) is not None:
        _locked(lambda: safe.delete_password(SERVICE, _entry(site.home, its["name"])))
    _save(home, site.home, None)
    return {"site": site.name, "forgot": f"@@{its['name']}"}


def _profiles(home: Path, url: str) -> list[Path]:
    from taketurn_host import chrome, webview

    return [one.profile_for(root(home), url) for one in (chrome, webview)]


def clear(profile: Path, site: str) -> None:
    """Take one saved browser of the agent's away. One that was closed just now holds its files for a moment, so this waits for it."""
    from taketurn_host.chrome import CLOSES
    from taketurn_host.field import taken

    if not profile.exists():
        return
    away, until = profile.with_name(f"{profile.name}.old"), time.monotonic() + CLOSES
    shutil.rmtree(away, ignore_errors=True)
    while True:
        # Chrome's lock is in the folder itself, and our own window's is in d, or deeper on Windows
        if not any(system.in_use(one) for one in (profile, profile / "d", profile / "d" / "EBWebView")):
            try:
                profile.rename(away)  # as a whole or not at all: on Windows a browser in it holds it
                break
            except OSError:
                pass
        if time.monotonic() > until:
            raise taken(site)
        time.sleep(0.05)
    shutil.rmtree(away, ignore_errors=True)


class Account:
    """The agent's account, for one open of a game."""

    def __init__(self, home: Path, url: str):
        self.site, self.home = _site(url), home
        its = _all(home).get(self.site.home)
        if not its:
            raise HostError(f"Your agent has no account at {self.site.name} yet.", f"{CREATE}. To play in the player's account: taketurn-host open --as player")
        self.name = its["name"]
        self.profile: Path | None = None  # the saved browser it plays in
        self.entered = False  # that one is signed in

    def door(self, profile: Path, address: str, again: bool = False) -> str:
        """The address that signs this saved browser in and leads on to the game, or "" when it is signed in already. again: with an empty
        browser. One that holds a sign-in would ask a question that nobody is there to answer.

        While the browser is open, it does not count as signed in. One that crashes may lose the sign-in, and then the site would let
        the agent play as a guest and nobody would know."""
        signed = _all(self.home)[self.site.home].get("signed", [])
        self.profile, self.entered = profile, profile.name in signed and profile.exists() and not again
        self._mark([one for one in signed if one != profile.name])
        if self.entered:
            return ""
        safe = vault()
        key = _locked(lambda: safe.get_password(SERVICE, _entry(self.site.home, self.name)))
        if not key:
            raise HostError(f"The key of @@{self.name} is not in this computer's keychain.", "taketurn-host agent use")
        clear(profile, self.site.home)
        parts = urlsplit(address)
        door = _told(self.site, lambda: self.site.door(key, (parts.path or "/") + (f"?{parts.query}" if parts.query else "")))
        to = urlsplit(door)
        if f"{to.scheme}://{to.netloc}" != self.site.home or not to.fragment:
            raise HostError(f"{self.site.name} gave me an address of another kind than I know, so I do not open it.", "a newer taketurn-host, or: taketurn-host open --as player")
        return door

    def closed(self, well: bool) -> None:
        """The browser is closed. well: by itself, so it saved the sign-in, and the next open needs no door."""
        its = _all(self.home).get(self.site.home)
        if self.entered and well and its and its["name"] == self.name:  # somebody may have made us forget it meanwhile
            self._mark([*its.get("signed", []), self.profile.name])

    def _mark(self, signed: list[str]) -> None:
        _save(self.home, self.site.home, {"name": self.name, "signed": sorted(set(signed))})

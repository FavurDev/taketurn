"""How the host reads one part of a game's package. Every part is a stranger's, so each value is checked before it goes anywhere."""

import json
import re
import unicodedata

PATH = re.compile(r"[A-Za-z0-9_$-]{1,40}(\.[A-Za-z0-9_$-]{1,40}){0,9}")  # in the game's state, such as player.health
TESTS = ("is", "above", "below")


class BadPackage(ValueError):
    """What is wrong with a package, in words for the game's maker."""


def text(value, most: int, what: str, lines: bool = False) -> str:
    """A text from a package, safe to show: no control letters and nothing that turns the writing direction."""
    if not isinstance(value, str) or not value.strip():
        raise BadPackage(f"{what} must be a text")
    kept = clean(value, lines)
    if len(kept) > most:
        raise BadPackage(f"{what} has {len(kept)} letters, and {most} is the most")
    return kept


def clean(value: str, lines: bool = False) -> str:
    kept = "".join(one for one in value.replace("\r\n", "\n") if one == "\n" and lines or unicodedata.category(one) not in ("Cc", "Cf", "Co", "Cs"))
    return kept.strip() if lines else " ".join(kept.split())


def written(files: dict, path, most: int, what: str) -> str:
    """A text file of the ZIP."""
    if not isinstance(path, str) or path not in files:
        raise BadPackage(f"{what} names {json.dumps(path)[:80]}, and there is no such file")
    try:
        return text(files[path].decode("utf-8-sig"), most, path, lines=True)
    except UnicodeDecodeError:
        raise BadPackage(f"{path} is not UTF-8 text") from None


def group(value, what: str, known: tuple) -> dict:
    """An object with these fields and no others: a name that is typed wrong should not pass in silence."""
    if not isinstance(value, dict):
        raise BadPackage(f"{what} must be an object")
    if extra := [key for key in value if key not in known]:
        raise BadPackage(f"{what} has no {extra[0][:40]}. It takes: {', '.join(known)}")
    return value


def several(value, most: int, what: str) -> list:
    if not isinstance(value, list) or len(value) > most:
        raise BadPackage(f"{what} must be a list of {most} at most")
    return value


def one_of(value, names, what: str):
    if value not in names:
        raise BadPackage(f"{what} must be one of: {', '.join(map(str, names))}")
    return value


def number(value, what: str, least: float = -1e9, most: float = 1e9) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not least <= value <= most:
        raise BadPackage(f"{what} must be a number from {least:g} to {most:g}")
    return value


def path(value, what: str) -> str:
    if not isinstance(value, str) or not PATH.fullmatch(value):
        raise BadPackage(f"{what} must name a value of the state, such as player.health")
    return value


def test(value, what: str) -> dict:
    """{"path": "phase", "is": "plan"}: one question about the state. is takes one value or a list of them."""
    group(value, what, ("path", *TESTS))
    asks = [key for key in TESTS if key in value]
    if len(asks) != 1:
        raise BadPackage(f"{what} must have a path and one of: {', '.join(TESTS)}")
    (how,), given = asks, value[asks[0]]
    if how == "is":
        its = given if isinstance(given, list) else [given]
        if not its or len(its) > 12 or any(not isinstance(one, str | int | float | bool | None) or len(str(one)) > 80 for one in its):
            raise BadPackage(f"{what}.is must be a value, or a list of 12 at most")
        given = its
    else:
        number(given, f"{what}.{how}")
    return {"path": path(value.get("path"), f"{what}.path"), how: given}


# Reading the state


def at(state, where: str):
    """The value there, or None. A list has numbers for names."""
    for name in where.split("."):
        if isinstance(state, list):
            state = state[int(name)] if name.isdecimal() and int(name) < len(state) else None
        else:
            state = state.get(name) if isinstance(state, dict) else None
    return state


def size(value) -> float | None:
    """What a value counts: a number, or how many are in a list."""
    if isinstance(value, bool):
        return None
    return value if isinstance(value, int | float) else len(value) if isinstance(value, list | dict) else None


def holds(asked: dict, state: dict) -> bool:
    now = at(state, asked["path"])
    if "is" in asked:
        return any(now == one and isinstance(now, bool) == isinstance(one, bool) for one in asked["is"])
    if (now := size(now)) is None:
        return False
    return now > asked["above"] if "above" in asked else now < asked["below"]

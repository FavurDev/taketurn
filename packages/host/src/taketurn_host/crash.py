"""Where a crash is in the game's own source.

A page knows only the file that its server sent. TypeScript lost its types there, so every line below moved. The server
sends a map with it (a source map, in base 64 numbers), and this reads the one place we need.
"""

import base64
import json
import re
import urllib.error
import urllib.request
from pathlib import PurePosixPath
from urllib.parse import unquote, urljoin, urlsplit

WEB = urllib.request.build_opener(urllib.request.ProxyHandler({}))
MOST = 30_000_000  # bytes. A larger file is not read
PLACE = re.compile(r"(https?://.+):(\d+):(\d+)")
MAP = re.compile(r"//[#@] sourceMappingURL=(\S+)")
DIGITS = {letter: n for n, letter in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/")}


def told(crash: dict, origin: str) -> dict:
    """The crash with the line of the source, when we can find it. Only files of the game's own server are read."""
    crash, at = {key: value for key, value in crash.items() if key != "at"}, PLACE.fullmatch(str(crash.get("at") or ""))
    try:
        if at and (found := source_of(at[1], int(at[2]), int(at[3]), origin)):
            crash["where"] = found
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        pass  # the served line is still a line to go by
    return crash


def source_of(url: str, line: int, column: int, origin: str) -> str | None:
    if not (links := MAP.findall(_get(url, origin))):
        return None
    if links[-1].startswith("data:"):
        text = base64.b64decode(links[-1].partition(",")[2]).decode()
    else:
        text = _get(urljoin(url, links[-1]), origin)
    found = json.loads(text)
    if not (place := look_up(found["mappings"], line, column)):
        return None
    return f"{PurePosixPath(unquote(urlsplit(found['sources'][place[0]]).path)).name}:{place[1]}"


def look_up(mappings: str, line: int, column: int) -> tuple[int, int] | None:
    """Which source and which line of it. Lines count from 1, and the columns of a page do too."""
    source = row = 0
    for number, group in enumerate(mappings.split(";"), 1):
        at, best = 0, None
        for piece in group.split(",") if group else ():
            values = _numbers(piece)
            at += values[0]
            if len(values) >= 4:
                source, row = source + values[1], row + values[2]
                if best is None or at <= column - 1:
                    best = source, row + 1
        if number == line:
            return best
    return None


def _numbers(piece: str) -> list[int]:
    """Base 64 numbers: 5 bits a letter, the lowest first. The lowest bit of all is the sign."""
    found, value, shift = [], 0, 0
    for letter in piece:
        bits = DIGITS[letter]
        value |= (bits & 31) << shift
        shift += 5
        if not bits & 32:
            found.append(-(value >> 1) if value & 1 else value >> 1)
            value = shift = 0
    return found


def _get(url: str, origin: str) -> str:
    parts = urlsplit(url)
    if f"{parts.scheme}://{parts.netloc}" != origin:
        raise ValueError("another server's file")
    with WEB.open(url, timeout=1) as answer:
        return answer.read(MOST).decode("utf-8", "replace")

"""The program that shows a game in a window of our own, and the two pipes to it.

It is a small program beside this one (packages/host/native), because the system's web view wants a window loop of its own, and because
a page that breaks its browser must not take the host with it. It holds no port. When either side goes away, the pipes close and the other
one ends too.
"""

import json
import logging
import struct
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

from taketurn_host.pipe import Gone, Refused
from taketurn_host.system import WINDOWS

log = logging.getLogger("taketurn_host")
VERSION = 1
MOST = 8 * 1024 * 1024  # bytes, one message to the window
HEARS = 128 * 1024 * 1024  # and one from it, which may be a picture
SECONDS = 10


class Helper:
    """hear(event, said) gets each event, on the thread that reads. It may send, and it must not ask."""

    def __init__(self, program: Path, out: Path, hear: Callable[[str, dict], None], gone: Callable[[], None]):
        self.hear, self.gone = hear, gone
        self.id, self.waiting, self.lock, self.closed = 0, {}, threading.Lock(), False
        self.typing: set[Callable] = set()  # those who wait for what goes into the game's page
        how = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS else {"start_new_session": True}
        with out.open("ab") as file:
            self.program = subprocess.Popen([str(program)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=file, bufsize=0, **how)
        threading.Thread(target=self._read, daemon=True, name="helper").start()

    def send(self, do: str, then: Callable[[dict | None], None] | None = None, **more) -> int:
        """Say one thing to the window. then gets the answer, or None when there is none."""
        with self.lock:
            if self.closed:
                raise Gone
            self.id += 1
            this = self.id
            data = json.dumps({"id": this, "do": do, **more}, ensure_ascii=False).encode("utf-8", "replace")
            if len(data) > MOST:
                raise Refused("too long")
            if then:
                self.waiting[this] = then
            whole = memoryview(struct.pack("<I", len(data)) + data)
            try:
                while whole:
                    whole = whole[self.program.stdin.write(whole):]
            except (OSError, ValueError):
                self.waiting.pop(this, None)
                raise Gone from None
            return this

    def ask(self, do: str, seconds: float = SECONDS, typing: bool = False, **more) -> dict:
        """typing: it is for the game's page, so give_up ends the wait."""
        found, there = [], threading.Event()

        def then(said):
            found.append(said)
            there.set()

        if typing:
            self.typing.add(then)
        try:
            this = self.send(do, then, **more)
            there.wait(seconds)
        finally:
            self.typing.discard(then)
        self.waiting.pop(this, None)
        if not found:
            raise TimeoutError(do)
        if found[0] is None:
            raise Gone
        if "error" in found[0]:
            raise Refused(str(found[0]["error"])[:200])
        return found[0]

    def give_up(self) -> None:
        """The game's page went away. A browser never answers for a frame that is gone, so who typed into it waits no longer."""
        for then in list(self.typing):
            then(None)

    def close(self) -> None:
        """Let go of the window. It closes its browser, as when a person closes it, and then ends."""
        with self.lock:
            if self.closed:
                return
            self.closed = True
            try:
                self.program.stdin.close()
            except OSError:  # it ended before us
                pass

    def _fill(self, size: int) -> bytes:
        kept = b""
        while len(kept) < size:
            try:
                data = self.program.stdout.read(size - len(kept))
            except (OSError, ValueError):
                data = b""
            if not data:
                return b""
            kept += data
        return kept

    def _read(self) -> None:
        while head := self._fill(4):
            size = struct.unpack("<I", head)[0]
            if not 0 < size <= HEARS or not (data := self._fill(size)):
                break
            self._take(data)
        self.close()
        self.program.stdout.close()
        for then in [self.waiting.pop(one) for one in list(self.waiting)]:
            then(None)
        self.gone()

    def _take(self, data: bytes) -> None:
        try:
            said = json.loads(data)
            if "id" in said:
                if then := self.waiting.pop(said["id"], None):
                    then(said)
            else:
                self.hear(said["event"], said)
        except Gone:
            pass
        except Exception:  # one odd message must not end all the others
            log.exception("helper")

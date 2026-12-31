"""Chrome's DevTools over a pipe that only this process holds.

The usual way opens a port, and any program on the computer can use a port to steer a browser where somebody is signed in. Two pipes
have no address, so nobody else can reach them. When we are gone they close, and Chrome closes its window with them.
"""

import json
import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from taketurn_host.system import WINDOWS

log = logging.getLogger("taketurn_host")
MOST = 32 * 1024 * 1024  # bytes, one message of Chrome's. A page can print a line of any size, and we skip what is longer

# Chrome reads from 3 and writes to 4 there. This takes our two ends to those numbers, and then becomes Chrome
BECOME = """import fcntl, os, sys
ends = [fcntl.fcntl(int(one), fcntl.F_DUPFD, 10) for one in sys.argv[1:3]]
os.dup2(ends[0], 3), os.dup2(ends[1], 4)
os.execv(sys.argv[3], sys.argv[3:])"""


class Gone(Exception):
    """Chrome, or the page that we asked, is not there any more."""


class Refused(Exception):
    """Chrome answered with an error."""


class DevTools:
    """hear(method, params, session) gets each event, on the thread that reads. It may send, and it must not ask."""

    def __init__(self, command: list[str], out: Path, hear: Callable[[str, dict, str | None], None], gone: Callable[[], None]):
        self.hear, self.gone = hear, gone
        self.id, self.waiting, self.lock, self.closed = 0, {}, threading.Lock(), False
        self.typing: set[Callable] = set()  # those who wait for what goes into the game's page
        self.program = self._start(command, out)
        threading.Thread(target=self._read, daemon=True, name="devtools").start()

    def _start(self, command: list[str], out: Path) -> subprocess.Popen:
        theirs_in, self.to = os.pipe()
        self.back, theirs_out = os.pipe()
        command = [command[0], "--remote-debugging-pipe", *command[1:]]
        try:
            with out.open("ab") as file:
                if WINDOWS:
                    import msvcrt

                    ends = [msvcrt.get_osfhandle(one) for one in (theirs_in, theirs_out)]
                    for one in ends:
                        os.set_handle_inheritable(one, True)
                    # Only Chrome gets the two: a program that starts in the same moment does not
                    how = {"startupinfo": subprocess.STARTUPINFO(lpAttributeList={"handle_list": ends}),
                           "creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
                    command.insert(2, "--remote-debugging-io-pipes={},{}".format(*ends))
                else:
                    how = {"pass_fds": (theirs_in, theirs_out), "start_new_session": True}
                    command = [sys.executable, "-c", BECOME, str(theirs_in), str(theirs_out), *command]
                return subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=file, stderr=file, **how)
        except BaseException:
            os.close(self.to), os.close(self.back)
            raise
        finally:
            os.close(theirs_in), os.close(theirs_out)

    def send(self, method: str, session: str | None = None, then: Callable[[dict | None], None] | None = None, **params) -> int:
        """Say one thing to Chrome. then gets the answer, or None when there is none."""
        with self.lock:
            if self.closed:
                raise Gone
            self.id += 1
            this = self.id
            if then:
                self.waiting[this] = then
            whole = json.dumps({"id": this, "method": method, "params": params, **({"sessionId": session} if session else {})}).encode() + b"\0"
            try:
                while whole:
                    whole = whole[os.write(self.to, whole):]
            except OSError:
                self.waiting.pop(this, None)
                raise Gone from None
            return this

    def ask(self, method: str, session: str | None = None, seconds: float = 10, typing: bool = False, **params) -> dict:
        """typing: it is for the game's page, so give_up ends the wait."""
        found, there = [], threading.Event()

        def then(said):
            found.append(said)
            there.set()

        if typing:
            self.typing.add(then)
        try:
            this = self.send(method, session, then, **params)
            there.wait(seconds)
        finally:
            self.typing.discard(then)
        self.waiting.pop(this, None)
        if not found:
            raise TimeoutError(method)
        if found[0] is None:
            raise Gone
        if "error" in found[0]:
            raise Refused(str(found[0]["error"].get("message"))[:200])
        return found[0]["result"]

    def give_up(self) -> None:
        """The game's page went away. Chrome never answers for a frame that is gone, so who typed into it waits no longer."""
        for then in list(self.typing):
            then(None)

    def close(self) -> None:
        """Let go of Chrome. It closes by itself then."""
        with self.lock:
            if self.closed:
                return
            self.closed = True
            os.close(self.to)  # the other end is closed by the thread that reads it

    def _read(self) -> None:
        kept, size, skip = [], 0, False
        while True:
            try:
                data = os.read(self.back, 1 << 20)
            except OSError:
                data = b""
            if not data:
                break
            *whole, rest = data.split(b"\0")
            for one in whole:
                if not skip and size + len(one) <= MOST:
                    self._take(b"".join([*kept, one]))
                kept, size, skip = [], 0, False
            size += len(rest)
            skip = skip or size > MOST
            kept = [] if skip else [*kept, rest] if len(kept) < 64 else [b"".join(kept), rest]
        self.close()
        os.close(self.back)
        for then in [self.waiting.pop(one) for one in list(self.waiting)]:
            then(None)
        self.gone()

    def _take(self, text: bytes) -> None:
        try:
            said = json.loads(text)
            if "id" in said:
                if then := self.waiting.pop(said["id"], None):
                    then(said)
            else:
                self.hear(said["method"], said["params"], said.get("sessionId"))
        except Gone:
            pass
        except Exception:  # one odd message must not end all the others
            log.exception("devtools")

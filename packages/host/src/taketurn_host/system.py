"""The parts that differ from one system to the next."""

import logging
import os
import shutil
import signal
import socket
import socketserver
import subprocess
import sys
from collections.abc import Callable
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path

log = logging.getLogger("taketurn_host")

ENDED = 10  # seconds. A program that we ended by force is gone by then, also on a busy PC
WINDOWS = sys.platform == "win32"
MAC = sys.platform == "darwin"
OWN = MAC  # the library knows no window here. So web games are played in TakeTurn's own one, which shows itself and takes the keys


def name() -> str:
    """This system, as browsers.QUALIFIED names it. X11 and Wayland are two: windows, focus and pictures differ there."""
    if WINDOWS:
        return "windows"
    if MAC:
        return "macos"
    return "wayland" if os.environ.get("WAYLAND_DISPLAY") else "x11"


def data_folder() -> Path:
    """The host's own folder. TAKETURN_HOST_DATA moves it. A host on a port that is not one of the usual ten is a second host beside
    the first, so it has a folder of its own in there."""
    if moved := os.environ.get("TAKETURN_HOST_DATA"):
        return Path(moved)
    if WINDOWS:
        home = Path(os.environ["LOCALAPPDATA"]) / "taketurn-host"
    elif MAC:
        home = Path.home() / "Library" / "Application Support" / "taketurn-host"
    else:
        home = Path.home() / ".local" / "share" / "taketurn-host"
    port = given_port()
    return home / f"port-{port}" if port and not 47800 <= port <= 47809 else home


def in_other_apps(home: Path) -> dict[str, Path]:
    """The same folder as the desktop apps of agents see it, by the app's name. Windows gives an app from its store, such as Codex or
    Claude, a private copy of what it writes to %LOCALAPPDATA%. So a host that was started in one is not in our folder."""
    local = Path(os.environ.get("LOCALAPPDATA") or "nowhere")
    if not WINDOWS or not home.is_relative_to(local):
        return {}
    return {app.name.partition("_")[0]: app / "LocalCache" / "Local" / home.relative_to(local) for app in local.glob("Packages/*")}


def given_port() -> int | None:
    """TAKETURN_PORT: the one port that this host listens on, and that a game asks."""
    from taketurn_host.project import HostError

    text = os.environ.get("TAKETURN_PORT")
    if not text:
        return None
    if not text.isdecimal() or not 1024 <= int(text) <= 65535:
        raise HostError(f"TAKETURN_PORT is {text}, and a port is a number from 1024 to 65535.", "TAKETURN_PORT=47900, for a second host")
    return int(text)


class LocalServer(ThreadingHTTPServer):
    """Serves files to this computer only. Python's own one first asks the network for the name of 127.0.0.1, which nobody needs here.
    On a Mac that took more than 30 s, and until then no page came."""

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def find_chrome() -> str | None:
    if WINDOWS:
        import winreg

        key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                path = winreg.QueryValue(root, key)
            except OSError:
                continue
            if Path(path).is_file():
                return path
        return None
    if MAC:
        inside = "Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        return next((str(p) for p in (Path("/") / inside, Path.home() / inside) if p.is_file()), None)
    return shutil.which("google-chrome") or shutil.which("google-chrome-stable")


def in_use(profile: Path) -> bool:
    """A Chrome has this saved browser open now, whoever started it. Two cannot share one."""
    if WINDOWS:
        try:
            (profile / "lockfile").open("rb").close()  # Chrome holds it for itself alone, and takes it away at the end
        except PermissionError:
            return True
        except OSError:
            pass
        return False
    try:
        where, _, pid = os.readlink(profile / "SingletonLock").rpartition("-")
        if where == socket.gethostname():
            os.kill(int(pid), 0)
        return True
    except PermissionError:  # it runs, and belongs to another user
        return True
    except (OSError, ValueError):  # none, or left behind by one that crashed
        return False


def program_name(pid: int) -> str:
    """The file name of a running program, in lower case. Empty when it cannot be read.

    The library's window list leaves the program's name out on Windows, so the host looks it up.
    """
    if not WINDOWS:
        try:
            return Path(os.readlink(f"/proc/{pid}/exe")).name.lower()  # Linux: ps cuts a long name short
        except OSError:
            pass
        found = subprocess.run(["ps", "-p", str(pid), "-o", "comm="], capture_output=True, text=True)
        return Path(found.stdout.strip()).name.lower()
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    query_only = 0x1000
    handle = kernel.OpenProcess(query_only, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        text = ctypes.create_unicode_buffer(size.value)
        done = kernel.QueryFullProcessImageNameW(handle, 0, text, ctypes.byref(size))
        return Path(text.value).name.lower() if done else ""
    finally:
        kernel.CloseHandle(handle)


def in_front(handle: str) -> bool:
    """True when this window gets the keyboard now. It only looks. It never moves a window. Windows and X11."""
    if WINDOWS:
        import ctypes
        from ctypes import wintypes

        user = ctypes.WinDLL("user32")
        user.GetForegroundWindow.restype = user.GetAncestor.restype = wintypes.HWND
        user.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        top_window = 2
        front = user.GetForegroundWindow()
        return bool(front) and user.GetAncestor(front, top_window) == user.GetAncestor(int(handle), top_window)
    import ctypes

    from taketurn.window.adapters.linux_x11 import _load_x11

    x11 = _load_x11()
    display = x11.XOpenDisplay(None)
    if not display:
        return False
    try:
        window, back = ctypes.c_ulong(0), ctypes.c_int(0)
        x11.XGetInputFocus(display, ctypes.byref(window), ctypes.byref(back))
        return window.value == int(handle, 0)
    finally:
        x11.XCloseDisplay(display)


def focus_in(handle: int) -> bool:
    """The keyboard goes to this part of the window in front. Windows only: elsewhere a part of our window is no window."""
    import ctypes
    from ctypes import wintypes

    class Info(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("flags", wintypes.DWORD),
                    *((name, wintypes.HWND) for name in ("active", "focus", "capture", "menu", "move", "caret")), ("box", wintypes.RECT)]

    user, info = _user(), Info(size=ctypes.sizeof(Info))
    return bool(user.GetGUIThreadInfo(0, ctypes.byref(info)) and info.focus and (
        info.focus == handle or user.IsChild(wintypes.HWND(handle), wintypes.HWND(info.focus))))


def size_of(handle: int) -> tuple[int, int]:
    """The inside of a window, or of a part of one, in real pixels. Windows only."""
    import ctypes
    from ctypes import wintypes

    box = wintypes.RECT()
    return (box.right, box.bottom) if _user().GetClientRect(wintypes.HWND(handle), ctypes.byref(box)) else (0, 0)


def owner_of(port: int) -> int:
    """The program at the other end of a connection to us from this local port, or 0."""
    if MAC:
        return _owner_on_mac(port)
    if not WINDOWS:
        return _owner_on_linux(port)
    import ctypes
    from ctypes import wintypes

    table, ipv4, connections = ctypes.WinDLL("iphlpapi").GetExtendedTcpTable, 2, 4
    size = wintypes.DWORD(0)
    table(None, ctypes.byref(size), False, ipv4, connections, 0)
    for _ in range(3):  # it may grow between the two calls
        rows = (wintypes.DWORD * (size.value // 4 + 6 * 64))()
        size.value = ctypes.sizeof(rows)
        if table(rows, ctypes.byref(size), False, ipv4, connections, 0) == 0:
            want = socket.htons(port)
            return next((rows[at + 5] for at in range(1, 1 + 6 * rows[0], 6) if rows[at + 2] & 0xFFFF == want and rows[at + 1] == 0x0100007F), 0)
    return 0


def _owner_on_linux(port: int) -> int:
    here, established = f"0100007F:{port:04X}", "01"
    try:
        rows = [row.split() for row in Path("/proc/net/tcp").read_text().splitlines()[1:]]
    except OSError:
        return 0
    sockets = {f"socket:[{row[9]}]" for row in rows if row[1] == here and row[3] == established}
    for program in Path("/proc").glob("[0-9]*") if sockets else ():
        try:
            if any(os.readlink(one) in sockets for one in (program / "fd").iterdir()):
                return int(program.name)
        except OSError:  # it ended, a file of it closed, or it belongs to somebody else
            continue
    return 0


def _owner_on_mac(port: int) -> int:
    """lsof is a part of macOS. Of each connection it says the program (p) and both ends (n)."""
    found = subprocess.run(["/usr/sbin/lsof", "-nP", f"-iTCP@127.0.0.1:{port}", "-sTCP:ESTABLISHED", "-Fpn"], capture_output=True, text=True).stdout
    pid = 0
    for line in found.splitlines():
        if line.startswith("p"):
            pid = int(line[1:])
        elif line.startswith(f"n127.0.0.1:{port}->"):
            return pid
    return 0


def front_title() -> str:
    """The title of the window in front. Empty when it has none, or when this system does not say."""
    if not WINDOWS:
        return ""
    import ctypes
    from ctypes import wintypes

    user, text = _user(), ctypes.create_unicode_buffer(200)
    user.GetForegroundWindow.restype = wintypes.HWND
    user.GetWindowTextW(wintypes.HWND(user.GetForegroundWindow()), text, 200)
    return text.value


def polite_adapter(surface: Callable[[str], object] = lambda handle: None):
    """The library's own window adapter, made safe beside a person who is using the computer.

    The library pulls a window to the front before each key. This one never does: a key goes down only when the
    game is in front already. It is put there once, before a run. And a key always comes up, even when the game went back or closed.

    surface: a window of our own, by its handle. It says whether keys go into the game there, and which part of a picture is the game's.
    """
    if OWN:
        from taketurn_host.own import Own

        return Own(surface)
    import taketurn.window.adapters as adapters
    from taketurn.errors import InputRejectedError

    class Polite(adapters.select_adapter()):
        def enumerate_windows(self, selector=None):
            """The library lists no window on a Wayland desktop, nor without a window manager. Our own one is an X window there too, and says itself what it is."""
            its = surface(selector.handle) if selector and selector.handle and not WINDOWS else None
            return its.listed() if its else super().enumerate_windows(selector)

        def focus_once(self, handle: str) -> bool:
            return in_front(handle) and (not (its := surface(handle)) or its.typing())

        def bring(self, handle: str) -> bool:
            if in_front(handle):
                return self.focus_once(handle)  # a player who reads our own bar goes on reading
            return super().focus_once(handle) and self.focus_once(handle)

        def capture_client_area(self, handle: str, *more, **how):
            its = surface(handle)
            page = its.sight() if its else 0
            seen = super().capture_client_area(its.view or handle if its else handle, *more, **how)
            return its.see(seen, page) if its else seen

        def send_key(self, handle: str, key: str = "", action=None, **more) -> None:
            if action is adapters.KeyAction.UP and WINDOWS and hasattr(self, "_send_key_input"):
                from taketurn.window.adapters.windows_types import _load_user32

                return self._send_key_input(_load_user32(), key, action)
            if action is not adapters.KeyAction.UP and not self.focus_once(handle):
                raise InputRejectedError(key_repr=key, reason="the game is not in front")
            return super().send_key(handle, key=key, action=action, **more)

    return Polite()


def see_real_pixels() -> None:
    """Tell Windows this program knows about display scaling. Without it the library's pictures are cut off."""
    if WINDOWS:
        import ctypes

        per_monitor_v2 = ctypes.c_void_p(-4)
        ctypes.windll.user32.SetProcessDpiAwarenessContext(per_monitor_v2)


def start(command: list[str] | str, log: Path, cwd: Path | None = None, leave: bool = False) -> subprocess.Popen:
    """Start a program that outlives the command that asked for it. Text is run by the system's shell.

    leave: out of the job of our shell too. On Windows an agent app may run each command in a job, and end every program in it with the
    command. A job that lets no program go refuses the start, and then the program starts in it, as it does without leave.
    """
    with log.open("ab") as out:
        begin = partial(subprocess.Popen, command, cwd=cwd, shell=isinstance(command, str), stdin=subprocess.DEVNULL, stdout=out, stderr=out)
        if not WINDOWS:
            return begin(start_new_session=True)
        apart = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        if leave:
            try:
                return begin(creationflags=apart | subprocess.CREATE_BREAKAWAY_FROM_JOB)
            except PermissionError:
                pass
        return begin(creationflags=apart)


def end(program: subprocess.Popen) -> None:
    """End a window of ours that has nothing to save. Nobody waits for it: a busy PC can take seconds to close one."""
    if WINDOWS:
        subprocess.Popen(["taskkill", "/PID", str(program.pid), "/T", "/F"], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        program.kill()


def ask_to_close(pid: int) -> None:
    """Close a program as a person does with the cross on its window. It may refuse, or ask to save first."""
    if WINDOWS:
        subprocess.run(["taskkill", "/PID", str(pid)], capture_output=True)
    else:
        os.kill(pid, signal.SIGTERM)


def stop(program: subprocess.Popen) -> bool:
    """Ask a program we started to close. If it does not, end it and all it started. False when it is still there after that: a busy PC can
    take long to end one. Nobody gets an error for it, because whoever stops a program has more to close."""
    if program.poll() is not None:
        return True
    if WINDOWS:
        # Without /T: Chrome's own helpers cannot be asked, and one refusal would keep Chrome open.
        asked = subprocess.run(["taskkill", "/PID", str(program.pid)], capture_output=True).returncode == 0
    else:
        os.killpg(program.pid, signal.SIGTERM)  # start() made it the head of its own group
        asked = True
    if asked:
        try:
            program.wait(8)  # Chrome takes up to 5 s to write its profile
            return True
        except subprocess.TimeoutExpired:
            pass
    if WINDOWS:
        subprocess.run(["taskkill", "/PID", str(program.pid), "/T", "/F"], capture_output=True)
    else:
        os.killpg(program.pid, signal.SIGKILL)
    try:
        program.wait(ENDED)
    except subprocess.TimeoutExpired:
        log.warning("program %s did not end in %s s, and I go on without it", program.pid, ENDED)
        return False
    return True


# The windows a recorder films. Windows only, as `record` is


def _user():
    import ctypes

    return ctypes.WinDLL("user32")


def inside(handle: str) -> tuple[int, int]:
    """The size of the page in a Chrome window, in real pixels."""
    import ctypes
    from ctypes import wintypes

    user, found = _user(), []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def look(child, _):
        name, box = ctypes.create_unicode_buffer(64), wintypes.RECT()
        user.GetClassNameW(wintypes.HWND(child), name, 64)
        if name.value == "Chrome_RenderWidgetHostHWND":
            user.GetClientRect(wintypes.HWND(child), ctypes.byref(box))
            found.append((box.right, box.bottom))
        return True

    user.EnumChildWindows(wintypes.HWND(int(handle)), look, 0)
    return max(found, default=(0, 0), key=lambda size: size[0] * size[1])


def place(handle: str) -> tuple[int, int, int, int]:
    import ctypes
    from ctypes import wintypes

    box = wintypes.RECT()
    _user().GetWindowRect(wintypes.HWND(int(handle)), ctypes.byref(box))
    return box.left, box.top, box.right - box.left, box.bottom - box.top


def put_back(handle: str, was: tuple[int, int, int, int]) -> None:
    from ctypes import wintypes

    _user().SetWindowPos(wintypes.HWND(int(handle)), None, *was, 0x14)  # its place in the pile stays, and no front


def plain_edges(handle: str, on: bool) -> None:
    """Square corners and no thin line around a window, while it is filmed. Older versions of Windows have neither."""
    import ctypes
    from ctypes import wintypes

    corners, border = 33, 34  # DWMWA_WINDOW_CORNER_PREFERENCE and DWMWA_BORDER_COLOR
    for what, value in ((corners, 1 if on else 0), (border, 0xFFFFFFFE if on else 0xFFFFFFFF)):
        value = wintypes.DWORD(value)
        ctypes.WinDLL("dwmapi").DwmSetWindowAttribute(wintypes.HWND(int(handle)), what, ctypes.byref(value), 4)


def fit(handle: str, wide: int, high: int, page: str = "") -> tuple[int, int]:
    """Make a window so big that its page has this size. On a small screen, the biggest of that shape it takes.
    page: the part of our own window that has the page. It takes any size, and the browser's part in it, at 150%, only some.
    Answers the size it has."""
    import time

    def its() -> tuple[int, int]:
        return size_of(int(page)) if page else inside(handle)

    for part in (1, 0.75, 0.5):
        want = round(wide * part), round(high * part)
        until = time.monotonic() + 3
        while (have := its()) != want and time.monotonic() < until:
            x, y, w, h = place(handle)
            put_back(handle, (x, y, w + want[0] - have[0], h + want[1] - have[1]))
            time.sleep(0.25)
        if have == want:
            break
    return its()


def window_of(pid: int, title: str) -> str:
    """The window of a program we just started."""
    import time

    from taketurn_host.project import HostError

    until = time.monotonic() + 15
    while time.monotonic() < until:
        for one in polite_adapter().enumerate_windows():
            if one.process_id == pid and one.title == title and inside(one.handle)[0]:
                return one.handle
        time.sleep(0.1)
    raise HostError(f"The window {title} did not open.", "taketurn-host record, once more")

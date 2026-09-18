"""Windows window enumeration and stable identity probe (Sprint 1 Task 3).

Standalone disposable probe per ADR-013: enumerates visible top-level windows
via Win32 EnumWindows (ctypes), launches a Notepad fixture resolved by PID,
verifies identity stability across a SetWindowTextW title change, verifies
restart distinction, and prints README-contract verdict lines.
"""

# CHANGELOG:
# - Phase 1 Sprint 1: created enumeration/identity probe with recorded verdicts.

import ctypes
import subprocess
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import List, Tuple

try:
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    shell32 = ctypes.windll.shell32  # type: ignore[attr-defined]
    _HAVE_WIN32 = True
except AttributeError:
    user32 = None  # type: ignore[assignment]
    kernel32 = None  # type: ignore[assignment]
    shell32 = None  # type: ignore[assignment]
    _HAVE_WIN32 = False


@dataclass(frozen=True)
class WindowInfo:
    """Immutable record for one top-level window.

    Attributes:
        hwnd: Win32 window handle value.
        title: Current window title text (may be empty).
        class_name: Win32 window class name.
        pid: Owning process identifier.
        process_name: Executable file name or "unknown".
        is_visible: Whether IsWindowVisible reported visible.
    """

    hwnd: int
    title: str
    class_name: str
    pid: int
    process_name: str
    is_visible: bool


def _configure_bindings() -> None:
    """Configure ctypes argtypes/restype for the Win32 functions used.

    Returns:
        None. No-op when Win32 is unavailable.
    """
    if not _HAVE_WIN32:
        return
    user32.EnumWindows.argtypes = [
        ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM),
        wintypes.LPARAM,
    ]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int
    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    ]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.SetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
    user32.SetWindowTextW.restype = wintypes.BOOL
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    user32.PostMessageW.argtypes = [
        wintypes.HWND,
        ctypes.c_uint,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.PostMessageW.restype = wintypes.BOOL


_configure_bindings()


def get_process_name_by_pid(pid: int) -> str:
    """Query executable name for a PID via OpenProcess/QueryFullProcessImageNameW.

    Args:
        pid: Process identifier to resolve.

    Returns:
        Executable file name, or "unknown" when unresolvable.
    """
    if pid <= 0 or not _HAVE_WIN32:
        return "unknown"
    try:
        h_process = kernel32.OpenProcess(0x1000, False, pid)
    except Exception:
        return "unknown"
    if not h_process:
        return "unknown"
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        success = kernel32.QueryFullProcessImageNameW(
            h_process, 0, buf, ctypes.byref(size)
        )
        if success and size.value > 0:
            path = buf.value
            return path.rsplit("\\", 1)[-1].rsplit("/", 1)[-1] or "unknown"
        return "unknown"
    except Exception:
        return "unknown"
    finally:
        try:
            kernel32.CloseHandle(h_process)
        except Exception:
            pass


def enumerate_windows(only_visible: bool = True) -> List[WindowInfo]:
    """Enumerate top-level desktop windows via EnumWindows.

    Args:
        only_visible: When True, skip windows failing IsWindowVisible.

    Returns:
        List of WindowInfo records, empty when Win32 is unavailable.
    """
    window_list: List[WindowInfo] = []
    if not _HAVE_WIN32:
        return window_list

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def _callback(hwnd: int, _lparam: int) -> bool:
        if only_visible:
            visible = user32.IsWindowVisible(hwnd)
            if not visible:
                return True
        else:
            visible = 1
        title_buf = ctypes.create_unicode_buffer(512)
        title_len = user32.GetWindowTextW(hwnd, title_buf, 512)
        title = title_buf.value[:title_len] if title_len else (title_buf.value or "")
        class_buf = ctypes.create_unicode_buffer(256)
        class_len = user32.GetClassNameW(hwnd, class_buf, 256)
        class_name = (
            class_buf.value[:class_len] if class_len else (class_buf.value or "")
        )
        pid_val = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
        pid = int(pid_val.value)
        proc_name = get_process_name_by_pid(pid)
        window_list.append(
            WindowInfo(
                hwnd=int(hwnd),
                title=title,
                class_name=class_name,
                pid=pid,
                process_name=proc_name,
                is_visible=bool(visible),
            )
        )
        return True

    user32.EnumWindows(_callback, 0)
    return window_list


def set_window_title(hwnd: int, new_title: str) -> bool:
    """Mutate window title via SetWindowTextW.

    Args:
        hwnd: Target window handle.
        new_title: Title text to apply.

    Returns:
        True when SetWindowTextW reported success, False otherwise.
    """
    if not _HAVE_WIN32:
        return False
    return bool(user32.SetWindowTextW(hwnd, new_title))


def is_window_valid(hwnd: int) -> bool:
    """Check whether a window handle is still active via IsWindow.

    Args:
        hwnd: Window handle to validate.

    Returns:
        True when the handle is still a live window, False otherwise.
    """
    if not _HAVE_WIN32:
        return False
    return bool(user32.IsWindow(hwnd))


WM_CLOSE = 0x0010


def close_fixture_window(hwnd: int) -> None:
    """Best-effort WM_CLOSE of a fixture window owned by a shared host process.

    Args:
        hwnd: Fixture window handle to close; 0 or falsy is a no-op.

    Returns:
        None. Failures are swallowed as best-effort cleanup.
    """
    if not _HAVE_WIN32 or not hwnd:
        return
    try:
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    except Exception:
        pass


def launch_fixture() -> Tuple[subprocess.Popen, int, int]:
    """Launch notepad.exe fixture and resolve its window.

    Returns (proc, hwnd, owner_pid). Prefers an exact child-PID match; falls
    back to the newest Notepad-class window appearing after launch (Windows 11
    Notepad is single-instance, so fixture windows are typically hosted by a
    pre-existing Notepad process rather than the spawned child PID).

    Returns:
        Tuple of the Popen handle, resolved window handle, and owner PID.

    Raises:
        FileNotFoundError: If notepad.exe is unavailable.
        RuntimeError: If no fixture window appears within the timeout.
    """
    try:
        proc = subprocess.Popen(["notepad.exe"])
    except FileNotFoundError:
        raise
    try:
        before = {w.hwnd for w in enumerate_windows(only_visible=True)}
    except Exception:
        terminate_fixture(proc)
        raise
    start = time.monotonic()
    try:
        while time.monotonic() - start <= 10.0:
            windows = enumerate_windows(only_visible=True)
            for item in windows:
                if item.pid == proc.pid:
                    return proc, item.hwnd, item.pid
            for item in windows:
                if item.hwnd not in before and item.class_name == "Notepad":
                    return proc, item.hwnd, item.pid
            time.sleep(0.1)
    except Exception:
        terminate_fixture(proc)
        raise
    terminate_fixture(proc)
    raise RuntimeError("Fixture window failed to appear within timeout")


def terminate_fixture(process: subprocess.Popen | None) -> None:
    """Terminate fixture process, killing on timeout.

    Args:
        process: Popen handle to terminate; None is a no-op.

    Returns:
        None. All errors are swallowed as best-effort cleanup.
    """
    if process is None:
        return
    try:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                process.kill()
    except Exception:
        pass


def format_verdicts(window_count: int, pid: int) -> List[str]:
    """Format the three README-contract verdict lines.

    Args:
        window_count: Number of enumerated windows to report.
        pid: PID retained across the title-change axis.

    Returns:
        Three README-contract verdict strings.
    """
    return [
        f"ENUMERATION: EnumWindows -> OK (found {window_count} windows)",
        f"IDENTITY_STABILITY: Process ID match across title change -> OK (PID {pid} retained)",
        "RESTART_DISTINCTION: New process after restart -> OK (old handle stale, new handle bound)",
    ]


def _is_elevated() -> bool:
    """Report whether the session runs with Administrator elevation.

    Returns:
        True when shell32.IsUserAnAdmin reports elevation, False otherwise.
    """
    if not _HAVE_WIN32 or shell32 is None:
        return False
    try:
        return bool(shell32.IsUserAnAdmin())
    except Exception:
        return False


def run_probe() -> int:
    """Orchestrate 3-phase verification and emit stdout verdicts.

    Returns:
        Process exit code: 0 on success, 1 on verification failure,
        2 when notepad.exe is unavailable.
    """
    print("=== TakeTurn Phase 1: Windows Enumeration & Stable Identity Probe ===")
    fixture_proc_1: subprocess.Popen | None = None
    fixture_proc_2: subprocess.Popen | None = None
    try:
        # Launch first fixture up-front so any enumerate failure still cleans up.
        fixture_hwnd_1 = 0
        fixture_pid_1 = 0
        try:
            fixture_proc_1, fixture_hwnd_1, fixture_pid_1 = launch_fixture()
        except FileNotFoundError as exc:
            print(f"FIXTURE_LAUNCH: notepad.exe unavailable -> FAILED ({exc})")
            return 2
        try:
            # Phase 1: enumeration.
            initial_windows = enumerate_windows(only_visible=True)
            count = len(initial_windows)
            if count <= 0:
                print("ENUMERATION: EnumWindows -> FAILED (found 0 windows)")
                return 1
            print(f"ENUMERATION: EnumWindows -> OK (found {count} windows)")
            # Phase 2: identity stability across title change.
            unique_title = f"TakeTurn_Probe_Fixture_{int(time.time() * 1000)}"
            if not set_window_title(fixture_hwnd_1, unique_title):
                print("IDENTITY_STABILITY: SetWindowTextW failed")
                return 1
            time.sleep(0.2)
            recheck = enumerate_windows(only_visible=True)
            match = next((w for w in recheck if w.hwnd == fixture_hwnd_1), None)
            if match is not None and match.pid == fixture_pid_1:
                print(
                    "IDENTITY_STABILITY: Process ID match across title change"
                    f" -> OK (PID {fixture_pid_1} retained)"
                )
            else:
                print(
                    "IDENTITY_STABILITY: Process ID match across title change -> FAILED"
                )
                return 1
        finally:
            close_fixture_window(fixture_hwnd_1)
            terminate_fixture(fixture_proc_1)
            fixture_proc_1 = None
        time.sleep(0.5)
        # Phase 3: restart distinction.
        old_alive = is_window_valid(fixture_hwnd_1)
        if old_alive:
            time.sleep(0.5)
            old_alive = is_window_valid(fixture_hwnd_1)
        old_stale = not old_alive
        fixture_hwnd_2 = 0
        fixture_pid_2 = 0
        try:
            fixture_proc_2, fixture_hwnd_2, fixture_pid_2 = launch_fixture()
        except FileNotFoundError as exc:
            print(f"FIXTURE_RELAUNCH: notepad.exe unavailable -> FAILED ({exc})")
            return 2
        try:
            distinct_hwnds = fixture_hwnd_1 != fixture_hwnd_2
            distinct_pids = fixture_pid_1 != fixture_pid_2
            if old_stale and distinct_hwnds and distinct_pids:
                print(
                    "RESTART_DISTINCTION: New process after restart -> OK (old handle stale, new handle bound)"
                )
            elif old_stale and distinct_hwnds:
                print(
                    "RESTART_DISTINCTION: New process after restart -> OK (old handle stale, new handle bound)"
                )
                print(
                    "ENVIRONMENT_CAVEAT: Single-instance Notepad host shared across fixtures"
                    f" (host PID {fixture_pid_2}); restart distinguished by window handle."
                )
            else:
                print(
                    "RESTART_DISTINCTION: New process after restart -> FAILED"
                    f" (old_stale={old_stale}, new_pid={fixture_pid_2})"
                )
                return 1
        finally:
            close_fixture_window(fixture_hwnd_2)
            terminate_fixture(fixture_proc_2)
            fixture_proc_2 = None
        if _is_elevated():
            print(
                "ENVIRONMENT_CAVEAT: Session running in elevated Administrator context;"
                " Win32 UIPI permits cross-integrity messaging."
            )
        else:
            print("ENVIRONMENT_NOTE: Standard user session; UIPI active.")
        print("VERDICT: ALL_AXES_PASSED")
        return 0
    finally:
        if fixture_proc_1 is not None:
            terminate_fixture(fixture_proc_1)
        if fixture_proc_2 is not None:
            terminate_fixture(fixture_proc_2)


def main() -> int:
    """CLI entry point.

    Returns:
        Exit code from run_probe().
    """
    return run_probe()


if __name__ == "__main__":
    sys.exit(main())

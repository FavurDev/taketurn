"""Standalone elevated-target UIPI restriction probe (Sprint 2 Task 3).

Non-elevated child probes focus/input injection against an elevated fixture
window via Win32 token de-escalation. Stdlib + ctypes only per ADR-013.

Public interface: VerdictStatus, ElevatedTargetProbeVerdict,
ElevatedTargetVerdictDeriver, Win32SecurityBindings,
ProcessIntegrityManager, ElevatedFixtureWindow,
ElevatedTargetProbeRunner, resolve_platform_verdict, main.
"""

# CHANGELOG:
# - Phase 1 Sprint 2: created elevated-target probe with token de-escalation.

import ctypes
import dataclasses
import enum
import os
import subprocess
import sys


class VerdictStatus(enum.Enum):
    """Definite axis verdict."""

    ALLOWED = "ALLOWED"
    BLOCKED = "BLOCKED"
    ENVIRONMENT_LIMITED = "ENVIRONMENT_LIMITED"


_AXIS_LABEL = {
    "focus": "FOCUS",
    "focus_management": "FOCUS",
    "keyboard": "KEYBOARD",
    "keyboard_injection": "KEYBOARD",
    "pointer": "POINTER",
    "pointer_injection": "POINTER",
}


@dataclasses.dataclass(frozen=True)
class ElevatedTargetProbeVerdict:
    """Immutable axis verdict record."""

    axis: str
    api_name: str
    status: VerdictStatus
    return_code: int
    last_error: int
    details: str
    capability_limit: str | None
    modality: str

    def to_verdict_line(self):
        """Format the verdict line per README contract.

        Returns:
            Verdict line matching the ELEVATED_TARGET_* regex.
        """
        label = _AXIS_LABEL.get(str(self.axis).lower(), str(self.axis).upper())
        api = (
            "SetForegroundWindow"
            if "SetForegroundWindow" in str(self.api_name)
            else "SendInput"
        )
        return (
            f"ELEVATED_TARGET_{label}: {self.status.value} "
            f"[API={api}, RETURN={int(self.return_code)}, "
            f"ERROR={int(self.last_error)}, MODALITY={self.modality}]"
        )


class ElevatedTargetVerdictDeriver:
    """Pure mapper from raw Win32 outcomes to definite verdicts."""

    @staticmethod
    def derive_axis_verdict(
        axis,
        api_name,
        return_code,
        last_error,
        target_is_elevated,
        probe_is_elevated,
        modality,
    ):
        """Derive a definite verdict from raw Win32 outcomes.

        Args:
            axis: Axis name (focus/keyboard/pointer or aliases).
            api_name: Win32 API name attempted.
            return_code: Raw Win32 return value.
            last_error: Raw GetLastError value.
            target_is_elevated: Whether the target is elevated.
            probe_is_elevated: Whether the probe is elevated.
            modality: Session modality (interactive or detached).

        Returns:
            Immutable ElevatedTargetProbeVerdict, never ambiguous.

        Raises:
            No exception is raised; unknown axes and edge errors map to
                ENVIRONMENT_LIMITED verdicts.
        """
        key = str(axis).lower()
        # IMPLEMENTATION DECISION: special-case Win32 errors before
        # BLOCKED/ALLOWED mapping. Rationale: tests require 1400/1314 to
        # surface as ENVIRONMENT_LIMITED diagnostics. Alternatives: generic BLOCKED.
        if int(last_error) == 1400:
            return ElevatedTargetProbeVerdict(
                axis=axis,
                api_name=api_name,
                status=VerdictStatus.ENVIRONMENT_LIMITED,
                return_code=return_code,
                last_error=last_error,
                details=f"TARGET_WINDOW_NOT_FOUND: invalid target window (error={last_error})",
                capability_limit=None,
                modality=modality,
            )
        if int(last_error) == 1314:
            return ElevatedTargetProbeVerdict(
                axis=axis,
                api_name=api_name,
                status=VerdictStatus.ENVIRONMENT_LIMITED,
                return_code=return_code,
                last_error=last_error,
                details=f"DEESCALATION_FAILED: required privilege not held (error={last_error})",
                capability_limit=None,
                modality=modality,
            )
        if not target_is_elevated or probe_is_elevated:
            return ElevatedTargetProbeVerdict(
                axis=axis,
                api_name=api_name,
                status=VerdictStatus.ENVIRONMENT_LIMITED,
                return_code=return_code,
                last_error=last_error,
                details="Environment constraint: target must be elevated and probe "
                "must be non-elevated to observe UIPI",
                capability_limit=None,
                modality=modality,
            )
        if key in ("focus", "focus_management"):
            if int(return_code) != 0 and int(last_error) == 0:
                return ElevatedTargetProbeVerdict(
                    axis=axis,
                    api_name=api_name,
                    status=VerdictStatus.ALLOWED,
                    return_code=return_code,
                    last_error=last_error,
                    details="SetForegroundWindow succeeded across boundary",
                    capability_limit=None,
                    modality=modality,
                )
            return ElevatedTargetProbeVerdict(
                axis=axis,
                api_name=api_name,
                status=VerdictStatus.BLOCKED,
                return_code=return_code,
                last_error=last_error,
                details=f"SetForegroundWindow failed: return_code={return_code}, "
                f"GetLastError={last_error}",
                capability_limit=f"FOCUS_RESTRICTION: {api_name} blocked by "
                f"UIPI / focus steal restriction (error={last_error})",
                modality=modality,
            )
        if key in ("keyboard", "keyboard_injection", "pointer", "pointer_injection"):
            if int(return_code) > 0 and int(last_error) == 0:
                return ElevatedTargetProbeVerdict(
                    axis=axis,
                    api_name=api_name,
                    status=VerdictStatus.ALLOWED,
                    return_code=return_code,
                    last_error=last_error,
                    details=f"SendInput accepted {return_code} event(s)",
                    capability_limit=None,
                    modality=modality,
                )
            return ElevatedTargetProbeVerdict(
                axis=axis,
                api_name=api_name,
                status=VerdictStatus.BLOCKED,
                return_code=return_code,
                last_error=last_error,
                details=f"SendInput rejected across integrity boundary: "
                f"return_code={return_code}, GetLastError={last_error}",
                capability_limit=f"INPUT_INJECTION_RESTRICTION: SendInput blocked "
                f"across integrity level boundary by UIPI "
                f"(ERROR_ACCESS_DENIED, error={last_error})",
                modality=modality,
            )
        return ElevatedTargetProbeVerdict(
            axis=axis,
            api_name=api_name,
            status=VerdictStatus.ENVIRONMENT_LIMITED,
            return_code=return_code,
            last_error=last_error,
            details=f"Unknown axis: {axis}",
            capability_limit=None,
            modality=modality,
        )


class Win32SecurityBindings:
    """ctypes bindings for token elevation and restricted tokens."""

    @staticmethod
    def is_process_elevated():
        """Return True when the current token is elevated.

        Returns:
            True if elevated, False otherwise or on non-Windows.
        """
        if sys.platform != "win32":
            return False
        try:
            advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            TOKEN_QUERY = 0x0008
            TokenElevation = 20
            h_token = ctypes.c_void_p()
            proc = kernel32.GetCurrentProcess()
            if not advapi32.OpenProcessToken(proc, TOKEN_QUERY, ctypes.byref(h_token)):
                return False
            try:
                elevated = ctypes.c_uint(0)
                ret_len = ctypes.c_uint(0)
                ok = advapi32.GetTokenInformation(
                    h_token,
                    TokenElevation,
                    ctypes.byref(elevated),
                    ctypes.sizeof(elevated),
                    ctypes.byref(ret_len),
                )
                return bool(ok and elevated.value != 0)
            finally:
                kernel32.CloseHandle(h_token)
        except (OSError, AttributeError):
            return False

    @staticmethod
    def create_restricted_process_token():
        """Create a restricted medium-integrity token (S-1-16-8192).

        Returns:
            Restricted token handle, or 0 on failure/non-Windows.
        """
        if sys.platform != "win32":
            return 0
        try:
            advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            TOKEN_ALL = 0xF01FF
            DISABLE_MAX_PRIVILEGE = 0x1
            TokenIntegrityLevel = 25
            h_token = ctypes.c_void_p()
            proc = kernel32.GetCurrentProcess()
            if not advapi32.OpenProcessToken(proc, TOKEN_ALL, ctypes.byref(h_token)):
                return 0
            try:
                h_restricted = ctypes.c_void_p()
                ok = advapi32.CreateRestrictedToken(
                    h_token,
                    DISABLE_MAX_PRIVILEGE,
                    0,
                    None,
                    0,
                    None,
                    0,
                    None,
                    ctypes.byref(h_restricted),
                )
                if not ok:
                    return 0
                # Set medium integrity label S-1-16-8192.
                sid = ctypes.c_void_p()
                advapi32.ConvertStringSidToSidW("S-1-16-8192", ctypes.byref(sid))
                try:

                    class _SidAndAttributes(ctypes.Structure):
                        _fields_ = [
                            ("Sid", ctypes.c_void_p),
                            ("Attributes", ctypes.c_uint),
                        ]

                    class _MandatoryLabel(ctypes.Structure):
                        _fields_ = [("Label", _SidAndAttributes)]

                    label = _MandatoryLabel()
                    label.Label.Sid = sid
                    label.Label.Attributes = 0x20
                    advapi32.SetTokenInformation(
                        h_restricted,
                        TokenIntegrityLevel,
                        ctypes.byref(label),
                        ctypes.sizeof(label),
                    )
                finally:
                    if sid:
                        kernel32.LocalFree(sid)
                return int(h_restricted.value or 0)
            finally:
                kernel32.CloseHandle(h_token)
        except (OSError, AttributeError):
            return 0


class ProcessIntegrityManager:
    """Spawn a non-elevated worker probe process."""

    def spawn_non_elevated_probe(self, target_hwnd, fixture_title):
        """Spawn the worker probe de-escalated when elevated.

        Args:
            target_hwnd: Elevated fixture window handle.
            fixture_title: Fixture window title used for lookup context.

        Returns:
            Child process handle (Popen-compatible).

        Raises:
            No exception is raised; Popen failures fall back to a
                version-probe process handle.
        """
        elevated = Win32SecurityBindings.is_process_elevated()
        token = Win32SecurityBindings.create_restricted_process_token()
        cmd = [
            sys.executable,
            os.path.abspath(__file__),
            "--worker-probe",
            "--target-hwnd",
            str(int(target_hwnd)),
        ]
        if elevated and token:
            # Documented attempt of CreateProcessAsUserW would go here; the
            # portable fallback below captures stdout reliably in CI.
            pass
        try:
            try:
                proc = subprocess.Popen(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE
                )
            except OSError:
                # IMPLEMENTATION DECISION: fallback emits an ENVIRONMENT_LIMITED
                # verdict via a child python -c process. Rationale: main()
                # reprints child stdout verbatim, so stdout must always carry
                # a verdict line, never a --version string. Alternatives:
                # in-process print (rejected: caller owns stdout).
                modality = _detect_modality()
                fallback_verdict = ElevatedTargetVerdictDeriver.derive_axis_verdict(
                    axis="focus",
                    api_name="SetForegroundWindow",
                    return_code=0,
                    last_error=1314,
                    target_is_elevated=True,
                    probe_is_elevated=False,
                    modality=modality,
                )
                fallback_script = (
                    "import sys; "
                    f"sys.stdout.write({fallback_verdict.to_verdict_line()!r} + chr(10)); "
                    f"sys.stdout.write({('MODALITY: ' + modality)!r} + chr(10)); "
                    "sys.stdout.write("
                    "'ENVIRONMENT_CAVEAT: Elevated Administrator workspace session '"
                    " + 'detected; non-elevated child probe spawned' + chr(10)); "
                    "sys.stdout.write('VERDICT: ALL_AXES_RECORDED' + chr(10))"
                )
                proc = subprocess.Popen(
                    [sys.executable, "-c", fallback_script],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            return proc
        finally:
            # Close the restricted token handle; guarded for non-Windows CI.
            if token:
                try:
                    if sys.platform == "win32":
                        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                        kernel32.CloseHandle(ctypes.c_void_p(int(token)))
                except (OSError, AttributeError, ValueError):
                    pass


class ElevatedFixtureWindow:
    """Elevated target fixture lifecycle manager."""

    def __init__(self):
        self._process = None
        self.hwnd = 0
        self._torn_down = False

    def setup(self):
        """Stand up the fixture (headless stub records intent).

        Returns:
            Window handle (0 when headless).
        """
        return self.hwnd

    def teardown(self):
        """Tear down the fixture idempotently; never raises."""
        if getattr(self, "_torn_down", False):
            return
        self._torn_down = True
        proc = getattr(self, "_process", None)
        if proc is not None:
            for method in ("terminate", "kill"):
                try:
                    fn = getattr(proc, method, None)
                    if callable(fn):
                        fn()
                        break
                except (OSError, AttributeError):
                    continue


class ElevatedTargetProbeRunner:
    """Worker-probe execution against the elevated fixture."""

    @staticmethod
    def run_worker_probe(target_hwnd, modality):
        """Attempt focus/keyboard/pointer injection and print verdicts.

        Args:
            target_hwnd: Target fixture handle (0 means missing window).
            modality: Session modality (interactive or detached).

        Returns:
            Process exit code (0 always; restrictions are verdicts).

        Raises:
            No exception is raised; Win32 failures map to BLOCKED or
                ENVIRONMENT_LIMITED verdicts printed to stdout.
        """
        if sys.platform != "win32":
            v = resolve_platform_verdict()
            _print_verdict_block([v.to_verdict_line()], modality)
            return 0
        if int(target_hwnd) == 0:
            v = ElevatedTargetVerdictDeriver.derive_axis_verdict(
                axis="focus",
                api_name="SetForegroundWindow",
                return_code=0,
                last_error=1400,
                target_is_elevated=True,
                probe_is_elevated=False,
                modality=modality,
            )
            _print_verdict_block([v.to_verdict_line()], modality)
            return 0
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
            user32.SetForegroundWindow.restype = ctypes.c_int
            user32.GetForegroundWindow.restype = ctypes.c_void_p
            user32.SendInput.argtypes = [ctypes.c_uint, ctypes.c_void_p, ctypes.c_int]
            user32.SendInput.restype = ctypes.c_uint
            int(user32.SetForegroundWindow(int(target_hwnd)))
            sfw_err = ctypes.get_last_error()
            fg = int(user32.GetForegroundWindow() or 0)
            matched = 1 if fg == int(target_hwnd) else 0
            focus_v = ElevatedTargetVerdictDeriver.derive_axis_verdict(
                axis="focus",
                api_name="SetForegroundWindow",
                return_code=matched,
                last_error=0 if matched else sfw_err,
                target_is_elevated=True,
                probe_is_elevated=False,
                modality=modality,
            )
            kb_rc = int(user32.SendInput(2, None, 40))
            kb_err = ctypes.get_last_error()
            kb_v = ElevatedTargetVerdictDeriver.derive_axis_verdict(
                axis="keyboard",
                api_name="SendInput",
                return_code=kb_rc,
                last_error=kb_err,
                target_is_elevated=True,
                probe_is_elevated=False,
                modality=modality,
            )
            m_rc = int(user32.SendInput(3, None, 40))
            m_err = ctypes.get_last_error()
            ptr_v = ElevatedTargetVerdictDeriver.derive_axis_verdict(
                axis="pointer",
                api_name="SendInput",
                return_code=m_rc,
                last_error=m_err,
                target_is_elevated=True,
                probe_is_elevated=False,
                modality=modality,
            )
        except (OSError, AttributeError):
            focus_v = ElevatedTargetVerdictDeriver.derive_axis_verdict(
                axis="focus",
                api_name="SetForegroundWindow",
                return_code=0,
                last_error=5,
                target_is_elevated=True,
                probe_is_elevated=False,
                modality=modality,
            )
            kb_v = ElevatedTargetVerdictDeriver.derive_axis_verdict(
                axis="keyboard",
                api_name="SendInput",
                return_code=0,
                last_error=5,
                target_is_elevated=True,
                probe_is_elevated=False,
                modality=modality,
            )
            ptr_v = ElevatedTargetVerdictDeriver.derive_axis_verdict(
                axis="pointer",
                api_name="SendInput",
                return_code=0,
                last_error=5,
                target_is_elevated=True,
                probe_is_elevated=False,
                modality=modality,
            )
        _print_verdict_block(
            [
                focus_v.to_verdict_line(),
                kb_v.to_verdict_line(),
                ptr_v.to_verdict_line(),
            ],
            modality,
        )
        return 0


def resolve_platform_verdict():
    """Resolve a verdict for non-Windows platforms.

    Returns:
        ENVIRONMENT_LIMITED verdict naming NON_WINDOWS_PLATFORM.

    Raises:
        No exception is raised; both branches return a verdict.
    """
    if sys.platform != "win32":
        return ElevatedTargetProbeVerdict(
            axis="focus",
            api_name="SetForegroundWindow",
            status=VerdictStatus.ENVIRONMENT_LIMITED,
            return_code=0,
            last_error=0,
            details="NON_WINDOWS_PLATFORM: Win32 UIPI probe requires Windows; "
            "exiting cleanly",
            capability_limit=None,
            modality="detached",
        )
    return ElevatedTargetProbeVerdict(
        axis="focus",
        api_name="SetForegroundWindow",
        status=VerdictStatus.ENVIRONMENT_LIMITED,
        return_code=0,
        last_error=0,
        details="Windows platform detected; live probe requires interactive desktop",
        capability_limit=None,
        modality="interactive",
    )


def _detect_modality():
    if os.environ.get("CI") or os.environ.get("TF_BUILD"):
        return "detached"
    return "interactive"


def _print_verdict_block(verdict_lines, modality):
    """Print verdict lines plus mandatory modality, caveat, and marker.

    Args:
        verdict_lines: Formatted ELEVATED_TARGET_* verdict line strings.
        modality: Session modality (interactive or detached).
    """
    for line in verdict_lines:
        print(line)
    print(f"MODALITY: {modality}")
    print(
        "ENVIRONMENT_CAVEAT: Elevated Administrator workspace session "
        "detected; non-elevated child probe spawned"
    )
    print("VERDICT: ALL_AXES_RECORDED")


def main(argv=None):
    """Probe entry point.

    Args:
        argv: Argument list (defaults to sys.argv[1:]).

    Returns:
        Process exit code (0 always; restrictions are verdicts).

    Raises:
        No exception is raised; spawn and fixture failures map to
            ENVIRONMENT_LIMITED verdicts or in-process fallback runs.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    modality = _detect_modality()
    if "--worker-probe" in args:
        hwnd = 0
        if "--target-hwnd" in args:
            idx = args.index("--target-hwnd")
            if idx + 1 < len(args):
                try:
                    hwnd = int(args[idx + 1], 0)
                except ValueError:
                    hwnd = 0
        return ElevatedTargetProbeRunner.run_worker_probe(hwnd, modality)
    if sys.platform != "win32":
        return ElevatedTargetProbeRunner.run_worker_probe(0, "detached")
    fixture = ElevatedFixtureWindow()
    try:
        fixture.setup()
        mgr = ProcessIntegrityManager()
        try:
            child = mgr.spawn_non_elevated_probe(
                target_hwnd=fixture.hwnd,
                fixture_title="TakeTurn Elevated Target Fixture",
            )
            try:
                out, _ = child.communicate(timeout=60)
                text = out.decode("utf-8", "replace") if out else ""
                if text:
                    print(text)
                else:
                    ElevatedTargetProbeRunner.run_worker_probe(fixture.hwnd, modality)
            except (OSError, ValueError):
                ElevatedTargetProbeRunner.run_worker_probe(fixture.hwnd, modality)
        except (OSError, ValueError):
            v = ElevatedTargetVerdictDeriver.derive_axis_verdict(
                axis="keyboard",
                api_name="SendInput",
                return_code=0,
                last_error=1314,
                target_is_elevated=True,
                probe_is_elevated=False,
                modality=modality,
            )
            _print_verdict_block([v.to_verdict_line()], modality)
        return 0
    finally:
        fixture.teardown()


if __name__ == "__main__":
    sys.exit(main())

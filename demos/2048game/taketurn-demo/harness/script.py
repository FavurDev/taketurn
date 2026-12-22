"""Shared clip-script scaffold with failure-class (e) handling (Phase 4, ADR-409/411).

Provides the shared argparse parser, ``run_script`` context manager,
``ScriptContext``, ObservationLabel helpers, ADR-409 policy builders,
stop-on-first-error, run-line printing, immutable RunRecord persistence,
typed exit codes (0/1/2), and single-line redacted stderr diagnostics.
Stdlib only; resolves the public top-level ``taketurn`` module lazily.
"""

from __future__ import annotations

import argparse
import importlib
import logging
import signal
import sys
import traceback
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from pathlib import Path
from types import TracebackType
from typing import Any, TextIO

from harness.config import HarnessConfig
from harness.errors import HarnessError
from harness.runrecord import RunRecord, print_run_lines, write_run_record
from harness.teardown import bounded_teardown


class ScriptTerminated(BaseException):
    """Raised by the clip-script signal handler so teardown and RunRecord finalise."""

    def __init__(self, signum: int) -> None:
        self.signum = signum
        super().__init__(f"terminated by signal {signum}")


def _install_signal_handlers() -> dict[int, Any]:
    """Install SIGTERM and SIGINT handlers on the main thread; return previous handlers."""
    previous: dict[int, Any] = {}

    def _handler(signum: int, _frame: Any) -> None:
        raise ScriptTerminated(signum)

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            prev = signal.getsignal(sig)
            signal.signal(sig, _handler)
            previous[int(sig)] = prev
        except (ValueError, OSError, AttributeError):
            continue
    return previous


def _restore_signal_handlers(previous: dict[int, Any]) -> None:
    """Restore previously installed signal handlers. Never raises."""
    for sig, prev in previous.items():
        try:
            signal.signal(sig, prev)
        except (ValueError, OSError, AttributeError):
            continue


LABEL_START: str = "start"
LABEL_SETUP: str = "setup"
LABEL_ACHIEVEMENT: str = "achievement"
LABEL_GAME_OVER: str = "game-over"
LABEL_FINAL: str = "final"

DEFAULT_RECORDING: dict[str, object] = {
    "frames": True,
    "frame_interval_ms": 250,
    "video": "if_available",
    "max_frames": 600,
}
DEFAULT_EVIDENCE: dict[str, object] = {"retention": "always"}

EXIT_OK: int = 0
EXIT_FAILED: int = 1
EXIT_SETUP_FAILED: int = 2
TT125_CODE: str = "TT-125"


class AssertionFailure(HarnessError):
    """Script-level assertion failure mapped to exit code 1."""

    def __init__(self, message: str, *, reason: str = "assertion_failed") -> None:
        """Initialise an assertion failure with a human-readable message.

        Args:
            message: Description of the failed assertion.
            reason: Short machine-readable reason (defaults to ``"assertion_failed"``).
        """
        super().__init__(message, reason=reason)


def _validate_label_index(index: int) -> int:
    """Validate a 1-based integer observation label index."""
    if isinstance(index, bool) or not isinstance(index, int) or index < 1:
        raise HarnessError(f"invalid label index: {index!r}", reason="invalid_label")
    return index


def label_move(index: int) -> str:
    """Return the frozen ``move-NNNNN`` observation label for a 1-based move index.

    Args:
        index: Positive 1-based move number.

    Returns:
        Zero-padded move label (e.g. ``"move-00001"``).

    Raises:
        HarnessError: With ``reason="invalid_label"`` if ``index`` is not a positive int.
    """
    return f"move-{_validate_label_index(index):05d}"


def label_undo(index: int) -> str:
    """Return the frozen ``undo-NNNNN`` observation label for a 1-based undo index.

    Args:
        index: Positive 1-based undo number.

    Returns:
        Zero-padded undo label (e.g. ``"undo-00001"``).

    Raises:
        HarnessError: With ``reason="invalid_label"`` if ``index`` is not a positive int.
    """
    return f"undo-{_validate_label_index(index):05d}"


def build_parser() -> argparse.ArgumentParser:
    """Build the shared CLI argument parser for taketurn-demo clip scripts.

    Returns:
        Configured :class:`argparse.ArgumentParser` accepting ``--platform``,
        ``--seed``, ``--force-failure``, and ``--debug``.
    """
    parser = argparse.ArgumentParser(description="taketurn-demo clip script")
    parser.add_argument(
        "--platform",
        choices=["windows", "linux"],
        default=None,
        help="host platform the script targets",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="game seed when seeded",
    )
    parser.add_argument(
        "--force-failure",
        action="store_true",
        default=False,
        help="inject an assertion that cannot hold after the interaction",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        default=False,
        help="raise harness logging to DEBUG and print full tracebacks",
    )
    return parser


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse clip-script CLI arguments using :func:`build_parser`.

    Args:
        argv: Optional argument list; defaults to ``sys.argv[1:]``.

    Returns:
        Parsed :class:`argparse.Namespace`.
    """
    return build_parser().parse_args(argv)


def _identity_redact(text: str) -> str:
    """Default no-op redactor."""
    return text


def _resolve_taketurn_module() -> Any:
    """Import the public top-level ``taketurn`` module lazily."""
    try:
        return importlib.import_module("taketurn")
    except ImportError as exc:
        raise HarnessError("taketurn is not importable", reason="missing_taketurn") from exc


def _default_turn_factory(*, storage_root: Path | str) -> Any:
    """Construct a public ``taketurn.TakeTurn`` instance lazily."""
    module = _resolve_taketurn_module()
    return module.TakeTurn(storage_root=storage_root)


def _build_recording_policy(module: Any) -> Any:
    """Build the standard ADR-409 RecordingPolicy from a resolved taketurn module."""
    return module.RecordingPolicy(
        frames=True,
        frame_interval_ms=250,
        video="if_available",
        max_frames=600,
    )


def _build_evidence_policy(module: Any) -> Any:
    """Build the standard ADR-409 EvidencePolicy from a resolved taketurn module."""
    return module.EvidencePolicy(retention="always")


def _library_version(turn: Any) -> str:
    """Read the TakeTurn library version string, falling back to ``"unknown"``."""
    try:
        return str(turn.get_library_version())
    except Exception:
        return "unknown"


def _utc_now() -> str:
    """Return the current UTC timestamp in ISO-8601 format ending with ``Z``."""
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _platform_label(config: HarnessConfig) -> str:
    """Map ``HarnessConfig.platform`` to the ``RunRecord.platform`` vocabulary."""
    if config.platform == "linux":
        return "linux-x11"
    return "windows"


def _recording_summary(result: Any) -> dict[str, object]:
    """Build the ``RunRecord.recording`` dictionary from a SequenceResult-like object."""
    frame_count = 0
    used = "frames"
    if result is not None:
        frame_count = int(getattr(result, "frames_captured", 0) or 0)
        video = getattr(result, "video", None)
        status = getattr(video, "status", None)
        if status == "recorded":
            used = "video"
    return {"requested": "video", "used": used, "frame_count": frame_count}


def _record_has_session(result: Any) -> bool:
    """Return ``True`` when ``result`` carries a non-empty ``session_id``."""
    if result is None:
        return False
    session_id = getattr(result, "session_id", None)
    if session_id is None:
        return False
    return str(session_id) != ""


def _resolve_package_path(result: Any, config: HarnessConfig, context: ScriptContext) -> str:
    """Resolve the run package directory for ``result``."""
    run_id = str(result.run_id)
    explicit = getattr(result, "package_path", None)
    if isinstance(explicit, str) and explicit:
        return explicit
    derived = Path(config.storage_root) / "runs" / run_id
    if derived.is_dir():
        return str(derived)
    if not _record_has_session(result):
        return str(derived)
    try:
        turn = context.turn
        entries = turn.runs.list()
        for entry in entries:
            entry_id = (
                entry.get("run_id") if isinstance(entry, dict) else getattr(entry, "run_id", None)
            )
            if entry_id == run_id:
                pkg = (
                    entry.get("package_path")
                    if isinstance(entry, dict)
                    else getattr(entry, "package_path", None)
                )
                return str(pkg) if pkg else str(derived)
    except Exception:
        pass
    return str(derived)


class ScriptContext:
    """Per-script execution context yielded by :func:`run_script`.

    Owns lazy facade construction, step tracking, run-result registration,
    and first-error-wins failure recording.
    """

    def __init__(
        self,
        config: HarnessConfig,
        turn_factory: Callable[..., Any],
        name: str,
        clip: str,
    ) -> None:
        self._config = config
        self._turn_factory = turn_factory
        self._name = name
        self._clip = clip
        self._turn: Any = None
        self._turn_owned: bool = False
        self._turn_error: HarnessError | None = None
        self._current_step: str | None = None
        self._failure: dict[str, str] | None = None
        self._result: Any = None
        self._run_id: str | None = None
        self._package_path: str | None = None
        self._taketurn_module: Any = None

    @property
    def turn(self) -> Any:
        """Lazily construct and cache the TakeTurn facade."""
        if self._turn is not None:
            return self._turn
        if self._turn_error is not None:
            raise self._turn_error
        try:
            self._turn = self._turn_factory(storage_root=self._config.storage_root)
        except HarnessError as err:
            self._turn_error = err
            raise
        self._turn_owned = True
        return self._turn

    def release_owned_turn(self) -> Any | None:
        """Return the context-created facade once and clear ownership.

        Returns:
            The owned facade on the first call after :attr:`turn` constructed it,
            or ``None`` if no facade was constructed or ownership was already released.
        """
        if not self._turn_owned:
            return None
        self._turn_owned = False
        return self._turn

    @property
    def recording_policy(self) -> Any:
        """Return the standard ADR-409 RecordingPolicy."""
        if self._taketurn_module is None:
            self._taketurn_module = _resolve_taketurn_module()
        return _build_recording_policy(self._taketurn_module)

    @property
    def evidence_policy(self) -> Any:
        """Return the standard ADR-409 EvidencePolicy."""
        if self._taketurn_module is None:
            self._taketurn_module = _resolve_taketurn_module()
        return _build_evidence_policy(self._taketurn_module)

    @property
    def current_step(self) -> str | None:
        """Return the most recently recorded step label, or ``None``."""
        return self._current_step

    @property
    def failure(self) -> dict[str, str] | None:
        """Return a shallow copy of the recorded failure dict, or ``None``."""
        return dict(self._failure) if self._failure is not None else None

    @property
    def run_id(self) -> str | None:
        """Return the registered run identifier, or ``None``."""
        return self._run_id

    @property
    def package_path(self) -> str | None:
        """Return the resolved run package path string, or ``None``."""
        return self._package_path

    def record_step(self, label: str) -> str:
        """Record the active step label (no-op once a failure has been recorded).

        Args:
            label: Non-empty step label string.

        Returns:
            The supplied ``label``.

        Raises:
            HarnessError: With ``reason="invalid_label"`` if ``label`` is not a non-empty string.
        """
        if self._failure is not None:
            return label
        if not isinstance(label, str) or not label:
            raise HarnessError("step label must be a non-empty string", reason="invalid_label")
        self._current_step = label
        return label

    def set_run(self, result: Any) -> None:
        """Register the SequenceResult-like object produced by the script body.

        Setting a run after a failure never clears the recorded failure.

        Args:
            result: Object exposing a non-empty ``run_id`` attribute.

        Raises:
            HarnessError: With ``reason="invalid_result"`` if ``result`` is ``None``
                or lacks a non-empty ``run_id``.
        """
        if result is None:
            raise HarnessError("result is required", reason="invalid_result")
        run_id = getattr(result, "run_id", None)
        if not isinstance(run_id, str) or not run_id:
            raise HarnessError("result has no run_id", reason="invalid_result")
        self._result = result
        self._run_id = run_id
        self._package_path = _resolve_package_path(result, self._config, self)

    def fail(self, msg: str) -> None:
        """Record an AssertionFailure if no failure has been recorded yet.

        Args:
            msg: Human-readable failure description.
        """
        if self._failure is not None:
            return
        self._failure = {
            "step": self._current_step or "unset",
            "error_type": "AssertionFailure",
            "message": str(msg),
        }

    def _record_failure(self, step: str | None, error_type: str, message: str) -> None:
        """Internal helper to latch the first failure."""
        if self._failure is None:
            self._failure = {
                "step": step or self._current_step or "unset",
                "error_type": error_type,
                "message": message,
            }

    def _capture_partial(self, result: Any) -> None:
        """Capture partial run metadata from a TT-125 exception's ``result``."""
        if result is None:
            return
        run_id = getattr(result, "run_id", None)
        if isinstance(run_id, str) and run_id:
            self._run_id = run_id
            self._package_path = _resolve_package_path(result, self._config, self)
        failing_op = getattr(result, "failing_operation_id", None)
        if failing_op and self._current_step is None:
            self._current_step = str(failing_op)
        if self._result is None:
            self._result = result


def _classify_failure(
    exc: BaseException | None,
    context: ScriptContext,
    force_failure: bool,
) -> tuple[dict[str, str] | None, int]:
    """Classify the terminal outcome of a script body into ``(failure_dict, exit_code)``."""
    if exc is not None:
        if getattr(exc, "code", None) == TT125_CODE:
            partial = getattr(exc, "result", None)
            context._capture_partial(partial)
            step = context.current_step or getattr(exc, "operation_id", None) or "step"
            return {
                "step": str(step),
                "error_type": "SequenceStepError",
                "message": str(exc),
            }, EXIT_FAILED
        if isinstance(exc, AssertionFailure):
            step = context.current_step or "assertion"
            return {
                "step": step,
                "error_type": "AssertionFailure",
                "message": str(exc),
            }, EXIT_FAILED
        if isinstance(exc, HarnessError):
            step = context.current_step or "setup"
            code = EXIT_SETUP_FAILED if context.run_id is None else EXIT_FAILED
            return {
                "step": step,
                "error_type": type(exc).__name__,
                "message": f"{exc.reason}: {exc}",
            }, code
        step = context.current_step or "unhandled"
        code = EXIT_SETUP_FAILED if context.run_id is None else EXIT_FAILED
        return {
            "step": step,
            "error_type": type(exc).__name__,
            "message": str(exc),
        }, code

    if context.failure is not None:
        return context.failure, EXIT_FAILED
    if force_failure:
        step = context.current_step or "force_failure"
        return {
            "step": step,
            "error_type": "AssertionFailure",
            "message": "forced failure (--force-failure)",
        }, EXIT_FAILED
    if context.run_id is None:
        return {
            "step": context.current_step or "unset",
            "error_type": "MissingRun",
            "message": "script completed without a run result",
        }, EXIT_FAILED
    return None, EXIT_OK


def _shutdown_owned_facade(ctx: ScriptContext | None) -> None:
    """Shut down the facade owned by ``ctx`` in a bounded, never-raising pass."""
    if ctx is None:
        return
    owned = ctx.release_owned_turn()
    if owned is None:
        return
    logger = logging.getLogger("harness")
    try:
        report = bounded_teardown(turn=owned, sessions=[], games=[])
        for message in report.errors:
            logger.warning("facade shutdown error: %s", message)
    except BaseException as exc:
        logger.warning("facade shutdown raised: %s", exc)


class _ScriptRun:
    """Context manager implementing the single finalization path for :func:`run_script`."""

    def __init__(
        self,
        name: str,
        clip: str,
        config: HarnessConfig,
        *,
        force_failure: bool,
        turn_factory: Callable[..., Any],
        exit_fn: Callable[[int], Any],
        stdout: TextIO,
        debug: bool,
        redact: Callable[[str], str],
    ) -> None:
        self._name = name
        self._clip = clip
        self._config = config
        self._force_failure = force_failure
        self._turn_factory = turn_factory
        self._exit = exit_fn
        self._stdout = stdout
        self._debug = debug
        self._redact = redact
        self._started_utc: str = ""
        self._context: ScriptContext | None = None
        self._previous_handlers: dict[int, Any] = {}

    def __enter__(self) -> ScriptContext:
        if self._debug:
            logging.getLogger("harness").setLevel(logging.DEBUG)
        self._started_utc = _utc_now()
        self._context = ScriptContext(self._config, self._turn_factory, self._name, self._clip)
        self._previous_handlers = _install_signal_handlers()
        return self._context

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        try:
            assert self._context is not None
            ctx = self._context

            if isinstance(exc, ScriptTerminated):
                failure: dict[str, str] | None = {
                    "step": ctx.current_step or "signal",
                    "error_type": "SignalTerminated",
                    "message": f"terminated by signal {exc.signum}",
                }
                exit_code = 128 + exc.signum
            else:
                failure, exit_code = _classify_failure(exc, ctx, self._force_failure)
            status = "failed" if failure is not None else "passed"
            if failure is not None:
                ctx._record_failure(failure["step"], failure["error_type"], failure["message"])

            print_run_lines(
                run_id=ctx.run_id,
                package_path=ctx.package_path,
                status=status,
                stream=self._stdout,
            )

            if ctx.run_id is not None:
                record_failure: dict[str, str] | None = None
                if failure is not None:
                    record_failure = {
                        "step": failure["step"],
                        "error_type": failure["error_type"],
                        "message": self._redact(failure["message"]),
                    }
                try:
                    record = RunRecord(
                        script=self._name,
                        clip=self._clip,
                        platform=_platform_label(self._config),
                        run_id=ctx.run_id,
                        package_path=ctx.package_path or "",
                        status=status,
                        exit_code=exit_code,
                        failure=record_failure,
                        recording=_recording_summary(ctx._result),
                        seed=getattr(ctx._result, "seed", None),
                        started_utc=self._started_utc,
                        finished_utc=_utc_now(),
                        taketurn_version=(
                            _library_version(ctx._turn) if ctx._turn is not None else "unknown"
                        ),
                    )
                    write_run_record(record, self._config.storage_root, redact=self._redact)
                except HarnessError as write_err:
                    sys.stderr.write(
                        f"harness: {type(write_err).__name__}({write_err.reason}): "
                        f"{self._redact(str(write_err))}\n"
                    )
                    if status == "passed":
                        exit_code = EXIT_FAILED
                except OSError as os_err:
                    sys.stderr.write(
                        f"harness: {type(os_err).__name__}: {self._redact(str(os_err))}\n"
                    )
                    if status == "passed":
                        exit_code = EXIT_FAILED

            if failure is not None:
                reason = getattr(exc, "reason", None) if exc is not None else None
                reason_part = f"({reason})" if reason else ""
                sys.stderr.write(
                    f"harness: {failure['error_type']}{reason_part}: "
                    f"{self._redact(failure['message'])}\n"
                )
                if self._debug and exc is not None:
                    sys.stderr.write("".join(traceback.format_exception(exc_type, exc, tb)))

            self._exit(exit_code)
            return True
        finally:
            _restore_signal_handlers(self._previous_handlers)
            _shutdown_owned_facade(self._context)


def run_script(
    name: str,
    clip: str,
    config: HarnessConfig,
    *,
    force_failure: bool = False,
    turn_factory: Callable[..., Any] | None = None,
    exit: Callable[[int], Any] | None = None,
    stdout: TextIO | None = None,
    debug: bool = False,
    redact: Callable[[str], str] | None = None,
) -> _ScriptRun:
    """Create the shared clip-script context manager.

    Args:
        name: Script identifier (e.g. ``"clip_01_black_box_play"``).
        clip: Clip number string (e.g. ``"01"``).
        config: Resolved :class:`HarnessConfig`.
        force_failure: When ``True``, injects an ``AssertionFailure`` after a
            passing body so failure-class (e) handling is exercised.
        turn_factory: Optional callable ``(*, storage_root) -> facade``;
            defaults to lazily importing ``taketurn.TakeTurn``.
        exit: Optional exit callable ``(code: int) -> Any``; defaults to :func:`sys.exit`.
        stdout: Optional output stream for the three run lines; defaults to :data:`sys.stdout`.
        debug: When ``True``, sets the ``harness`` logger to ``DEBUG`` and prints
            full tracebacks on unhandled exceptions.
        redact: Optional callable applied to failure messages before stderr and
            record persistence.

    Returns:
        Context manager yielding a :class:`ScriptContext`.

    Raises:
        HarnessError: With ``reason="invalid_arguments"`` if ``name`` or ``clip``
            is not a non-empty string.
    """
    if not isinstance(name, str) or not name or not isinstance(clip, str) or not clip:
        raise HarnessError("name and clip are required", reason="invalid_arguments")
    return _ScriptRun(
        name,
        clip,
        config,
        force_failure=force_failure,
        turn_factory=turn_factory if turn_factory is not None else _default_turn_factory,
        exit_fn=exit if exit is not None else sys.exit,
        stdout=stdout if stdout is not None else sys.stdout,
        debug=debug,
        redact=redact if redact is not None else _identity_redact,
    )

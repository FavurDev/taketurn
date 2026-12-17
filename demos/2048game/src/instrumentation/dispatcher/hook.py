"""Loop hook (Phase 2 Sprint 2 Task 10). Wraps the instance attributes render_frame and request_exit; src/game/app.py is frozen (I-5, ADR-205)."""

from collections.abc import Callable
import sys

from src.instrumentation import _log


class HookHandle:
    """Handle for one installed instance-level hook; restores originals on uninstall."""

    def __init__(self, app: object, dispatcher: object) -> None:
        """Capture original bound methods and build the two wrappers.

        Args:
            app: Live instance exposing render_frame/request_exit.
            dispatcher: Object exposing service_frame/shutdown.
        """
        self._app = app
        self._dispatcher = dispatcher
        self._had_instance_render = "render_frame" in vars(app)
        self._had_instance_exit = "request_exit" in vars(app)
        self._original_render = app.render_frame
        self._original_exit = app.request_exit
        self._exit_callbacks: list[Callable[[], None]] = []
        self.adapters: object | None = None

        def render_wrapper() -> None:
            try:
                self._dispatcher.service_frame()
            # Catch-all is deliberate (I-5): a failing service_frame must never skip the original render.
            except Exception as exc:  # noqa: BLE001
                _log.emit_line(sys.stderr, "hook: service_frame failed: " + type(exc).__name__)
            self._original_render()

        def exit_wrapper() -> None:
            try:
                self._dispatcher.shutdown()
            # Catch-all is deliberate (I-5): a failing shutdown must never skip the original exit.
            except Exception as exc:  # noqa: BLE001
                _log.emit_line(sys.stderr, "hook: shutdown failed: " + type(exc).__name__)
            for cb in tuple(self._exit_callbacks):
                try:
                    cb()
                # Catch-all is deliberate (ADR-403): a failing callback must never skip later callbacks or original exit.
                except Exception as exc:  # noqa: BLE001
                    _log.emit_line(sys.stderr, "hook: exit callback failed: " + type(exc).__name__)
            self._original_exit()

        render_wrapper._favur_handle = self  # type: ignore[attr-defined]
        exit_wrapper._favur_handle = self  # type: ignore[attr-defined]
        self._render_wrapper = render_wrapper
        self._exit_wrapper = exit_wrapper

    def add_exit_callback(self, cb: object) -> None:
        """Register an exit callback to run after dispatcher shutdown and before original exit.

        Args:
            cb: Zero-argument callable; non-callables are ignored silently.
        """
        if not callable(cb):
            return
        self._exit_callbacks.append(cb)

    def uninstall(self) -> None:
        """Delete instance overrides or restore originals captured at install."""
        if getattr(self._app, "render_frame", None) is self._render_wrapper:
            if self._had_instance_render:
                self._app.render_frame = self._original_render
            else:
                try:
                    delattr(self._app, "render_frame")
                except AttributeError:
                    pass
        if getattr(self._app, "request_exit", None) is self._exit_wrapper:
            if self._had_instance_exit:
                self._app.request_exit = self._original_exit
            else:
                try:
                    delattr(self._app, "request_exit")
                except AttributeError:
                    pass

    @property
    def installed(self) -> bool:
        """True while both instance attributes are this handle's wrappers."""
        return (
            getattr(self._app, "render_frame", None) is self._render_wrapper
            and getattr(self._app, "request_exit", None) is self._exit_wrapper
        )


def install(app: object, dispatcher: object) -> HookHandle:
    """Wrap app.render_frame and app.request_exit on the instance; idempotent per instance.

    Args:
        app: Live instance to hook.
        dispatcher: Dispatcher serviced per frame and shut down on exit.

    Returns:
        The HookHandle for this instance (existing one if already installed).
    """
    existing = getattr(getattr(app, "render_frame", None), "_favur_handle", None)
    if existing is not None:
        if existing.installed:
            if existing._dispatcher is dispatcher:
                return existing
            existing.uninstall()
        else:
            try:
                existing.uninstall()
            except Exception:  # noqa: BLE001, S110 -- best-effort cleanup
                pass
    handle = HookHandle(app, dispatcher)
    app.render_frame = handle._render_wrapper
    app.request_exit = handle._exit_wrapper
    return handle

"""Loop hook (Phase 2 Sprint 2 Task 10). Wraps the instance attributes render_frame and request_exit; src/game/app.py is frozen (I-5, ADR-205)."""

import sys

from src.instrumentation import _log

_HANDLE_ATTR = "_favur_dispatcher_hook"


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
        self._original_render = app.render_frame
        self._original_exit = app.request_exit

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
            self._original_exit()

        self._render_wrapper = render_wrapper
        self._exit_wrapper = exit_wrapper

    def uninstall(self) -> None:
        """Restore the original bound render_frame and request_exit on the instance."""
        if getattr(self._app, "render_frame", None) is self._render_wrapper:
            self._app.render_frame = self._original_render
        if getattr(self._app, "request_exit", None) is self._exit_wrapper:
            self._app.request_exit = self._original_exit
        if getattr(self._app, _HANDLE_ATTR, None) is self:
            delattr(self._app, _HANDLE_ATTR)

    @property
    def installed(self) -> bool:
        """True while the instance's render_frame is this handle's wrapper."""
        return getattr(self._app, "render_frame", None) is self._render_wrapper


def install(app: object, dispatcher: object) -> HookHandle:
    """Wrap app.render_frame and app.request_exit on the instance; idempotent per instance.

    Args:
        app: Live instance to hook.
        dispatcher: Dispatcher serviced per frame and shut down on exit.

    Returns:
        The HookHandle for this instance (existing one if already installed).
    """
    existing = getattr(app, _HANDLE_ATTR, None)
    if existing is not None:
        if existing.installed:
            if existing._dispatcher is dispatcher:
                return existing
            existing.uninstall()
        else:
            try:
                existing.uninstall()
            except Exception:
                pass
    handle = HookHandle(app, dispatcher)
    app.render_frame = handle._render_wrapper
    app.request_exit = handle._exit_wrapper
    setattr(app, _HANDLE_ATTR, handle)
    return handle

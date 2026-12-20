"""2048 instrumentation package (Phase 2). Stdlib only; activate() composition root (M4)."""

from __future__ import annotations

import os
import sys
import threading

from src.instrumentation import _log
from src.instrumentation.config.settings import (
    ConfigError,
    InstrumentationConfig,
    RunSeedError,
    parse_run_seed,
)
from src.instrumentation.core.model_port import ModelPort
from src.instrumentation.core.tools import CoreTools
from src.instrumentation.dispatcher.dispatcher import MainThreadDispatcher
from src.instrumentation.dispatcher.hook import install

__all__ = ["activate"]


def activate(app, environ=None, stderr=None):
    """Compose off-by-default instrumentation; return HookHandle or None.

    ``TAKETURN_RUN_SEED`` is parsed with ``parse_run_seed`` on every call,
    before the enablement check; when enabled, the parsed seed is passed as
    ``CoreTools(default_seed=...)`` so ``load_board`` seeds its spawn
    deterministically.

    Args:
        app: Live App instance to instrument when enabled.
        environ: Environment mapping; defaults to os.environ when None.
        stderr: Stream for the single refusal line; defaults to sys.stderr.

    Returns:
        HookHandle when enabled, otherwise None.

    Raises:
        SystemExit: Code 2 when a non-empty ``TAKETURN_RUN_SEED`` is not a
            decimal integer in range; exactly one refusal line is written to
            ``stderr``. ``SystemExit`` is not an ``Exception``, so it escapes
            the ``main.py`` guard and terminates the process.
        Exception: Any failure in ModelPort, CoreTools, MainThreadDispatcher,
            or install propagates to the caller; the main.py guard catches it
            and the game continues to app.run().
    """
    if environ is None:
        environ = os.environ
    if stderr is None:
        stderr = sys.stderr
    try:
        run_seed = parse_run_seed(environ)
    except RunSeedError as exc:
        _log.emit_line(stderr, "run seed refused: " + str(exc))
        raise SystemExit(2) from None
    try:
        config = InstrumentationConfig.from_env(environ)
    except ConfigError as exc:
        _log.emit_line(stderr, "disabled: " + str(exc))
        return None
    if not config.enabled:
        return None
    port = ModelPort(app)
    core = CoreTools(port, default_seed=run_seed)
    dispatcher = MainThreadDispatcher(core, owner_thread_id=threading.get_ident())
    handle = install(app, dispatcher)
    if config.mcp_enabled or config.ttic_enabled:
        try:
            from src.instrumentation.adapters import start_adapters

            adapter_set = start_adapters(config, dispatcher, app, stdout=sys.stdout, stderr=stderr)
            handle.adapters = adapter_set
        except Exception as exc:
            _log.emit_line(stderr, "adapters unavailable: " + type(exc).__name__)
    return handle

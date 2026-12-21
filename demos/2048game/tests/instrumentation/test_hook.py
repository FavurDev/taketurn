"""Instance-level loop hook tests (Phase 2 Sprint 2 Task 10, TDD red phase).

Tests ONLY — hook.py does not exist yet, so this suite must fail red.
"""

import threading

import pytest
from src.game.app import App
from src.instrumentation.core.model_port import ModelPort
from src.instrumentation.core.tools import CoreTools
from src.instrumentation.dispatcher.dispatcher import MainThreadDispatcher
from src.instrumentation.dispatcher.hook import HookHandle, install


class SpyRecorder:
    """Record an ordered list of event labels."""

    def __init__(self):
        """Initialise an empty call list."""
        self.calls = []

    def record(self, label):
        """Append one event label."""
        self.calls.append(label)


class SpyApp:
    """Duck-typed app double with instance-level render/exit attributes."""

    def __init__(self, recorder):
        """Bind plain recording functions as instance attributes."""
        self._recorder = recorder

        def render_frame():
            recorder.record("original_render")

        def request_exit():
            recorder.record("original_exit")

        self.render_frame = render_frame
        self.request_exit = request_exit


class SpyDispatcher:
    """Duck-typed dispatcher double over service_frame/shutdown."""

    def __init__(self, recorder):
        """Initialise counters and failure flags."""
        self._recorder = recorder
        self.service_calls = 0
        self.shutdown_calls = 0
        self.raise_on_service = False
        self.raise_on_shutdown = False
        self.raise_type = RuntimeError
        self.frame = 0

    def service_frame(self):
        """Record, optionally raise, then count one frame."""
        self.service_calls += 1
        self._recorder.record("service_frame")
        if self.raise_on_service:
            raise self.raise_type("boom")
        self.frame += 1
        return 0

    def shutdown(self):
        """Record, optionally raise."""
        self.shutdown_calls += 1
        self._recorder.record("shutdown")
        if self.raise_on_shutdown:
            raise self.raise_type("boom")


def test_hook_call_order():
    """Hooked render/exit record dispatcher call before the original."""
    # Arrange
    recorder = SpyRecorder()
    app = SpyApp(recorder)
    dispatcher = SpyDispatcher(recorder)
    handle = install(app, dispatcher)
    # Act
    app.render_frame()
    # Assert
    assert recorder.calls == ["service_frame", "original_render"]
    # Act
    recorder.calls = []
    app.request_exit()
    # Assert
    assert recorder.calls == ["shutdown", "original_exit"]
    handle.uninstall()


def test_hook_survives_service_error(capsys):
    """A raising service_frame still renders and emits exactly one log line."""
    # Arrange
    recorder = SpyRecorder()
    app = SpyApp(recorder)
    dispatcher = SpyDispatcher(recorder)
    dispatcher.raise_on_service = True
    handle = install(app, dispatcher)
    # Act
    app.render_frame()
    # Assert
    assert recorder.calls == ["service_frame", "original_render"]
    captured = capsys.readouterr().err
    lines = [line for line in captured.splitlines() if "favur2048: instrumentation" in line]
    assert len(lines) == 1
    assert "RuntimeError" in lines[0]
    assert "Traceback (most recent call last)" not in lines[0]
    handle.uninstall()


def test_hook_uninstall_and_idempotent_install(seeded_app):
    """Uninstall restores originals; second install returns the same handle."""
    # Arrange
    real_app = seeded_app
    class_render_before = App.render_frame
    class_exit_before = App.request_exit
    instance_render_before = real_app.render_frame
    instance_exit_before = real_app.request_exit
    dispatcher = SpyDispatcher(SpyRecorder())
    # Act
    handle = install(real_app, dispatcher)
    # Assert
    assert App.render_frame is class_render_before
    assert App.request_exit is class_exit_before
    assert real_app.render_frame is not instance_render_before
    assert real_app.request_exit is not instance_exit_before
    assert handle.installed is True
    # Act
    handle2 = install(real_app, dispatcher)
    # Assert
    assert handle2 is handle
    # Act
    handle.uninstall()
    # Assert
    assert real_app.render_frame == instance_render_before
    assert real_app.request_exit == instance_exit_before
    assert handle.installed is False
    assert App.render_frame is class_render_before
    assert App.request_exit is class_exit_before
    # Act
    handle.uninstall()
    # Assert
    assert handle.installed is False
    assert real_app.render_frame == instance_render_before
    # Arrange
    spy_recorder = SpyRecorder()
    spy_app = SpyApp(spy_recorder)
    spy_dispatcher = SpyDispatcher(spy_recorder)
    # Act
    spy_handle = install(spy_app, spy_dispatcher)
    spy_handle2 = install(spy_app, spy_dispatcher)
    # Assert
    assert spy_handle2 is spy_handle
    # Act
    spy_app.render_frame()
    # Assert
    assert spy_dispatcher.service_calls == 1
    spy_handle.uninstall()


def test_hook_install_reports_installed_before_attach():
    """A constructed-but-unattached handle reports installed False."""
    # Arrange
    recorder = SpyRecorder()
    app = SpyApp(recorder)
    dispatcher = SpyDispatcher(recorder)
    # Act
    handle = HookHandle(app, dispatcher)
    # Assert
    assert handle.installed is False
    # Act
    attached = install(app, dispatcher)
    # Assert
    assert attached.installed is True
    attached.uninstall()


def test_hook_exit_wrapper_survives_shutdown_error(capsys):
    """A raising shutdown still exits and emits exactly one log line."""
    # Arrange
    recorder = SpyRecorder()
    app = SpyApp(recorder)
    dispatcher = SpyDispatcher(recorder)
    dispatcher.raise_on_shutdown = True
    handle = install(app, dispatcher)
    # Act
    app.request_exit()
    # Assert
    assert recorder.calls == ["shutdown", "original_exit"]
    captured = capsys.readouterr().err
    lines = [line for line in captured.splitlines() if "favur2048: instrumentation" in line]
    assert len(lines) == 1
    assert "RuntimeError" in lines[0]
    handle.uninstall()


def test_app_run_services_once_per_frame(seeded_app):
    """Hooked headless App.run() services the dispatcher once per frame."""
    # Arrange
    n_frames = 10
    app = seeded_app
    port = ModelPort(app)
    core = CoreTools(port)
    enqueued = threading.Event()

    class _SignallingEvent:
        """Event wrapper signalling once submit() has enqueued its WorkItem."""

        def __init__(self):
            self._inner = threading.Event()

        def set(self):
            self._inner.set()

        def wait(self, timeout=None):
            enqueued.set()
            return self._inner.wait(timeout)

    dispatcher = MainThreadDispatcher(core, event_factory=_SignallingEvent)
    handle = install(app, dispatcher)
    frame_counter = [0]
    hooked_render = app.render_frame

    worker_result = [None]

    def worker():
        worker_result[0] = dispatcher.submit("get_state")

    thread = threading.Thread(target=worker, daemon=True)

    def counting_render():
        frame_counter[0] += 1
        if frame_counter[0] == 1:
            thread.start()
            assert enqueued.wait(2.0)
        hooked_render()
        if frame_counter[0] >= n_frames:
            app.request_exit()

    app.render_frame = counting_render
    # Act
    try:
        app.run()
    finally:
        thread.join(5.0)
        handle.uninstall()
        dispatcher.shutdown()
    # Assert
    assert dispatcher.frame == n_frames
    assert frame_counter[0] == n_frames
    assert app.running is False
    assert worker_result[0] is not None
    assert worker_result[0]["ok"] is True
    assert "board" in worker_result[0]["result"]
    assert "schema" in worker_result[0]["result"]
    assert not thread.is_alive()


@pytest.mark.parametrize("exc_type", [ValueError, OSError])
def test_hook_survives_service_error_parametrized(capsys, exc_type):
    """A non-RuntimeError service failure still renders with one log line."""
    # Arrange
    recorder = SpyRecorder()
    app = SpyApp(recorder)
    dispatcher = SpyDispatcher(recorder)
    dispatcher.raise_on_service = True
    dispatcher.raise_type = exc_type
    handle = install(app, dispatcher)
    # Act
    app.render_frame()
    # Assert
    assert recorder.calls == ["service_frame", "original_render"]
    captured = capsys.readouterr().err
    lines = [line for line in captured.splitlines() if "favur2048: instrumentation" in line]
    assert len(lines) == 1
    assert exc_type.__name__ in lines[0]
    assert "Traceback (most recent call last)" not in lines[0]
    handle.uninstall()


@pytest.mark.parametrize("exc_type", [ValueError, OSError])
def test_hook_exit_wrapper_survives_shutdown_error_parametrized(capsys, exc_type):
    """A non-RuntimeError shutdown failure still exits with one log line."""
    # Arrange
    recorder = SpyRecorder()
    app = SpyApp(recorder)
    dispatcher = SpyDispatcher(recorder)
    dispatcher.raise_on_shutdown = True
    dispatcher.raise_type = exc_type
    handle = install(app, dispatcher)
    # Act
    app.request_exit()
    # Assert
    assert recorder.calls == ["shutdown", "original_exit"]
    captured = capsys.readouterr().err
    lines = [line for line in captured.splitlines() if "favur2048: instrumentation" in line]
    assert len(lines) == 1
    assert exc_type.__name__ in lines[0]
    assert "Traceback (most recent call last)" not in lines[0]
    handle.uninstall()

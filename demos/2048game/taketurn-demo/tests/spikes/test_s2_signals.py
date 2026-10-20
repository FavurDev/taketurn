"""R2/R9 red-phase: SIGINT/SIGTERM handling and no-args help for s2 (AC-6, AC-24)."""

from __future__ import annotations


def test_sigint_stops_process_and_exits_130(monkeypatch) -> None:
    # Arrange (AC-6)
    import spikes._common as _c

    assert hasattr(_c, "_install_signal_handlers"), "_install_signal_handlers missing (red)"
    calls: list[str] = []

    def _cleanup() -> None:
        calls.append("stop")
        calls.append("shutdown")

    restore = _c._install_signal_handlers(_cleanup, {"SIGINT": 130, "SIGTERM": 143})
    try:
        # Act: simulate SIGINT delivery
        import signal as _sig

        handler = _sig.getsignal(_sig.SIGINT)
        assert handler is not None
        with __import__("pytest").raises(SystemExit) as ei:
            handler(_sig.SIGINT, None)
        # Assert
        assert calls == ["stop", "shutdown"], f"got {calls}"
        assert ei.value.code == 130
    finally:
        restore()


def test_sigterm_stops_process_and_exits_143(monkeypatch) -> None:
    # Arrange (AC-6)
    import spikes._common as _c

    assert hasattr(_c, "_install_signal_handlers"), "_install_signal_handlers missing (red)"
    calls: list[str] = []

    def _cleanup() -> None:
        calls.append("stop")
        calls.append("shutdown")

    restore = _c._install_signal_handlers(_cleanup, {"SIGINT": 130, "SIGTERM": 143})
    try:
        # Act
        import signal as _sig

        handler = _sig.getsignal(_sig.SIGTERM)
        with __import__("pytest").raises(SystemExit) as ei:
            handler(_sig.SIGTERM, None)
        # Assert
        assert calls == ["stop", "shutdown"]
        assert ei.value.code == 143
    finally:
        restore()


def test_no_args_prints_help(capsys, monkeypatch) -> None:
    # Arrange (AC-24)
    import spikes.s2_blackbox_attach as _s2

    def _boom(*a, **k):
        raise AssertionError("GameProcess must not be constructed on no-args")

    monkeypatch.setattr(_s2, "GameProcess", _boom, raising=False)
    # Act
    rc = _s2.main([])
    out = capsys.readouterr().out
    # Assert
    assert "usage" in out.lower(), f"no usage in: {out!r}"
    assert "--platform" in out or "platform" in out.lower()
    assert rc == 2


def test_help_flag_still_works() -> None:
    # Arrange (AC-24 edge)
    import spikes.s2_blackbox_attach as _s2
    import pytest as _pt

    # Act / Assert: argparse help path exits 0
    with _pt.raises(SystemExit) as ei:
        _s2.main(["--help"])
    assert ei.value.code == 0

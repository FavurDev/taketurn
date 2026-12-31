"""Gauntlet 9d99f518 checks on attach, error hints and the README."""

from __future__ import annotations

import re
from pathlib import Path
from unittest import mock


# TEST 4
def test_4_typescript_fixture_landmarks_and_csp() -> None:
    # Arrange
    html = Path("fixtures/ttic/typescript/index.html").read_text(encoding="utf-8")
    # Act
    has_landmarks = all(t in html for t in ("<header", "<footer", "<nav", "<main"))
    m = re.search(r'<meta[^>]*Content-Security-Policy[^>]*content="([^"]+)"', html)
    # Assert
    assert has_landmarks
    assert m is not None and "unsafe-inline" in m.group(1)


# TEST 11
def test_11_facade_attach_selector_dispatch() -> None:
    # Arrange
    from taketurn.facades.window_facade import WindowFacade

    facade = WindowFacade.__new__(WindowFacade)
    # Act
    with mock.patch.object(WindowFacade, "attach_window", return_value="sess-1") as m:
        sid = WindowFacade.attach(facade, title_contains="Calculator")
    # Assert
    assert sid == "sess-1"
    assert m.call_args is not None and m.call_args[1].get("title_contains") == "Calculator"


# TEST 12
def test_12_facade_attach_legacy_positional() -> None:
    # Arrange
    from taketurn.facades.window_facade import WindowFacade

    facade = WindowFacade.__new__(WindowFacade)
    fake_adapter = mock.MagicMock()
    facade._tt = mock.MagicMock()
    facade._tt._sessions.attach.return_value = "sess-9"
    facade._tt._window_registries = {}
    facade._attached_handles = {}
    # Act
    sid = facade.attach("win32", 1234, "0x1", fake_adapter)
    # Assert
    assert sid == "sess-9"


# TEST 13
def test_13_error_envelope_recovery_hint() -> None:
    # Arrange
    from taketurn.errors import WindowNotFoundError
    from taketurn.window.models import WindowSelector

    err = WindowNotFoundError(selector=WindowSelector(title_contains="Nonexistent"))
    # Act
    payload = err.envelope()
    # Assert
    assert "code" in payload and "message" in payload
    assert "recovery_hint" in payload and len(str(payload["recovery_hint"])) > 0


# TEST 14


# Test Area 6 README checks
def test_readme_quickstart_short_path() -> None:
    # Arrange
    text = Path("README.md").read_text(encoding="utf-8")
    # Act: quickstart uses high-level selector attach
    # Assert
    assert "attach(title_contains=" in text or "attach_window" in text
    # Updated for 1.0.0 README rewrite (commit ea37cb3): examples are linked by absolute https URLs.
    assert (
        "workflow_9" in text
        and "https://github.com/FavurDev/taketurn/blob/main/examples/workflow_9_ttic_reference.py"
        in text
    )


def test_readme_examples_intent_grouping() -> None:
    # Arrange
    text = Path("README.md").read_text(encoding="utf-8").lower()
    # Act / Assert: intent categories present
    assert "replay" in text and "instrument" in text
    assert "record" in text or "capture" in text

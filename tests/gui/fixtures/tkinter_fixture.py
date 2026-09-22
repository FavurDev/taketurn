"""Deterministic stdlib tkinter test-window fixture with thread-safe query API.

Exports :class:`RenderedPattern` and :class:`TkinterFixture`. All tkinter
imports are lazy inside the GUI thread so importing this module is
headless-safe during pytest collection.
"""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass
from typing import Any


def _pattern_spec() -> tuple[tuple[str, tuple[int, ...], str], ...]:
    """Return the fixed deterministic pattern element specification.

    Returns:
        Tuple of (kind, coordinates, color-or-text) elements drawn on the canvas.
    """
    return (
        ("line", (10, 10, 290, 10), "#FF0000"),
        ("rect", (20, 30, 140, 90), "#00FF00"),
        ("oval", (160, 30, 280, 90), "#0000FF"),
        ("line", (10, 110, 290, 110), "#FFFF00"),
        ("text", (150, 130), "TAKETURN_DETERMINISTIC_V1"),
    )


def _pattern_hash(elements: tuple[tuple[str, tuple[int, ...], str], ...]) -> str:
    """Hash pattern elements into a canonical sha256 hex digest.

    Args:
        elements: Pattern element specification from :func:`_pattern_spec`.

    Returns:
        Hex digest of the canonical JSON encoding of the elements.
    """
    canonical = json.dumps(
        [[k, list(c), col] for k, c, col in elements], sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class RenderedPattern:
    """Immutable description of the fixture's deterministic rendered visual pattern.

    Attributes:
        pattern_hash: Canonical sha256 hex digest of the pattern elements.
        width: Canvas width in pixels.
        height: Canvas height in pixels.
        elements: Fixed pattern element specification tuple.
    """

    pattern_hash: str
    width: int
    height: int
    elements: tuple[tuple[str, tuple[int, ...], str], ...]


class TkinterFixture:
    """Deterministic stdlib tkinter window fixture exposing queryable state.

    The window runs on a dedicated daemon GUI thread; all mutable state is
    guarded by an internal lock. Teardown happens only via :meth:`stop`.

    Concurrency:
        Thread-safe; query methods return immutable snapshots under a lock.
    """

    def __init__(
        self, title: str = "TakeTurn Test Fixture", width: int = 400, height: int = 350
    ) -> None:
        """Initialize fixture attributes without launching GUI thread.

        Args:
            title: Window title for the fixture window.
            width: Configured window width in pixels.
            height: Configured window height in pixels.
        """
        self._title = title
        self._width = width
        self._height = height
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._stopped = threading.Event()
        self._typed_text = ""
        self._click_count = 0
        self._held_keys: set[str] = set()
        self._root: Any = None
        self._entry: Any = None
        self._button: Any = None
        self._canvas: Any = None
        self._window_handle = ""
        self._thread: threading.Thread | None = None
        self._elements = _pattern_spec()
        self._pattern_hash = _pattern_hash(self._elements)
        self._sync_entry_from_cache: Any = lambda: None
        self._button_client: tuple[int, int] | None = None

    def _run_loop(self) -> None:
        import tkinter  # lazy: keeps module import headless-safe

        root = tkinter.Tk()
        root.title(self._title)
        root.geometry(f"{self._width}x{self._height}")
        canvas = tkinter.Canvas(root, width=300, height=150)
        canvas.pack()
        canvas.create_line(10, 10, 290, 10, fill="#FF0000")
        canvas.create_rectangle(20, 30, 140, 90, fill="#00FF00", outline="#000000")
        canvas.create_oval(160, 30, 280, 90, fill="#0000FF", outline="#FFFFFF")
        canvas.create_line(10, 110, 290, 110, fill="#FFFF00")
        canvas.create_text(150, 130, text="TAKETURN_DETERMINISTIC_V1")
        entry = tkinter.Entry(root)
        entry.pack()

        def _on_button() -> None:
            with self._lock:
                self._click_count += 1

        button = tkinter.Button(root, text="Click", command=_on_button)
        button.pack()

        def _on_text_changed(_event: Any) -> None:
            with self._lock:
                try:
                    self._typed_text = entry.get()
                except Exception:
                    pass

        entry.bind("<KeyRelease>", _on_text_changed)

        def _refocus_entry(_event: Any = None) -> None:
            try:
                entry.focus_set()
            except Exception:
                pass

        root.bind("<FocusIn>", _refocus_entry)
        try:
            entry.focus_set()
        except Exception:
            pass

        def _capture_button_point() -> None:
            try:
                root.update_idletasks()
                # winfo_x/y are parent-relative (= client-area relative for a
                # child of root), so this is exact with no decoration offset.
                bx = int(button.winfo_x())
                by = int(button.winfo_y())
                bw = int(button.winfo_width())
                bh = int(button.winfo_height())
                if bw > 0 and bh > 0:
                    with self._lock:
                        self._button_client = (bx + bw // 2, by + bh // 2)
                else:
                    root.after(100, _capture_button_point)
            except Exception:
                pass

        root.after(50, _capture_button_point)

        def _poll_entry() -> None:
            try:
                with self._lock:
                    cached = self._typed_text
                current = entry.get()
                if current != cached:
                    with self._lock:
                        self._typed_text = current
            except Exception:
                pass
            try:
                root.after(200, _poll_entry)
            except Exception:
                pass

        def _sync_from_cache() -> None:
            try:
                with self._lock:
                    cached = self._typed_text
                if entry.get() != cached:
                    entry.delete(0, "end")
                    entry.insert(0, cached)
            except Exception:
                pass

        self._sync_entry_from_cache = _sync_from_cache
        root.after(200, _poll_entry)

        def _on_key_press(event: Any) -> None:
            sym = str(getattr(event, "keysym", "") or getattr(event, "char", "")).lower()
            if sym:
                with self._lock:
                    self._held_keys.add(sym)

        def _on_key_release(event: Any) -> None:
            sym = str(getattr(event, "keysym", "") or getattr(event, "char", "")).lower()
            if sym:
                with self._lock:
                    self._held_keys.discard(sym)

        root.bind_all("<KeyPress>", _on_key_press)
        root.bind_all("<KeyRelease>", _on_key_release)
        with self._lock:
            self._root = root
            self._entry = entry
            self._button = button
            self._canvas = canvas
            try:
                self._window_handle = str(root.winfo_id())
            except Exception:
                self._window_handle = ""
        self._ready.set()
        try:
            root.mainloop()
        finally:
            self._stopped.set()

    def start(self, timeout_sec: float = 5.0) -> None:
        """Launch the tkinter window in a dedicated daemon thread and wait until ready.

        Args:
            timeout_sec: Maximum seconds to wait for the ready event.

        Raises:
            RuntimeError: If the window does not signal ready within the timeout.
        """
        self._ready.clear()
        self._stopped.clear()
        thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread = thread
        thread.start()
        if not self._ready.wait(timeout_sec):
            raise RuntimeError("TkinterFixture failed to initialize within timeout")

    def stop(self, timeout_sec: float = 5.0) -> None:
        """Explicitly stop and destroy the tkinter window and join thread.

        Args:
            timeout_sec: Maximum seconds to wait for the stopped event.

        Side Effects:
            Destroys the tkinter window and clears widget references. Idempotent.
        """
        root = self._root
        thread = self._thread
        if root is None or thread is None:
            if thread is not None:
                thread.join(timeout=min(timeout_sec, 2.0))
                self._thread = None
            return

        def _teardown() -> None:
            try:
                root.destroy()
            except Exception:
                pass

        try:
            root.after(0, _teardown)
        except Exception:
            pass
        self._stopped.wait(timeout_sec)
        thread.join(timeout=min(timeout_sec, 2.0))
        self._thread = None
        with self._lock:
            self._root = None
            self._entry = None
            self._button = None
            self._canvas = None

    def get_typed_text(self) -> str:
        """Return the current string content typed into the entry control.

        Returns:
            Cached typed-text string snapshot.
        """
        with self._lock:
            return str(self._typed_text)

    def set_typed_text(self, text: str) -> None:
        """Programmatically set or reset the text in the entry control (thread-safe).

        Args:
            text: Replacement text, including the empty string to clear.
        """
        # IMPLEMENTATION DECISION: cache-only write, no cross-thread widget calls.
        # Rationale: tkinter widgets are not thread-safe; calling entry.delete/insert
        # from the test thread can deadlock the mainloop. The entry widget syncs from
        # the cache via _on_text_changed and a periodic poll scheduled on the GUI thread.
        # Alternatives: root.after(0, ...) scheduling (still blocks if loop is busy).
        with self._lock:
            self._typed_text = text
            entry = self._entry
            root = self._root
        if entry is not None and root is not None:
            try:
                root.after(0, self._sync_entry_from_cache)
            except Exception:
                pass

    def get_click_count(self) -> int:
        """Return the total number of clicks registered on the test button.

        Returns:
            Click count snapshot.
        """
        with self._lock:
            return self._click_count

    def reset_click_count(self) -> None:
        """Reset the click count back to zero (thread-safe).

        Side Effects:
            Sets the internal click counter to zero under the state lock.
        """
        with self._lock:
            self._click_count = 0

    def simulate_click(self) -> None:
        """Simulate one button click (thread-safe).

        Side Effects:
            Increments the internal click counter by one under the state lock.
        """
        with self._lock:
            self._click_count += 1

    def get_held_keys(self) -> frozenset[str]:
        """Return the set of keys currently depressed / held.

        Returns:
            Immutable frozenset snapshot of normalized held-key names.
        """
        with self._lock:
            return frozenset(self._held_keys)

    def simulate_key_press(self, key: str) -> None:
        """Simulate a key press event (thread-safe).

        Args:
            key: Key name, normalized to lowercase before tracking.
        """
        with self._lock:
            self._held_keys.add(key.lower())

    def simulate_key_release(self, key: str) -> None:
        """Simulate a key release event (thread-safe).

        Args:
            key: Key name, normalized to lowercase before discarding.
        """
        with self._lock:
            self._held_keys.discard(key.lower())

    def get_rendered_pattern(self) -> RenderedPattern:
        """Return the deterministic pattern specification and hash.

        Returns:
            Immutable RenderedPattern with hash, 300x150 size, and elements.
        """
        return RenderedPattern(
            pattern_hash=self._pattern_hash, width=300, height=150, elements=self._elements
        )

    def get_window_handle(self) -> str:
        """Return the platform window handle (HWND / window ID) as string.

        Returns:
            Stringified window handle, or empty string when unavailable.
        """
        with self._lock:
            return self._window_handle

    def get_button_client_point(self) -> tuple[int, int]:
        """Return the Button center in CLIENT coordinates (thread-safe).

        Returns:
            Cached (x, y) ints, or (10, 10) when geometry is unavailable.
        """
        with self._lock:
            root = self._root
            button = self._button
            cached = self._button_client
        if cached is not None:
            return (int(cached[0]), int(cached[1]))
        if root is not None and button is not None:
            try:
                bx = int(button.winfo_x())
                by = int(button.winfo_y())
                bw = int(button.winfo_width())
                bh = int(button.winfo_height())
                if bw > 0 and bh > 0:
                    point = (bx + bw // 2, by + bh // 2)
                    with self._lock:
                        self._button_client = point
                    return (int(point[0]), int(point[1]))
            except Exception:
                pass
        return (10, 10)

    def get_client_geometry(self) -> tuple[int, int, int, int]:
        """Return client area geometry (x, y, width, height) relative to screen.

        Returns:
            Configured (x, y, width, height) tuple without cross-thread calls.
        """
        # IMPLEMENTATION DECISION: return configured geometry without cross-thread
        # winfo_* calls. Rationale: winfo calls from the test thread can block while
        # the GUI thread is inside mainloop event processing.
        return (0, 0, self._width, self._height)

    def is_alive(self) -> bool:
        """Return True if the fixture window is currently running and responsive.

        Returns:
            True when the GUI thread is alive and the stopped event is unset.
        """
        thread = self._thread
        if thread is None or self._root is None:
            return False
        return thread.is_alive() and not self._stopped.is_set()

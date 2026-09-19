# TakeTurn v1 Public Python API Sketch — Phase 1 Sprint 5 Task 1

**Phase**: 1 | **Sprint**: 5 | **Date**: 2026-09-19
**Status**: Design sketch (non-binding per ADR-013; no implementation)
**Sources**: SOW-REQ-027, SOW-REQ-003, architecture 17 interface contracts, taketurn-design.md ch.7, TTIC v1 (SOW/architecture description; protocol/ttic-v1.md transport provisional), windows/linux platform reports, MCP 2026-07-28 lock
**Docs only**: no code under src/.

## 1. Non-Binding Notice

This sketch is a design document, not implementation. Phase 2 implements the library. Names, signatures, and defaults below are the starting point for Phase 2; Phase 2 may refine them with an ADR.

## 2. Design Decisions

### D1. Facade root
**Value**: `TakeTurn(storage_root: Path)` — single entry point; owns session registry, connection registry, storage layout.
**Type**: class
**Usage**: `tt = TakeTurn(storage_root=Path("runs/"))`; all work flows through `tt.*`.

### D2. Identity newtypes
**Value**: `SessionId = NewType("SessionId", str)`, `ConnectionId = NewType("ConnectionId", str)`, `WindowHandle = NewType("WindowHandle", int)`
**Type**: string / int newtypes
**Usage**: every operation takes an explicit id; handles are opaque across platforms (HWND on Windows, X11 Window id on X11).

### D3. Session-ID-routed operations
**Value**: every operation service method takes `session_id: SessionId` as its first parameter after self.
**Type**: string
**Usage**: `tt.window.bounds(session_id, handle)`, `tt.observe.capture(session_id)`, `tt.instrument.read(session_id, key)`.

### D4. Timing primitive
**Value**: `OperationTiming(deadline_ms: int = 5000, poll_interval_ms: float = 50.0)`
**Type**: number defaults
**Usage**: passed as `timing=` kwarg on every blocking/waiting call; replaces ad-hoc sleeps.

### D5. Platform capabilities gate
**Value**: `PlatformCapabilities(capture_gdi: bool, capture_accelerated: bool, enumerate: bool, focus_retry_max: int = 5, focus_retry_interval_ms: int = 100)`
**Type**: bool/int record
**Usage**: `tt.capabilities.current()` returns evidence-backed flags: Windows `capture_gdi=True` (BitBlt 19.61 ms OK), `capture_accelerated=False` (NEGATIVE_RESULT), X11 `enumerate=True`, Wayland `enumerate=False` (BLOCKED). Unsupported paths raise `UnsupportedPlatformError`, never silently stubbed.

### D6. No platform adapters in recommended API
**Value**: `PlatformAdapter`, `WindowsAdapter`, `LinuxX11Adapter` are internal only and absent from README workflows.
**Type**: enum (visibility rule)
**Usage**: users never import adapter classes; platform selection is automatic via capabilities.

## 3. Facade Surface

```python
from pathlib import Path
from taketurn import TakeTurn  # Phase 2 target; sketch only

tt = TakeTurn(storage_root=Path("runs/"))
tt.sessions        # SessionRegistry: create/close/list
tt.connections    # InstrumentationConnectionRegistry: open/close/list
tt.window         # WindowService: enumerate, bounds, focus
tt.observe        # ObservationService: capture, frame stream
tt.instrument     # InstrumentationService: read/state via MCP or TTIC
tt.interactions   # InteractionService: click, type, key, wait
tt.runs           # RunService: record/replay sessions to storage_root
tt.regression     # RegressionService: generate pytest files from runs
tt.capabilities   # CapabilitiesService: current() -> PlatformCapabilities
```

## 4. Operation Signatures (sketch)

```python
# sessions
create_session(self, target: str, timing: OperationTiming = OperationTiming()) -> SessionId
close_session(self, session_id: SessionId) -> None
# connections
open_connection(self, session_id: SessionId, transport: str) -> ConnectionId  # transport: "mcp" | "ttic"
# window
enumerate_windows(self, session_id: SessionId) -> list[WindowInfo]
window_bounds(self, session_id: SessionId, handle: WindowHandle) -> Rect
focus_window(self, session_id: SessionId, handle: WindowHandle, timing: OperationTiming = OperationTiming()) -> None
# observe
capture(self, session_id: SessionId) -> Frame
# instrument
read_state(self, session_id: SessionId, key: str) -> str
# interactions
click(self, session_id: SessionId, x: int, y: int) -> None
type_text(self, session_id: SessionId, text: str) -> None
press_key(self, session_id: SessionId, key: str) -> None
wait_for(self, session_id: SessionId, predicate: str, timing: OperationTiming = OperationTiming()) -> None
# runs
record(self, session_id: SessionId, name: str) -> Path
replay(self, session_id: SessionId, run: Path) -> ReplayReport
# regression
generate_pytest(self, run: Path, out: Path) -> Path
```

Errors: `SessionNotFoundError`, `ConnectionNotFoundError`, `UnsupportedPlatformError`, `TimeoutError`, `InstrumentationError`. Cleanup is per-session and idempotent.

## 5. Four README Workflow Examples (referenced)

1. **Uninstrumented control/observation** (`README workflow 1`): create session, enumerate, focus (5x100 ms retry), capture (GDI), click/type, record run. No connection opened.
2. **Real MCP** (`README workflow 2`): `open_connection(session_id, "mcp")` over Streamable HTTP (primary) or stdio (fallback) per 2026-07-28 lock; `read_state` via MCP tools; combined with physical input in one deterministic run.
3. **TTIC** (`README workflow 3`): `open_connection(session_id, "ttic")` over loopback WebSocket JSON-RPC `taketurn/register`; `read_state` via TTIC; transport marked provisional pending protocol/ttic-v1.md reconciliation.
4. **Generated pytest regression** (`README workflow 4`): `generate_pytest(run, out)` emits a stdlib+pytest file that replays input, re-captures, and asserts pixel/state equality.

## 6. M4 Verification Cases 1-3 Coverage

- **Case 1 (API covers SOW-REQ-027 areas)**: control (D3 click/type/press), observation (capture), instrumentation (open_connection mcp|ttic + read_state), recording (runs.record), replay (runs.replay), regression (generate_pytest) — each maps to a signature in Section 4.
- **Case 2 (session/connection registries explicit)**: `tt.sessions` and `tt.connections` are first-class surfaces; every op carries `session_id`; connections are opened per session with explicit `transport` value.
- **Case 3 (workflows executable in principle from README)**: the four workflows in Section 5 each list the exact call sequence a README reader follows; no adapter imports appear in any sequence.

## 7. Cross-Check Flags (probe evidence)

- Windows GDI BitBlt capture retained (OK, 19.61 ms mean).
- Hardware-accelerated capture signature marked unsupported (`capture_accelerated=False`, NEGATIVE_RESULT) — Phase 2 must not promise it.
- Wayland enumeration marked unsupported (BLOCKED) — X11 path only.
- Focus retry defaults fixed at 5 attempts, 100 ms interval (FocusManager pattern).
- UIPI/elevation limit surfaced via `InstrumentationError`, not silent pass.

## 8. Out of Scope (v1 exclusions retained)

OCR, semantic visual interpretation, intent inference, mobile/remote automation, DOM/accessibility, macOS, historical MCP, MCP Tasks, DSL, application-side SDKs. Stdlib-only plus pytest; Python 3.13; sync-first API.

# TakeTurn — Design and Implementation Reference

> **Role of this document:** This is the detailed design/reference companion to `sow.md`. It preserves protocol, API, sequence, MCP/TTIC, consumer-integration, regression-generation, risk, and implementation detail that would make the validator-bound SOW unnecessarily cumbersome. Where `sow.md` and this document conflict, `sow.md` is authoritative for project scope and acceptance; this document is authoritative only where `sow.md` explicitly delegates design detail.


**Version:** 1.4  
**Date:** September 17, 2026  
**Status:** Draft for Review

---

## Project Instructions

You are implementing **TakeTurn**, a standalone Python library distributed as `taketurn`. This repository must be understandable, buildable, testable, and maintainable without access to any private parent codebase or undocumented external implementation. The SOW, this design reference, public protocol specifications, public operating-system documentation, and normal package dependencies are the complete implementation basis.

Keep these facts in mind throughout implementation:

- TakeTurn is a **standalone library and product**. Its architecture must not depend on knowledge of any particular caller.
- Use Python 3.13, Poetry, Loguru where library logging is useful, pytest, and mypy.
- The public API is the primary integration boundary. Consumers must not need private adapters or repository internals.
- The library must remain application-language agnostic. The target application may be C#, C++, Python, TypeScript/JavaScript, Java, Go, Rust, or another language.
- The target application must **not** be required to link, import, embed, or otherwise depend on the TakeTurn Python package. Instrumentation is always out-of-process and protocol-based.
- Application instrumentation is optional. TakeTurn must support uninstrumented black-box interaction, real MCP servers as a client, and the smaller TakeTurn Instrumentation Contract (TTIC).
- Do not invent a user-facing scripting language or DSL. Interaction sequences are internal typed operations and serialized records; callers use ordinary Python APIs.
- Safety remains target-window scoped by default. Arbitrary global desktop automation is not the goal.
- Creating a session around a newly started target and attaching to an already-running target are both supported. Session close/detach never terminates or restarts the SUT; process lifecycle is outside TakeTurn's test semantics.
- Concurrency is a v1 architectural requirement. Multiple independent sessions may be active simultaneously and must not share mutable session state.
- A central session registry is the routing authority. Every runtime operation that acts on a target requires an explicit `session_id`; there is no implicit global current session.
- MCP connection definitions are created programmatically and may persist independently of active sessions for later reuse.
- TakeTurn-owned persistent data is rooted under one caller-configurable `storage_root`; run packages, connection definitions, session metadata, and internal schema/protocol records live beneath it.
- Cancellation and cleanup are correctness-critical: they are session-scoped, idempotent, release only that session's held input/resources, finalize its run package, and must never terminate the SUT or disturb another active session.
- Every recorded run produces an inspectable run package with a monotonic timeline, metadata, concrete operations, observations, instrumentation records, and video/frame evidence when available.
- Executable operations use one optional timing contract: `before_ms=0` and `after_ms=0`. Instrumentation calls are blocking request/response operations in v1.
- TakeTurn v1 explicitly supports Windows and Linux. macOS, OCR, semantic visual interpretation, intent inference/persistence, mobile/remote-machine automation, DOM/accessibility intelligence, historical MCP compatibility, and MCP Tasks are outside the v1 boundary.

## Table of Contents

1. [Executive Summary](#1-executive-summary)
2. [Core Architectural Decisions](#2-core-architectural-decisions)
3. [Pre-Implementation Discovery and Validation](#3-pre-implementation-discovery-and-validation)
4. [System Architecture](#4-system-architecture)
5. [Package and Module Structure](#5-package-and-module-structure)
6. [Feature Specifications](#6-feature-specifications)
   - 6.1 Runtime Foundation and Models
   - 6.2 Window Discovery, Ownership, and Management
   - 6.3 Window Observation
   - 6.4 Window Input Control
   - 6.5 Application Session Lifecycle
   - 6.6 Instrumentation Provider Framework
   - 6.7 TakeTurn Instrumentation Contract
   - 6.8 Interaction Sequence Capture and Execution
   - 6.9 Run Packages, Artifacts, and Recording
   - 6.10 Interaction Persistence and Replay
   - 6.11 Regression Test Generation
   - 6.12 Public Integration Surface
   - 6.13 Diagnostics and CLI
7. [Public Python API](#7-public-python-api)
8. [Instrumentation Providers and Protocols](#8-instrumentation-providers-and-protocols)
9. [Interaction Sequence Model](#9-interaction-sequence-model)
10. [Public Interaction API Patterns](#10-public-interaction-api-patterns)
11. [Generated Regression Test Contract](#11-generated-regression-test-contract)
12. [Consumer and Instrumentation Authoring Guidance](#12-consumer-and-instrumentation-authoring-guidance)
13. [Safety and Security](#13-safety-and-security)
14. [Limitations and Non-Goals](#14-limitations-and-non-goals)
15. [Common Failures and Gotchas](#15-common-failures-and-gotchas)
16. [Error Handling Strategy](#16-error-handling-strategy)
17. [Configuration](#17-configuration)
18. [Testing Requirements](#18-testing-requirements)
19. [Implementation Phases](#19-implementation-phases)
20. [Acceptance Criteria Summary](#20-acceptance-criteria-summary)
21. [Appendices](#21-appendices)

---

# 1. Executive Summary

## 1.1 Purpose

TakeTurn provides one reusable Python runtime for controlling, observing, instrumenting, recording, replaying, and regression-testing running desktop applications. It is designed as independent developer infrastructure: callers interact with it exclusively through public Python APIs, while target applications remain completely independent of the TakeTurn package.

The library supports two complementary forms of application testing.

### Black-box interaction

TakeTurn controls and observes the real application window without requiring any application integration. Typical operations include keyboard and mouse input, focus-aware window interaction, screenshot capture, coordinate/grid/crop observations, timing-controlled interactions, run recording, and process/window health checks. This path must work for completely uninstrumented applications.

### Instrumented interaction

When a target application exposes an instrumentation endpoint, TakeTurn can additionally discover semantic capabilities, invoke application-defined operations, and read structured state. Two providers are supported behind one normalized API:

1. **Real MCP client support** — connect to an existing MCP server exposed by an editor, engine plugin, design tool, or other MCP-enabled application.
2. **TakeTurn Instrumentation Contract (TTIC)** — connect to a lightweight application-side bridge using MCP-aligned JSON-RPC method names and schemas over a TakeTurn-defined WebSocket transport. TTIC is intentionally smaller than MCP and is not advertised as a conforming MCP server.

Instrumentation does **not** replace physical user input or screenshots. It supplements black-box interaction with deterministic setup and semantic verification.

## 1.2 Primary Use Case

A Python consumer should be able to create or attach a session, optionally bind instrumentation, execute a deterministic interaction, collect evidence, and inspect semantic state:

```python
turn = TakeTurn(storage_root='.taketurn')
session_id = turn.sessions.attach(window_title='Example Game')

with turn.interactions.capture(session_id=session_id, name='main-menu-start') as run:
    run.instrument.call('change_scene', {'scene': 'menu'})
    run.window.click_percent(x=0.5, y=0.5, after_ms=250)
    run.observe.take_screenshot(label='after-menu-click')
    run.instrument.call('get_state', {'path': 'current_scene'})
```

The interaction executes according to TakeTurn's explicit timing model, not according to delays between caller API invocations. Its run package contains a monotonic timeline, concrete operations, screenshots/frames, instrumentation request/results, errors/warnings, and video when available.

A caller may later promote selected behavior into ordinary Python/pytest regression tests. Generated tests use the same public TakeTurn runtime rather than copied OS automation code.

## 1.3 Regression Test Goal

The key regression-testing requirement is **repeatability and stability**. Generated tests should prefer deterministic semantic assertions where instrumentation exists, while still exercising the real physical interaction path when that behavior is under test. Readability and hand-editability are useful but secondary to reliable replay and diagnostics.

The target repository controls its own TakeTurn dependency version through its normal package lock. TakeTurn does not attempt to embed compatibility ranges into generated tests. Persisted TTIC protocol versions and run/sequence schema versions are separate concerns and must be explicitly versioned.

## 1.4 Project Objectives

1. Provide a standalone Python 3.13 package for Windows and Linux.
2. Support both creation of sessions around newly started targets and attachment to already-running applications.
3. Route all runtime operations through explicit `session_id` values and expose active-session enumeration.
4. Provide robust window discovery, focus, targeted keyboard/mouse input, screenshot observation, and coordinate handling.
5. Support Direct3D/hardware-accelerated Windows applications and representative Linux desktop environments through platform adapters rather than assuming generic automation is sufficient.
6. Provide a persistent connection registry for programmatically configured MCP endpoints.
7. Support MCP `2026-07-28` as a real client, limited to instrumentation-relevant tools/resources and current transports needed by v1.
8. Define TTIC as a small, versioned, language-neutral, MCP-aligned JSON-RPC contract over an outbound application-to-TakeTurn WebSocket connection.
9. Demonstrate TTIC without TakeTurn/Python bindings in C#, C++, Python, TypeScript/JavaScript, Java, Go, and Rust reference fixtures.
10. Keep instrumentation semantics application-defined; TakeTurn provides protocol and normalization, not a universal application model.
11. Capture deterministic interaction sequences without a user-facing DSL.
12. Apply common `before_ms` and `after_ms` timing semantics to executable operations.
13. Make ordinary instrumentation calls synchronous barriers: request, final response or timeout, then continuation. MCP Tasks are outside v1.
14. Produce an inspectable run package for every recorded interaction, successful or failed.
15. Support replay and schema-drift diagnostics.
16. Generate stable Python/pytest regression tests using only public TakeTurn APIs.
17. Treat multi-session concurrency, isolation, cancellation, and cleanup as core correctness requirements.
18. Provide a recommended instrumentation baseline for application authors without requiring domain-specific tool/resource names.

## 1.5 Critical Success Criteria

| Criterion | Description | Validation |
|---|---|---|
| Standalone package | `taketurn` installs, imports, and operates from its own declared dependencies | isolated package test |
| Public API boundary | documented consumers use only public TakeTurn APIs | API contract/examples test |
| Black-box support | uninstrumented GUI apps can be controlled and observed | GUI E2E test |
| Windows/Linux support | required capability matrix passes on both supported operating systems | platform CI/E2E |
| Real MCP client | TakeTurn connects to a current MCP server and lists/calls tools and reads resources | MCP integration test |
| TTIC instrumentation | native/browser app connects outward, authenticates, advertises tools/resources, and accepts calls | protocol integration test |
| Provider normalization | real MCP and TTIC expose one stable instrumentation API | provider contract tests |
| Explicit routing | every target operation uses a session ID and active sessions can be listed | session tests |
| Concurrency | independent sessions operate simultaneously without state/resource collision | concurrency E2E |
| Deterministic timing | recorded timing is controlled by operation parameters, not caller latency | timing tests |
| Run packages | every recorded run yields complete inspectable evidence | artifact E2E |
| Replay | persisted sequence can be replayed with drift diagnostics | replay E2E |
| Regression generation | generated pytest runs from normal project dependencies and fails on an intentional regression | generated-test E2E |
| Safety | input remains scoped to the intended registered window by default | safety suite |
| Failure cleanup | held input/resources are released after failure, cancel, or timeout without affecting another session | cleanup/concurrency suite |
| Cross-language TTIC | seven reference fixtures pass one shared TTIC contract suite | reference-fixture tests |

## 1.6 Primary Deliverables

- Standalone `taketurn` Python package and typed public API.
- Configurable `storage_root` and persistent connection/session/run stores.
- Session registry with create, attach, list-active, inspect, and close/detach behavior.
- Windows and Linux window-discovery/input/observation adapters.
- Real MCP client provider targeting MCP `2026-07-28`.
- TTIC loopback WebSocket host/connection manager plus versioned protocol specification and JSON schemas.
- Seven language-neutral TTIC reference fixtures.
- Interaction capture/execution, result/timeline, persistence, replay, and drift-detection services.
- Playwright-inspired run artifacts with screenshots, structured traces, instrumentation records, and video/frame evidence when available.
- Regression-test generator for ordinary Python/pytest.
- Diagnostics/CLI utilities for sessions, connections, capabilities, runs, and protocol health.
- Unit, protocol, integration, real-GUI, concurrency, MCP, TTIC, and generated-test E2E coverage.
- Standalone documentation for Python consumers and for application authors implementing instrumentation.

# 2. Core Architectural Decisions

## 2.1 TakeTurn Owns Its Runtime Behavior

TakeTurn is the sole implementation of its window, observation, instrumentation, sequence, storage, and replay behavior. Consumers integrate through public APIs rather than copying low-level OS automation code.

```text
Python consumer / pytest / automation system
                  │
                  ▼
               taketurn
                  │
        ┌─────────┴─────────┐
        ▼                   ▼
  Window/OS runtime   Instrument providers
```

## 2.2 No User-Facing DSL

TakeTurn must not introduce a custom authoring language such as `HOLD W 1000` or `CLICK CENTER`. Callers use ordinary Python methods. The runtime may serialize typed operations internally for recording/replay, but that representation is not the preferred authoring interface.

## 2.3 Instrumentation Is Optional

Uninstrumented applications remain testable through window input and observation. Instrumentation adds semantic setup/state access but is not a prerequisite for the core library.

## 2.4 Instrumentation Is a Side Channel, Not an Input Replacement

Real user behavior remains physical through the window subsystem. Instrumentation is primarily for deterministic setup, state inspection, fixture loading, and project-specific test hooks. Do not require instrumented applications to duplicate screenshot capture or OS input injection over TTIC/MCP.

## 2.5 One Instrumentation API, Multiple Providers

The public instrumentation model normalizes tool discovery/calls and resource discovery/reads. The underlying provider may be real MCP or TTIC. Provider normalization covers schemas, results, errors, metadata, timeouts, and replay fingerprints; application semantics remain entirely application-defined.

## 2.6 Session IDs Are the Routing Boundary

A central registry owns session identity. Runtime calls that act on a target require an explicit `session_id`; there is no implicit process-wide current target. This makes concurrency, diagnostics, run ownership, and external API integration unambiguous.

## 2.7 Sequence Construction and Execution Are Separate

Captured operations are recorded first and then executed locally in deterministic order. The time spent by a caller deciding or issuing API calls is not interaction timing. Only explicit operation timing (`before_ms`, operation duration, `after_ms`, provider timeout) affects execution.

## 2.8 Interaction Runs Always Produce Evidence

Recorded runs produce structured step results, a monotonic timeline, observations, instrumentation request/results, warnings/errors, and configured recording artifacts. Evidence exists for successful as well as failed runs.

## 2.9 Persisted Regression Tests Are Ordinary Python

Generated tests are normal Python/pytest using the public TakeTurn API. A versioned sequence record may be retained for exact replay/provenance, but tests do not require a proprietary scripting language.

## 2.10 Safety and Cleanup Apply Everywhere

Window ownership checks, input cleanup, redaction, session isolation, and cancellation semantics apply equally to direct calls, sequence execution, CLI usage, and generated tests. Cleanup must be idempotent and must never terminate the SUT merely because a TakeTurn session closes.

## 2.11 Prefer Simplicity Over MCP Backward Compatibility

V1 targets MCP `2026-07-28` only, using the official current Python SDK when viable. Support Streamable HTTP and stdio where required. Do not implement deprecated HTTP+SSE, historical session-era compatibility, or MCP Tasks unless a later scope explicitly adds them.

## 2.12 Application-Side Independence Is Non-Negotiable

A target application may implement TTIC or expose MCP in any language/runtime. It must never be required to import TakeTurn. TTIC is intentionally a small protocol contract rather than a family of TakeTurn language SDKs.

# 3. Pre-Implementation Discovery and Validation

Before committing to platform implementations, complete focused discovery against public APIs, representative applications, and the chosen MCP SDK. These spikes exist to validate the design, not to locate private code in another product.

## 3.1 Windows Platform Validation

Prove and document:

```text
window enumeration and stable identity
client/window/screen coordinate conversion
foreground/focus behavior
DPI scaling and multi-monitor behavior
keyboard press/down/up and hotkeys
mouse click/move/drag/scroll
held-input cleanup
window-focused screenshot capture
hardware-accelerated/Direct3D capture
behavior with elevated/non-elevated targets
```

Record the exact Win32/native APIs or dependencies selected, their limitations, and real E2E fixtures that prove them.

## 3.2 Linux Platform Validation

Select and document supported Linux desktop/session assumptions for v1. Prove window enumeration, target identity, coordinate handling, input injection, screenshot capture, focus behavior, and cleanup on representative environments. Explicitly document capability differences caused by X11, Wayland, compositor/security restrictions, headless CI, or desktop-session availability. Unsupported combinations must fail with typed capability errors rather than silent partial behavior.

## 3.3 Direct3D and Native-Window Spike

After the baseline window API exists, validate the actual API against a representative Direct3D/native window. Prove targeted input, observation, focus, timing, cleanup, and per-run recording. Simple Tk/Pygame fixture success is insufficient evidence for game/native compatibility.

## 3.4 Browser TTIC Spike

Build a minimal browser application that connects outward to TakeTurn's loopback TTIC WebSocket. Validate token/session binding, Origin handling, CSP/mixed-content constraints, reconnect behavior, `tools/list`, `tools/call`, optional resources, browser reload, and clean detach. Determine whether common HTTPS development setups require `wss://`, a proxy, or documented exceptions.

## 3.5 MCP Ecosystem Spike

Verify the official Python MCP SDK against MCP `2026-07-28` and at least one real third-party MCP integration. Record supported transports, authentication requirements, protocol negotiation behavior, tool/resource result shapes, error mapping, and whether the SDK can be constrained to the intended protocol revision without accidental legacy fallback.

The discovery report must answer:

1. Can TakeTurn operate as a strict current-version MCP client with the official SDK?
2. Which existing integrations expose Streamable HTTP versus stdio?
3. Which require OAuth, bearer tokens, custom headers, or companion bridge processes?
4. How are unsupported Tasks/input-required/subscription behaviors surfaced safely?
5. Can tool/resource schemas change dynamically, and how should replay fingerprints detect drift?
6. What connection identity metadata can be recorded without assuming the endpoint maps one-to-one to a physical window/process?

## 3.6 Main-Thread Instrumentation Spike

Implement a minimal TTIC endpoint in at least one native/game-style fixture. Verify that network callbacks can marshal semantic operations onto the application's required main/game/UI thread and return a bounded synchronous response. Document timeout and cancellation behavior.

## 3.7 Timing and Cancellation Spike

Using the actual public API, exercise `before_ms`, `after_ms`, key-down/key-up holds, screenshots, blocking instrumentation calls, cancellation during each operation family, and timeout cleanup. Prove that caller-side issuance latency does not become recorded interaction timing and that cleanup is session-scoped and idempotent.

## 3.8 Multi-Session Concurrency Spike

Run at least two independent sessions simultaneously, including one instrumentation-heavy target and one physical-window target. Prove independent artifacts, locks, held-input ownership, cancellation, connection state, and session closure. Cancelling one must not alter the other's input/provider/run state.

## 3.9 Generated-Test Isolation Spike

Generate a minimal pytest from a recorded interaction. Run it in a clean environment containing only TakeTurn, pytest, and the SUT's declared dependencies. Verify pass behavior, introduce a deliberate regression, rerun unchanged test code, and verify failure with useful run artifacts.

## 3.10 Required Discovery Outputs

Produce repository-local reports under a standalone path such as:

```text
docs/discovery/windows-platform.md
docs/discovery/linux-platform.md
docs/discovery/mcp-2026-07-28.md
docs/discovery/browser-ttic.md
docs/discovery/native-threading.md
docs/discovery/concurrency-and-cleanup.md
```

Update this design if a spike invalidates an assumed API or scope boundary before later phases continue.

# 4. System Architecture

## 4.1 High-Level Architecture

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ Consumers                                                                    │
│ Python consumers / pytest / custom automation / CLI                          │
└──────────────────────────────────┬───────────────────────────────────────────┘
                                   ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│ TakeTurn runtime                                                              │
│                                                                              │
│ Config(storage_root)  SessionRegistry  ConnectionRegistry  RunStore           │
│ WindowService         ObserveService   InstrumentService   InteractionService │
└──────────────────────────────────┬───────────────────────────────────────────┘
                                   │ explicit session_id on every runtime call
                 ┌─────────────────┴──────────────────┐
                 ▼                                    ▼
┌──────────────────────────────────────┐  ┌────────────────────────────────────┐
│ Window / OS Runtime                  │  │ Instrumentation Runtime            │
│ Windows + Linux adapters             │  │ McpInstrumentProvider             │
│ input / capture / safety             │  │ TticWebSocketProvider             │
└──────────────────────────────────────┘  └────────────────────────────────────┘
```

The target application never imports TakeTurn. Real MCP endpoints are registered and connected programmatically. TTIC applications implement the small protocol in their own language/runtime and connect outward to TakeTurn.

## 4.2 Session Registry and Explicit Routing

A session is a TakeTurn routing/ownership record, not a Python object that implicitly becomes the current target. The central `SessionRegistry` provides:

```text
create(...) -> session_id
attach(...) -> session_id
list_active() -> list[SessionSummary]
get(session_id) -> SessionRecord
close(session_id) -> None
```

Every runtime operation requires an explicit session ID. A session may bind a window/process identity and zero or more instrumentation connections. Session state includes held-input ownership, TTIC token where applicable, active run IDs, synchronization/cancellation state, and capability metadata. Closing a session detaches TakeTurn and releases TakeTurn-owned resources only; it never restarts, kills, or otherwise terminates the SUT.

## 4.3 Persistent Connection Registry

MCP connection definitions exist independently from sessions. A caller can programmatically register/connect, list, inspect, reconnect, and remove named MCP endpoints. Definitions persist beneath `storage_root/connections/`; secret material must be injected/stored through an explicitly documented secure path and must never be copied into normal logs or run packages. Sessions bind to connection IDs when they need semantic instrumentation.

TTIC connections are session-bound because their token/identity is generated for a specific TakeTurn session, but protocol metadata and negotiated TTIC version are still recorded under TakeTurn storage.

## 4.4 Relationship to Consumers and Generated Tests

All consumers use the same public, session-ID-routed services. TakeTurn makes no assumptions about whether the caller is a test suite, CLI, IDE integration, automation system, or custom Python application.

```text
consumer code
    │
    ▼
taketurn.window.click(session_id=...)
taketurn.observe.take_screenshot(session_id=...)
taketurn.instrument.call(session_id=..., instrument_id=...)
```

Generated tests use the same APIs. The target repository's dependency lock controls the installed TakeTurn version; generated tests do not embed a second compatibility-range mechanism. No consumer-specific adapter is part of TakeTurn's required architecture.

# 5. Package and Module Structure

Recommended initial structure:

```text
src/taketurn/
    __init__.py
    py.typed

    models/
        __init__.py
        application.py
        windows.py
        observations.py
        controls.py
        artifacts.py
        sequence.py
        instrumentation.py
        errors.py

    sessions/
        __init__.py
        registry.py
        models.py
        create.py
        attach.py
        lifecycle.py

    connections/
        __init__.py
        registry.py
        models.py
        persistence.py

    storage/
        __init__.py
        manager.py
        paths.py

    windows/
        __init__.py
        registry.py
        locator.py
        bounds.py
        coordinates.py
        controller.py
        safety.py

    observe/
        __init__.py
        service.py
        store.py
        grids.py
        crops.py
        recording.py

    instrumentation/
        __init__.py
        client.py
        models.py
        normalize.py
        schemas.py
        fingerprints.py
        providers/
            __init__.py
            base.py
            mcp.py
            ttic.py
        ttic/
            __init__.py
            websocket_host.py
            connection.py
            registry.py
            protocol.py
            auth.py

    interaction/
        __init__.py
        builder.py
        executor.py
        recorder.py
        results.py
        persistence.py
        replay.py

    regression/
        __init__.py
        generator.py
        assertions.py
        pytest_renderer.py

    runs/
        __init__.py
        store.py
        manifest.py
        timeline.py
        recording.py

    adapters/
        __init__.py
        platform.py
        windows/
            __init__.py
            ... Windows platform implementation ...
        linux/
            __init__.py
            ...

    diagnostics/
        __init__.py
        service.py
        cli.py

protocol/
    ttic-v1.md
    ttic-v1.schema.json
    mcp-support.md

examples/
    python_app/
    browser_app/
    pygame_app/
    generated_tests/

tests/
    unit/
    integration/
    e2e/
    fixtures/
```

Do not force this exact file structure if discovery finds existing abstractions that should be preserved. Preserve the responsibilities and dependency direction.

---

# 6. Feature Specifications

## 6.1 Feature A: Runtime Foundation and Models

### Purpose

Create the standalone package, shared typed models, error hierarchy, and public API boundary.

### Requirements

| ID | Requirement | Priority |
|---|---|---|
| IR-A-001 | Create standalone Poetry package importable as `taketurn` | Critical |
| IR-A-002 | Package must operate solely from its declared standalone dependencies | Critical |
| IR-A-003 | Define typed models for session records/IDs, windows, observations, controls, instrumentation connections, sequences, results, runs/artifacts, and errors | Critical |
| IR-A-004 | Ship `py.typed` | High |
| IR-A-005 | Public API must be explicitly exported from package/module boundaries | High |
| IR-A-006 | Native/platform dependencies must sit behind adapters | Critical |
| IR-A-007 | Optional dependencies must fail lazily with actionable errors | High |
| IR-A-008 | Models used in persisted files must contain explicit schema versions | Critical |
| IR-A-009 | JSON serialization must be deterministic enough for stable tests/diffs | High |

### Acceptance Criteria

- [ ] `poetry run python -c "import taketurn"` succeeds in a clean environment containing only declared package dependencies.
- [ ] mypy passes for the package.
- [ ] Public serialized models round-trip through JSON.
- [ ] Versioned models reject unsupported major versions clearly.

---

## 6.2 Feature B: Window Discovery, Ownership, and Management

### Purpose

Provide robust window discovery, ownership, and management through standalone Windows and Linux platform adapters.

### Requirements

| ID | Requirement | Priority |
|---|---|---|
| IR-B-001 | Implement reusable `WindowRegistry` | Critical |
| IR-B-002 | Implement reusable `WindowLocator` | Critical |
| IR-B-003 | Support PID/process-tree ownership | Critical |
| IR-B-004 | Support title/process matching as fallback | High |
| IR-B-005 | Preserve client/window bounds behavior | Critical |
| IR-B-006 | Preserve focus/move/resize/restore/close behavior where already supported | High |
| IR-B-007 | Registered/owned windows are required for control by default | Critical |
| IR-B-008 | Raw arbitrary desktop window control requires explicit opt-in | Critical |
| IR-B-009 | Provide attach-to-existing-PID/window support without requiring caller-specific identifiers | Critical |

### Notes

Caller-specific command/job identifiers are not core library concepts. Consumers map their own records to TakeTurn session, PID, process, or window metadata through the public API.

---

## 6.3 Feature C: Window Observation

### Purpose

Provide reusable visual observation through TakeTurn's platform capture adapters.

### Requirements

| ID | Requirement | Priority |
|---|---|---|
| IR-C-001 | Capture registered target window/client area | Critical |
| IR-C-002 | Support Direct3D/hardware-accelerated capture on the validated Windows backend | Critical |
| IR-C-003 | Support screenshot, grid, crop, crop-grid, and observation metadata operations | Critical |
| IR-C-004 | Support observation IDs within an artifact/session context | High |
| IR-C-005 | Store exact window/client bounds with observations | Critical |
| IR-C-006 | Allow observations to execute inside interaction sequences | Critical |
| IR-C-007 | Return captured artifacts/results to sequence result by operation ID | Critical |
| IR-C-008 | Support configurable artifact roots | Critical |
| IR-C-009 | Observation API must be usable directly from Python tests | Critical |

### Example

```python
obs = app.observe.screenshot(name="after-menu-click")
assert obs.image_path.exists()
```

---

## 6.4 Feature D: Window Input Control

### Purpose

Provide reusable, safe physical input to the target window.

### Requirements

| ID | Requirement | Priority |
|---|---|---|
| IR-D-001 | Support the defined v1 physical input operation set through public APIs | Critical |
| IR-D-002 | Provide game/native-compatible Windows input behavior validated by the platform spike | Critical |
| IR-D-003 | Support click, double-click, mouse move, drag, scroll, key press, key down/up, hotkey, text, and wait | Critical |
| IR-D-004 | Verify target/focus before keyboard input by default | Critical |
| IR-D-005 | Bounds-check pointer input by default | Critical |
| IR-D-006 | Support client/percent/grid coordinates without requiring raw screen coordinates | Critical |
| IR-D-007 | Track held keys/buttons during interaction execution | Critical |
| IR-D-008 | Release all held keys/buttons on success, exception, cancellation, and timeout | Critical |
| IR-D-009 | Explicit delays/timing belong to operations; caller-side API latency must never become recorded interaction timing | Critical |
| IR-D-010 | Input operations must be executable both immediately and from a queued sequence | Critical |

---

## 6.5 Feature E: Session Registry, Storage, and Lifecycle

### Purpose

Provide the explicit session-ID routing boundary, persistent TakeTurn storage root, and non-destructive lifecycle semantics used by all other services.

### Public shape

```python
from taketurn import TakeTurn

turn = TakeTurn(storage_root=".taketurn")

game_id = turn.sessions.create(process_id=12345, window_title="My Game")
photoshop_id = turn.sessions.attach(window_title="Adobe Photoshop")

active = turn.sessions.list_active()
record = turn.sessions.get(game_id)
turn.sessions.close(game_id)  # detach/cleanup only; never terminates the SUT
```

### Requirements

| ID | Requirement | Priority |
|---|---|---|
| IR-E-001 | `TakeTurn(storage_root=...)` defines the authoritative root for TakeTurn-owned persistent data | Critical |
| IR-E-002 | Session registry supports create, attach, list_active, get, and close/detach | Critical |
| IR-E-003 | Every active session has a stable opaque `session_id` | Critical |
| IR-E-004 | All window, observe, instrument, interaction, replay, and capability calls require explicit `session_id` | Critical |
| IR-E-005 | No implicit/current-session process-wide mutable state is permitted | Critical |
| IR-E-006 | Session close/detach never terminates, kills, or restarts the SUT | Critical |
| IR-E-007 | Held keys/buttons, tasks, sockets, recordings, and run writers are tracked by owning session | Critical |
| IR-E-008 | Cleanup is idempotent and cannot release resources owned by another session | Critical |
| IR-E-009 | Session registry exposes current active sessions through the public API | Critical |
| IR-E-010 | Session metadata and run references persist beneath `storage_root/sessions/<session-id>/` where persistence is useful | High |
| IR-E-011 | Multiple sessions remain independently usable when another session fails, cancels, or detaches | Critical |
| IR-E-012 | Windows and Linux are explicit v1 platforms; unsupported capabilities produce typed capability errors | Critical |

### Lifecycle semantics

`close(session_id)` means: stop/flush TakeTurn recording for that session, release TakeTurn-owned held input, settle/cancel TakeTurn-owned async work, detach window/instrument bindings, finalize partial run packages, and mark the session closed. It does **not** mean session detach. External fixtures or callers own SUT startup/shutdown when needed.

## 6.6 Feature F: Instrumentation Provider Framework

### Purpose

Provide one instrumentation API over multiple external application protocols without requiring any application to import TakeTurn.

### Provider Model

Initial providers:

```text
McpInstrumentProvider
    real MCP server
    MCP 2026-07-28 only in v1
    Streamable HTTP and stdio

TticWebSocketProvider
    TakeTurn Instrumentation Contract
    application connects outbound to TakeTurn
    JSON-RPC 2.0 over WebSocket
    MCP-aligned tools/resources subset
```

Instrumentation connections are registered independently and then bound to sessions. V1 may keep invocation routing simple by requiring an explicit `instrument_id` when a session has more than one bound provider. Do not assume one global provider or one provider for the entire TakeTurn runtime. A game session may use TTIC while a separate Blender session uses a persistent MCP connection definition.

### Public Behavior

Both providers normalize to:

```text
instrument.available
instrument.provider
instrument.list_tools()
instrument.call(name, arguments)
instrument.list_resources()
instrument.read(uri)
```

Provider-specific metadata remains available for diagnostics but should not leak into normal call sites.

### Requirements

| ID | Requirement | Priority |
|---|---|---|
| IR-F-001 | Define an `InstrumentProvider` interface independent of MCP/TTIC transports | Critical |
| IR-F-002 | Register instrumentation connections independently and bind them to sessions by stable ID | Critical |
| IR-F-003 | Normalize tool names/descriptions/input schemas/results | Critical |
| IR-F-004 | Normalize resource metadata and reads where supported | High |
| IR-F-005 | Preserve raw provider result/metadata alongside normalized results for diagnostics | High |
| IR-F-006 | Record provider kind and protocol revision in sequence artifacts | Critical |
| IR-F-007 | Fingerprint discovered tool/resource schemas and record fingerprints with persisted sequences | High |
| IR-F-008 | On replay, detect schema changes and warn/fail according to configuration rather than silently invoking changed interfaces | High |
| IR-F-009 | Treat all instrumentation calls as potentially state-changing by default | Critical |
| IR-F-010 | Keep instrumentation optional; no provider is required for black-box window testing | Critical |
| IR-F-011 | `instrument.call()` is a blocking request/response barrier in v1: wait for a final provider response or configured timeout before continuing | Critical |
| IR-F-012 | Provider connection/runtime state is strictly session-scoped so different sessions/providers can operate concurrently | Critical |

### Real MCP Provider

Requirements:

| ID | Requirement | Priority |
|---|---|---|
| IR-F-MCP-001 | Target MCP specification `2026-07-28` only for v1 | Critical |
| IR-F-MCP-002 | Prefer the official MCP Python SDK client implementation | Critical |
| IR-F-MCP-003 | Support Streamable HTTP | Critical |
| IR-F-MCP-004 | Support stdio for MCP servers launched as child processes | High |
| IR-F-MCP-005 | Support `tools/list` and `tools/call` | Critical |
| IR-F-MCP-006 | Support `resources/list` and `resources/read` when advertised | High |
| IR-F-MCP-007 | Reject unsupported/legacy protocol revisions with clear diagnostics | Critical |
| IR-F-MCP-008 | Do not implement legacy HTTP+SSE transport in v1 | Critical |
| IR-F-MCP-009 | Do not advertise or implement prompts, roots, sampling, logging, Tasks, subscriptions, MRTR, or other extensions for v1 | Critical |
| IR-F-MCP-010 | Surface unsupported MCP result types/features explicitly; never silently discard required interaction | Critical |
| IR-F-MCP-011 | Allow explicit headers/bearer credentials without writing secrets to artifacts | High |
| IR-F-MCP-012 | Remote/non-loopback MCP endpoints require explicit opt-in by default | High |

### Result Normalization

MCP tool results may contain `structuredContent`, content blocks, errors, or extension-specific result shapes. TakeTurn should preserve the raw result and expose a simple normalized result object.

Do not guess that text content is JSON. If `structuredContent` is present, expose it directly. Otherwise expose content blocks in a typed form.

---

## 6.7 Feature G: TakeTurn Instrumentation Contract (TTIC)

### Purpose

Provide an instrumentation contract that is straightforward for application authors to implement natively without becoming full MCP servers.

TTIC is **MCP-aligned, not MCP-conformant**.

### Connection Direction

TakeTurn hosts a loopback WebSocket endpoint. The application connects outward:

```text
TakeTurn
    ws://127.0.0.1:<random>/instrument
         ▲
         │ outbound connection
         │
 target application
```

This direction is chosen because it works for browsers and native executables and avoids requiring each target app to host an HTTP server.

### Required Behavior

A TTIC application must:

1. implement the protocol in its own language/runtime;
2. never import or depend on TakeTurn Python code;
3. enable the bridge only in explicit development/test mode;
4. connect to a loopback endpoint supplied by TakeTurn;
5. authenticate using the per-session token/registration message;
6. answer MCP-aligned `tools/list` and `tools/call` JSON-RPC requests;
7. return bounded JSON-serializable results;
8. ignore or reject unsupported protocol methods explicitly;
9. disable the bridge in ordinary production execution.

Optional but encouraged:

```text
resources/list
resources/read
bounded semantic get_state tool
state resource such as taketurn://state or game://state
reset/scenario/fixture operations useful for deterministic tests
```

### Required Environment/Launch Inputs

Suggested names:

```text
TAKETURN_ENABLED=1
TAKETURN_WS_URL=ws://127.0.0.1:<port>/instrument
TAKETURN_TOKEN=<random-secret>
TAKETURN_PROTOCOL=1
TAKETURN_SESSION_ID=<opaque-id>
```

For browser apps these values may need to be injected through dev-server configuration, query/bootstrap data, or another development-only mechanism because environment variables are not directly available to browser JavaScript.

### Requirements

| ID | Requirement | Priority |
|---|---|---|
| IR-G-001 | Bind TTIC listener to loopback only by default | Critical |
| IR-G-002 | Use random available port by default | High |
| IR-G-003 | Generate per-session authentication token | Critical |
| IR-G-004 | Support token authentication in protocol messages because browser WebSocket APIs cannot rely on arbitrary custom headers | Critical |
| IR-G-005 | Use JSON-RPC 2.0 text messages | Critical |
| IR-G-006 | Define TTIC protocol version independently from MCP protocol versions | Critical |
| IR-G-007 | Use MCP-aligned `tools/list` and `tools/call` method/field shapes where practical | Critical |
| IR-G-008 | Optionally support MCP-aligned `resources/list` and `resources/read` | High |
| IR-G-009 | Accept JSON Schema-compatible `inputSchema` definitions and preserve unknown schema fields | Critical |
| IR-G-010 | Prefer `structuredContent` for structured tool results; preserve raw results | High |
| IR-G-011 | Correlate concurrent/pending requests by JSON-RPC ID even if the v1 sequence executor issues calls serially | Critical |
| IR-G-012 | Enforce call timeout and maximum message size | Critical |
| IR-G-013 | Support controlled reconnect for browser reloads/client reconnects while the session token remains valid | High |
| IR-G-014 | Validate WebSocket `Origin` where available and reject unexpected origins by default | Critical |
| IR-G-015 | Never expose TTIC listener on a non-loopback interface without explicit unsafe opt-in | Critical |
| IR-G-016 | Document clearly that TTIC is not an MCP server and is not expected to work with arbitrary MCP clients | Critical |
| IR-G-017 | Bind every connection to an expected TakeTurn session identity and cryptographically strong token before tool/resource access | Critical |
| IR-G-018 | Version TTIC independently from the TakeTurn package and MCP and persist the negotiated TTIC version | High |
| IR-G-019 | Reject unsupported TTIC major versions with an actionable error rather than silently guessing compatibility | High |
| IR-G-020 | Maintain tested minimal reference fixtures for C#, C++, Python, TypeScript/JavaScript, Java, Go, and Rust | Critical |

### Project-Specific Capabilities

TakeTurn does not define universal semantics such as `player.dead` or `document.dirty`.

Instrumented applications should expose whatever is genuinely useful for deterministic setup and semantic verification, for example:

```text
Game:
    load_level
    reset_game
    spawn_enemy
    get_state

Editor:
    open_fixture
    reset_workspace
    get_document_state

Web app:
    seed_cart
    clear_session
    set_feature_flag
    get_state
```

### Application Author Guidance

TakeTurn documentation should recommend an instrumentation bridge when it is reasonably low-cost and materially improves deterministic setup or semantic verification, especially for games, editors, canvas/WebGL apps, media tools, simulations, and complex stateful UI.

The guidance must state:

```text
- Do not add TakeTurn as an application dependency.
- Implement instrumentation natively in the application's own language/framework.
- Prefer an existing real MCP server/plugin when one already exists and is appropriate.
- Otherwise implement TTIC over outbound WebSocket.
- Keep the bridge development/test-only.
- Expose small, useful semantic capabilities rather than giant object dumps.
- Marshal instrumentation work onto the application's required main/UI/game thread when the runtime demands it.
```

## 6.8 Feature H: Interaction Sequence Capture and Execution

### Purpose

Allow multiple existing operations to be staged and then executed locally as one timed interaction.

### Recordable Operation Families

Initial required families:

```text
window_control
window_observe
instrument_call
```

`window_management` is not automatically recordable in v1. It may be added later for selected deterministic operations if a real use case requires it.

### Capture Semantics

When capture begins:

```text
start_window_interact
```

TakeTurn routes subsequent recordable public API operations into the active sequence builder for that session.

A queued call returns only a queue acknowledgement such as:

```json
{
  "queued": true,
  "interaction_id": "int_000123",
  "operation_id": "op_000004",
  "position": 4
}
```

No control/observe/instrument side effect occurs at queue time.

When capture ends:

```text
end_window_interact
```

The runtime executes the complete sequence in order.

### Requirements

| ID | Requirement | Priority |
|---|---|---|
| IR-H-001 | Implement typed `InteractionSequence` model | Critical |
| IR-H-002 | Implement sequence builder | Critical |
| IR-H-003 | Implement sequence executor | Critical |
| IR-H-004 | Every operation has stable operation ID | Critical |
| IR-H-005 | Preserve original validated input arguments | Critical |
| IR-H-006 | Every executable operation preserves validated non-negative `before_ms` and `after_ms` timing values, defaulting to zero | Critical |
| IR-H-007 | Default failure policy is stop-on-error | Critical |
| IR-H-008 | Return partial results when execution stops | Critical |
| IR-H-009 | Always release held keys/buttons during cleanup | Critical |
| IR-H-010 | Enforce maximum steps/runtime | Critical |
| IR-H-011 | Prevent nested capture sessions by default | High |
| IR-H-012 | Prevent concurrent sequences from controlling same window by default | Critical |
| IR-H-013 | Observation results are attached to their operation IDs | Critical |
| IR-H-014 | Instrumentation results are attached to their operation IDs | Critical |
| IR-H-015 | Sequence executor is available through the public Python API | Critical |
| IR-H-016 | Instrumentation operations wait for their response/timeout before later sequence operations begin | Critical |
| IR-H-017 | Independent sessions may execute sequences concurrently; conflicting physical control on the same target window serializes by default | Critical |

### Example Sequence

```python
sequence = InteractionSequence()
sequence.instrument_call("change_scene", {"scene": "menu"})
sequence.window_click_percent(0.5, 0.5)
sequence.window_screenshot(name="after_click")
sequence.instrument_call("get_state", {"path": "current_scene"})

result = app.execute(sequence)
```

The above is a Python builder API, not a new textual language.

---

## 6.9 Feature I: Run Packages, Artifacts, and Recording

### Purpose

Preserve enough evidence to understand what happened during a sequence and to diagnose failures.

### Required Artifacts

For every executed interaction:

```text
manifest.json
sequence.json
results.json
steps.jsonl
observations/
```

Where available/configured:

```text
recording.mp4 or recording.webm
stdout.log reference
stderr.log reference
instrumentation.jsonl
```

### Requirements

| ID | Requirement | Priority |
|---|---|---|
| IR-I-001 | Persist sequence manifest | Critical |
| IR-I-002 | Persist step results | Critical |
| IR-I-003 | Persist screenshots from observation operations | Critical |
| IR-I-004 | Persist instrumentation request/response metadata | Critical |
| IR-I-005 | Persist failure and cleanup diagnostics | Critical |
| IR-I-006 | Support optional continuous visual recording during sequence execution | High |
| IR-I-007 | Recording implementation must not replace explicit screenshot checkpoints | High |
| IR-I-008 | Artifact root is configurable by consumer | Critical |
| IR-I-009 | Default recorded-run layout uses `storage_root/runs/<run_id>/...` | High |
| IR-I-010 | Callers may configure alternate artifact/export destinations without changing the authoritative storage root | High |

### Recording Guidance

Every recorded interaction execution creates a run package, successful or failed. Continuous video is valuable evidence for motion/animation/gameplay review and should be included when the selected capture backend can provide it without destabilizing input/capture behavior. Video must not become a portability blocker; timestamped frame evidence is the fallback.

Support configuration modes such as:

```text
off
on_failure
always
```

If video encoding or a reliable window-recording backend is unavailable, the runtime must preserve timestamped frames when recording was requested and must not fail the core interaction solely because video is unavailable. Artifact retention should use familiar Playwright-style modes such as `off`, `on_failure`, and `always`.

---

## 6.10 Feature J: Interaction Persistence and Replay

### Purpose

Persist executed interactions as versioned replayable artifacts.

### Sequence File

A persisted sequence is internal structured data such as:

```json
{
  "schema_version": 1,
  "interaction_id": "int_000123",
  "operations": [
    {
      "operation_id": "op_000001",
      "kind": "instrument_call",
      "input": {
        "name": "change_scene",
        "arguments": {"scene": "menu"},
        "provider": "ttic",
        "schema_fingerprint": "sha256:..."
      }
    },
    {
      "operation_id": "op_000002",
      "kind": "window_control",
      "input": {
        "action": "click",
        "position": {"coordinate_space": "percent", "x": 0.5, "y": 0.5}
      }
    }
  ]
}
```

This format is an implementation/provenance format, not the preferred authoring interface.

### Requirements

| ID | Requirement | Priority |
|---|---|---|
| IR-J-001 | Persist sequence to versioned JSON | Critical |
| IR-J-002 | Load and validate persisted sequence | Critical |
| IR-J-003 | Replay sequence against compatible session | Critical |
| IR-J-004 | Preserve operation IDs across replay | Critical |
| IR-J-005 | Create a new result/interaction execution ID for each replay | Critical |
| IR-J-006 | Detect unsupported schema versions | Critical |
| IR-J-007 | Allow explicit override of target window/session metadata during replay | High |
| IR-J-008 | Do not silently execute stale/unsafe absolute screen coordinates | Critical |

---

## 6.11 Feature K: Regression Test Generation

### Purpose

Promote selected successful/reproduction interactions into ordinary repository tests.

### Design Rule

Generation must produce human-readable Python that calls the library directly.

Do not generate a test that depends on undeclared external automation infrastructure.

Do not generate a test that requires a reasoning/model service.

### Required Inputs

Test generation must be able to use:

```text
interaction sequence
application launch/attach specification
selected operation results to assert
assertion definitions
artifact policy
pytest marker/options
```

### Supported Assertion Sources

Initial assertion types:

1. Instrumentation JSON result equality/containment.
2. Process/window status.
3. Explicit image/template/visual comparator only when intentionally selected.
4. Successful completion of a specific operation.

Do not automatically convert subjective visual judgments into brittle permanent pixel assertions.

### Example Generated Test

```python
from taketurn import TakeTurn


def test_main_menu_click_enters_game() -> None:
    turn = TakeTurn(storage_root=".taketurn")
    session_id = turn.sessions.attach(window_title="Example Game")
    try:
        turn.instrument.call(
            session_id=session_id,
            instrument_id="runtime",
            name="change_scene",
            arguments={"scene": "menu"},
        )
        turn.window.click_percent(session_id=session_id, x=0.5, y=0.5)
        turn.observe.take_screenshot(session_id=session_id, label="after-menu-click")
        scene = turn.instrument.call(
            session_id=session_id,
            instrument_id="runtime",
            name="get_state",
            arguments={"path": "current_scene"},
        )
        assert scene == "game"
    finally:
        turn.sessions.close(session_id)
```

### Requirements

| ID | Requirement | Priority |
|---|---|---|
| IR-K-001 | Generate standalone Python test code | Critical |
| IR-K-002 | Default renderer targets pytest | Critical |
| IR-K-003 | Generated tests import only declared project/test dependencies and `taketurn` | Critical |
| IR-K-004 | Generated code must be formatted and type-checkable where practical | High |
| IR-K-005 | Include deterministic session create/attach configuration with explicit session IDs | Critical |
| IR-K-006 | Generate semantic assertions from selected instrumentation results | Critical |
| IR-K-007 | Support artifact-on-failure behavior | High |
| IR-K-008 | Optionally write original sequence JSON next to test for provenance | High |
| IR-K-009 | Generated tests must be editable by humans | Critical |
| IR-K-010 | Test generator must not overwrite existing test without explicit permission | Critical |
| IR-K-011 | Allow caller to choose test path/name/function name | High |
| IR-K-012 | Generated test must run without undeclared orchestration/runtime dependencies | Critical |

### Build/Launch Strategy

The generator must distinguish build from launch.

Support:

```text
optional build command/fixture
required launch or attach specification
```

Do not automatically compile the entire application inside every generated test if the project's normal test/CI architecture builds once. Provide hooks/configuration so the generated test can reuse an existing build fixture.

---

## 6.12 Feature L: Public Integration Surface

### Purpose

Provide a complete, stable public Python surface so any consumer can manage sessions, windows, instrumentation, runs, replay, and diagnostics without depending on private implementation modules.

### Required Public Areas

```text
TakeTurn(...)
turn.sessions.*
turn.connections.* / turn.mcp.*
turn.window.*
turn.observe.*
turn.instrument.*
turn.interactions.*
turn.runs.*
turn.capabilities(...)
```

Consumers may wrap these APIs in their own command systems or tool layers, but TakeTurn itself does not define requirements for those wrappers.

### Requirements

| ID | Requirement | Priority |
|---|---|---|
| IR-L-001 | Every target operation accepts explicit `session_id` routing | Critical |
| IR-L-002 | Public APIs expose create/attach/list/get/close session lifecycle | Critical |
| IR-L-003 | Public APIs expose programmatic MCP connection registration/connection management | Critical |
| IR-L-004 | Public APIs expose immediate and captured interaction modes | Critical |
| IR-L-005 | Public APIs expose run lookup/inspection and replay | Critical |
| IR-L-006 | Public APIs expose instrumentation tool/resource discovery and calls | Critical |
| IR-L-007 | Public APIs expose capability inspection with typed unsupported-feature errors | High |
| IR-L-008 | Examples/tests use public APIs rather than importing platform internals | Critical |
| IR-L-009 | External wrappers can serialize API inputs/results without TakeTurn-specific global state | High |
| IR-L-010 | No low-level input/capture implementation is duplicated solely for generated tests or CLI paths | High |

## 6.13 Feature M: Diagnostics and CLI

### Purpose

Allow developers to inspect runtime availability, active sessions, instrumentation connections, interaction artifacts, and persisted sequences.

### Suggested Commands

```bash
poetry run taketurn doctor
poetry run taketurn list-windows
poetry run taketurn inspect-sequence path/to/sequence.json
poetry run taketurn replay path/to/sequence.json --command build/game.exe
poetry run taketurn protocol
```

The exact CLI framework may be chosen during discovery.

### Requirements

| ID | Requirement | Priority |
|---|---|---|
| IR-M-001 | `doctor` reports platform/capture/input readiness | High |
| IR-M-002 | Report instrumentation server status/address without exposing token | High |
| IR-M-003 | Inspect sequence and result manifests | Medium |
| IR-M-004 | Replay persisted sequence from CLI when launch parameters are supplied | Medium |
| IR-M-005 | Diagnostics operate using only TakeTurn public/runtime state | Critical |

---

# 7. Public Python API

The preferred API is a central `TakeTurn` runtime plus explicit IDs. Human ergonomics are secondary to repeatability, stable routing, serialization-friendly inputs/results, and concurrency safety.

## 7.1 Runtime and Storage

```python
from taketurn import TakeTurn

turn = TakeTurn(storage_root=".taketurn")
```

`storage_root` owns persistent TakeTurn state:

```text
.taketurn/
    connections/
    sessions/
    runs/
    internal/
```

## 7.2 Session Registry

```python
game_id = turn.sessions.create(
    process_id=12345,
    window_title="My Game",
)

editor_id = turn.sessions.attach(
    window_title="Unreal Editor",
)

for session in turn.sessions.list_active():
    print(session.session_id, session.status)

turn.sessions.close(game_id)
```

Creating a session around a target and attaching to an already-running target are both supported. Closing a session never terminates/restarts the SUT.

## 7.3 MCP Connection Registry

```python
blender_mcp_id = turn.mcp.connect(
    name="blender",
    transport="streamable_http",
    url="http://127.0.0.1:9876/mcp",
    persist=True,
)

saved = turn.mcp.list()
turn.sessions.bind_instrument(
    session_id=editor_id,
    instrument_id=blender_mcp_id,
)
```

Connection definitions may persist without an active session. Credential handling must follow the security/storage rules; normal connection metadata may be persisted, secrets must not leak into manifests/logs.

## 7.4 Window Control

```python
turn.window.click(
    session_id=game_id,
    x=640,
    y=360,
    before_ms=100,
    after_ms=250,
)

turn.window.key_down(session_id=game_id, key="w")
turn.window.key_up(session_id=game_id, key="w", before_ms=1500)
```

## 7.5 Observation

```python
shot = turn.observe.take_screenshot(
    session_id=game_id,
    before_ms=250,
)
```

## 7.6 Common Operation Timing

Every executable operation accepts validated `before_ms=0` and `after_ms=0`. The runtime waits before execution, executes/awaits completion, then waits after completion. Caller-side API issuance latency is never recorded as operation timing.

## 7.7 Instrumentation

```python
state = turn.instrument.call(
    session_id=game_id,
    instrument_id="runtime",
    name="get_state",
    arguments={},
    before_ms=0,
    after_ms=0,
)
```

Calls are synchronous barriers in v1: request -> final response or bounded timeout -> next operation. MCP Tasks are not advertised/supported.

## 7.8 Interaction Runs

```python
run_id = turn.interactions.start(
    session_id=game_id,
    name="main-menu-start",
    record_video=True,
)

turn.window.click(session_id=game_id, x=640, y=360)
turn.observe.take_screenshot(session_id=game_id, before_ms=250)
state = turn.instrument.call(
    session_id=game_id,
    instrument_id="runtime",
    name="get_state",
    arguments={},
)

result = turn.interactions.end(session_id=game_id, run_id=run_id)
print(result.package_path)
```

Every recorded execution creates a run package with a monotonic timeline and concrete operations. V1 does not attempt to infer or persist higher-level intent.

## 7.9 Concurrency

Independent sessions may execute concurrently. Cancellation/cleanup is scoped to one `session_id`; same-window physical operations serialize through the same window lock. There is no restart primitive in TakeTurn v1.

# 8. Instrumentation Providers and Protocols

## 8.1 Design Goals

Instrumentation should be easy to consume and easy to implement without turning TakeTurn into a protocol project.

Rules:

1. Use real MCP when a real MCP server already exists.
2. Use the official MCP Python SDK where practical.
3. Support only the latest MCP revision in v1 (`2026-07-28`).
4. Do not require TTIC applications to implement full MCP.
5. Give those applications a smaller TTIC WebSocket contract that resembles the MCP tool/resource model closely enough that TakeTurn can normalize both providers into one API.
6. Keep the application independent of Python and TakeTurn.

## 8.2 Provider Interface

Conceptual interface:

```python
class InstrumentProvider(Protocol):
    async def list_tools(self) -> list[InstrumentTool]: ...
    async def call_tool(self, name: str, arguments: dict[str, object]) -> InstrumentResult: ...
    async def list_resources(self) -> list[InstrumentResource]: ...
    async def read_resource(self, uri: str) -> InstrumentResult: ...
    async def close(self) -> None: ...
```

`list_resources`/`read_resource` may report unsupported when the provider does not implement resources.

## 8.3 Real MCP Provider

### Supported Revision

MVP supports MCP `2026-07-28` only.

The current specification is stateless at the protocol core, no longer uses the historical `initialize`/`initialized` session handshake, and uses self-describing requests for the modern HTTP path. Planners must use the official current SDK behavior as the implementation authority rather than copying old MCP examples from model knowledge or stale documentation.

**SDK fallback warning:** some official SDK clients may automatically fall back to older protocol revisions when a modern request is rejected. TakeTurn's v1 policy is latest-only, so discovery must determine how to disable, detect, or reject that fallback. Do not accidentally claim latest-only behavior while silently negotiating an older revision.

### Supported Transports

MVP:

```text
Streamable HTTP
stdio
```

Explicitly not supported in v1:

```text
legacy HTTP+SSE
historical session-oriented compatibility solely for older MCP revisions
custom third-party MCP transports unless added through a clean adapter
```

### Supported MCP Capabilities

Required:

```text
tools/list
tools/call
```

Supported when advertised:

```text
resources/list
resources/read
server/discover if useful through the SDK
```

Out of scope for v1 unless implementation is essentially free and does not complicate the public API:

```text
prompts
roots
sampling
logging
Tasks extension
subscriptions
MCP Apps
MRTR / input_required workflows
other extensions
```

If an MCP tool call returns a result that requires unsupported follow-up behavior, TakeTurn must return a typed unsupported-feature error preserving enough raw response metadata to diagnose it.

### Authentication

The provider should support straightforward explicit client configuration such as:

```text
no auth for local endpoint
static request headers
bearer token
```

Do not implement a large OAuth/browser authorization subsystem in v1 unless discovery shows it is necessary for the MCP integrations TakeTurn explicitly targets and the official SDK makes it low-cost.

Secrets must never be persisted into interaction sequence JSON, generated tests, or ordinary artifacts.

### Result Handling

Latest MCP tool results may expose structured content and/or typed content blocks. TakeTurn must preserve both.

Do not coerce text into JSON based on appearance. Semantic assertions should prefer explicit structured content.

## 8.4 TakeTurn Instrumentation Contract (TTIC)

TTIC is a TakeTurn-owned protocol for applications that want instrumentation but do not expose a full MCP server.

TTIC is **not MCP**, even though it intentionally reuses MCP-like method names, JSON Schema fields, and result concepts.

### Transport

```text
WebSocket
UTF-8 JSON text messages
JSON-RPC 2.0 envelopes
application connects outbound to TakeTurn
loopback only by default
```

### Registration

Because the target application initiates the WebSocket connection, it must first register itself with TakeTurn using a TTIC-specific method before TakeTurn sends tool/resource requests.

Example:

```json
{
  "jsonrpc": "2.0",
  "id": "register-1",
  "method": "taketurn/register",
  "params": {
    "protocolVersion": 1,
    "token": "...",
    "sessionId": "...",
    "application": {
      "name": "Example Game",
      "version": "dev",
      "pid": 12345,
      "instanceId": "game-42"
    }
  }
}
```

TakeTurn replies with success or a JSON-RPC error. Tokens must not be echoed back in normal logs/results.

### Tool Discovery

After registration TakeTurn sends:

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "method": "tools/list",
  "params": {}
}
```

The application returns an MCP-aligned tool catalog:

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "result": {
    "tools": [
      {
        "name": "change_scene",
        "description": "Change the active scene",
        "inputSchema": {
          "type": "object",
          "properties": {
            "scene": {"type": "string"}
          },
          "required": ["scene"]
        }
      }
    ]
  }
}
```

TakeTurn should preserve unknown fields on tool definitions so TTIC can evolve without constantly changing the parser.

### Tool Call

```json
{
  "jsonrpc": "2.0",
  "id": 2,
  "method": "tools/call",
  "params": {
    "name": "change_scene",
    "arguments": {
      "scene": "menu"
    }
  }
}
```

Recommended structured result:

```json
{
  "jsonrpc": "2.0",
  "id": 2,
  "result": {
    "structuredContent": {
      "scene": "menu"
    }
  }
}
```

Applications may also return content blocks if useful, but TTIC bridges should prefer bounded structured JSON for semantic testing.

### Resources

Optional:

```text
resources/list
resources/read
```

These should follow current MCP concepts closely enough that TakeTurn can reuse the same normalized resource types. TTIC does not need subscriptions or notification machinery in v1.

### Error Shape

Use standard JSON-RPC errors for malformed requests and unknown methods where possible. Tool/application failures may be represented in an MCP-aligned result or a bounded TTIC error model; the exact choice should be locked during discovery and documented consistently.

### Heartbeat and Reconnect

Use WebSocket ping/pong rather than inventing a high-frequency JSON heartbeat.

A browser reload or TTIC client reconnect may reconnect using the still-valid session token within configured limits. TakeTurn must distinguish a legitimate reconnect from a second competing application instance.

## 8.5 Schema Fingerprints and Replay

For each discovered tool/resource interface used in a persisted interaction, store a deterministic fingerprint of the relevant definition.

On replay:

```text
same fingerprint -> continue
changed fingerprint -> warning or fail according to policy
missing capability -> fail with clear schema/capability diagnostic
```

Do not assume a tool with the same name still has the same contract.

## 8.6 Why TTIC Is Not Advertised as MCP

A TTIC endpoint does not implement the full MCP transport/specification and may omit HTTP headers, protocol metadata, discovery behavior, authorization flows, extensions, and other requirements.

Documentation must say:

> TTIC is MCP-aligned for TakeTurn interoperability. It is not a conforming MCP server and is not expected to work with arbitrary MCP clients.

This avoids accidental ecosystem promises while still allowing TakeTurn's internal model to remain close to MCP.

## 8.7 Message and State Bounds

All instrumentation providers must enforce configurable timeouts and payload bounds.

Instrumentation should expose concise test state rather than full databases, framebuffers, asset graphs, or unbounded engine object trees.

Binary screenshots remain part of TakeTurn's observation subsystem, not TTIC.

For real MCP resources that return binary/blob content, preserve provider metadata and either materialize safely through a supported artifact path or report the resource type as unsupported for semantic assertions. Do not silently decode arbitrary binary content.

# 9. Interaction Sequence Model

## 9.1 Operation Kinds

Initial operation kinds:

```text
window_control
window_observe
instrument_call
```

Every operation contains:

```text
operation_id
kind
validated input
optional name/label
optional timeout
```

## 9.2 Timing

Timing must be explicit.

Examples:

```text
window_control.wait
key hold duration
mouse movement duration
delay-after operation
instrument call timeout
```

Do not record idle time spent by the caller between API operations as interaction timing.

## 9.3 Failure Policy

Default:

```text
stop_on_error = true
```

On failure:

1. stop remaining sequence operations;
2. release held input;
3. capture final diagnostic observation when safe/available;
4. persist partial results;
5. return the operation that failed and error details.

Optional future policies such as continue-on-error may be added only if a real use case requires them.

## 9.4 Results

Each operation result should contain:

```text
operation_id
kind
started_at
finished_at
duration_ms
ok
value/artifact references
warning list
error
```

## 9.5 Result Referencing

Generated regression assertions must refer to explicit operation results or assigned capture names, not implicit list positions when avoidable.

Example internal capture:

```text
capture_as = "scene_after_click"
```

Generated Python may simply assign the return value to a variable.

---

# 10. Public Interaction API Patterns

This section defines usage patterns, not a separate integration layer. Consumer-specific wrappers are outside the TakeTurn project.

## 10.1 Immediate Instrumentation Calls

A caller can invoke an instrumentation tool directly:

```python
result = turn.instrument.call(
    session_id=session_id,
    instrument_id='runtime',
    name='get_state',
    arguments={'path': 'current_scene'},
    timeout_seconds=5,
)
```

The provider may be MCP or TTIC. The call blocks until a final response or timeout in v1.

## 10.2 Captured Interaction

A caller can record operations first and execute them as one deterministic interaction:

```python
interaction_id = turn.interactions.start(
    session_id=session_id,
    name='main-menu-start',
    stop_on_error=True,
    record_video='on_failure',
)

turn.instrument.call(session_id=session_id, instrument_id='runtime', name='change_scene', arguments={'scene': 'menu'})
turn.window.click_percent(session_id=session_id, x=0.5, y=0.5, after_ms=250)
turn.observe.take_screenshot(session_id=session_id, label='after-menu-click')
turn.instrument.call(session_id=session_id, instrument_id='runtime', name='get_state', arguments={'path': 'current_scene'})

result = turn.interactions.end(interaction_id=interaction_id, execute=True)
```

While capture is active, recordable operations return queue acknowledgements rather than executing immediately.

## 10.3 Queue Acknowledgement

```json
{
  "queued": true,
  "interaction_id": "int_000123",
  "operation_id": "op_000003",
  "position": 3,
  "kind": "window_observe"
}
```

## 10.4 Interaction Result

The completed run returns a stable result containing per-operation status plus run-package references:

```json
{
  "ok": true,
  "interaction_id": "int_000123",
  "run_id": "run_000777",
  "duration_ms": 1842,
  "steps": [
    {"operation_id": "op_000001", "kind": "instrument_call", "ok": true},
    {"operation_id": "op_000003", "kind": "window_observe", "ok": true, "observation_id": "obs_000010"},
    {"operation_id": "op_000004", "kind": "instrument_call", "ok": true, "value": "game"}
  ],
  "artifacts": {"manifest": ".taketurn/runs/run_000777/manifest.json"}
}
```

## 10.5 Regression Promotion

A caller may generate a repository test from an executed interaction plus explicitly selected assertions:

```python
turn.regression.generate_pytest(
    run_id='run_000777',
    test_path='tests/interaction/test_main_menu.py',
    test_name='test_main_menu_starts_game',
    assertions=[
        Equals(operation_id='op_000004', expected='game'),
    ],
    include_sequence_json=True,
)
```

Generation is a normal library function and does not require any external runner or orchestration product.

# 11. Generated Regression Test Contract

## 11.1 Required Properties

Generated tests must be:

```text
small
readable
ordinary Python
ordinary pytest by default
self-contained within declared project/test dependencies
self-contained within declared test dependencies
deterministic enough for CI
safe by default
```

## 11.2 Test Placement

The caller chooses the repository location.

Suggested default:

```text
tests/interaction/
```

Optional provenance:

```text
tests/interaction_data/
```

Do not hard-code these paths in the core runtime.

## 11.3 Test Dependencies

The target repository must declare `taketurn` as a test/development dependency if generated tests use it.

The target repository should add this dependency through its normal package manager/setup conventions rather than vendor-copying the runtime source.

## 11.4 Launching

Generated tests may:

1. launch a built executable;
2. launch a development server and attach to its browser window;
3. invoke a project fixture that launches the app;
4. attach to a process supplied by a higher-level test fixture.

The generator must not assume every test starts an executable directly.

## 11.5 Assertions

Prefer semantic assertions when instrumentation is available.

Example:

```python
state = app.instrument.call("get_state")
assert state["current_scene"] == "game"
```

Use visual assertions intentionally, not automatically. TakeTurn v1 persists concrete executed operations and evidence; intent inference/persistence belongs to higher-level caller logic.

## 11.6 Failure Artifacts

On failure, generated tests should preserve configured Playwright-inspired interaction artifacts: final/explicit screenshots, structured trace/step results, instrumentation request/response metadata, stdout/stderr references where owned, and video when the configured backend supports it. If video is unavailable, preserve timestamped frame evidence when recording was requested.

This behavior should be implemented by the runtime/context manager rather than repeated boilerplate in every generated test.

---

# 12. Consumer and Instrumentation Authoring Guidance

## 12.1 General Consumer Guidance

Consumers should use immediate operations while exploring or debugging and captured interactions when timing/repeatability matters. Use instrumentation for semantic setup/verification when available, physical window input for actual user behavior, and screenshots/recordings for visible evidence. Do not infer success from source code when behavior can be exercised directly.

The public API is intentionally serialization-friendly so callers may wrap it in CLIs, services, test fixtures, IDE integrations, or automation frameworks without TakeTurn knowing about those systems.

## 12.2 Recommended Instrumentation Baseline

Applications are free to design instrumentation around their own domain. TakeTurn should publish a recommended baseline as guidance, not as a mandatory application model:

```text
- Keep application-side integration independent of the TakeTurn Python package.
- Reuse an existing real MCP endpoint when it already exposes suitable capabilities.
- Otherwise implement TTIC natively in the application's language/runtime.
- Connect outbound to TakeTurn's loopback WebSocket only when development/test instrumentation is enabled.
- Implement tools/list and tools/call; add resources/list/resources/read only when useful.
- Prefer bounded state rather than dumping entire object graphs/databases/framebuffers.
- Consider a readiness/state capability when deterministic testing benefits from it.
- Consider reset/load-fixture/setup tools when they improve reproducibility, but do not require them universally.
- Do not duplicate physical keyboard/mouse/screenshot behavior through instrumentation.
- Keep instrumentation disabled in production unless deliberately configured otherwise.
- Do not advertise TTIC as a conforming MCP server.
- Marshal operations onto the application main/UI/game thread when required by the host runtime.
```

## 12.3 When to Persist a Regression

A consumer should consider persisting a regression when an interaction reproduces a bug, verifies a critical workflow, protects a behavior that was just fixed, verifies a fragile interaction, or combines physical behavior with a stable semantic expected result. Do not persist every exploratory run.

## 12.4 Avoid Brittle Tests

Prefer semantic state assertions, stable client-relative coordinates, keyboard shortcuts, deterministic fixtures/scenarios, readiness checks, and explicit timing. Avoid absolute desktop coordinates, arbitrary sleeps when readiness is observable, full-frame pixel equality, subjective visual assertions, and machine-specific window placement.

# 13. Safety and Security

## 13.1 Window Safety

Maintain the existing model:

```text
registered/owned target required
focus verification
bounds checking
screen/global coordinate restrictions
dangerous hotkey restrictions
input action limits
```

## 13.2 TTIC WebSocket Safety

Required defaults:

```text
bind 127.0.0.1 / ::1 only
random port by default
per-session random token
registration required before calls
Origin validation where available
message size limit
call timeout
connection count limit
no remote network exposure
```

Browser WebSocket clients cannot reliably send arbitrary custom headers. TTIC authentication must therefore work inside the registration message or another browser-compatible mechanism.

Do not log authentication tokens in ordinary artifacts.

## 13.3 Real MCP Safety

A real MCP server may expose operations far beyond the application window under test.

Rules:

- local/loopback endpoints are preferred;
- remote MCP endpoints are disabled unless explicitly configured;
- static headers/tokens are secrets and must not be persisted;
- TakeTurn must not infer safety from tool names;
- tool annotations may be surfaced but must not be treated as a security boundary;
- a configured MCP endpoint is a trust decision made by the caller/test configuration;
- an MCP endpoint may belong to a companion process/plugin rather than the window PID itself, so TakeTurn must not falsely claim process ownership; record the configured endpoint/server identity separately from window ownership;
- generated tests must obtain credentials from environment/configuration, never embed them in committed source.

## 13.4 Browser Instrumentation

Potential browser hurdles must be researched before implementation:

```text
HTTPS page -> ws://localhost mixed-content behavior
secure-context restrictions
Origin header validation
Content Security Policy connect-src rules
browser reload/reconnect behavior
how dev builds receive endpoint/token bootstrap data
```

If common browsers block the simple `ws://127.0.0.1` path from HTTPS applications, planners must choose the least-complex reliable solution (for example dev-server proxying, local WSS, or a same-origin development bridge) rather than adding a large universal networking subsystem blindly.

## 13.5 Production Isolation and Instrument Risk

Generated applications should only enable instrumentation when explicitly requested through development/test configuration.

The bridge must not silently become a production backdoor.

The runtime cannot know the semantics of arbitrary application-defined tools. Documentation should recommend limiting TTIC tools to application-local development/test behavior.

TakeTurn must treat instrumentation calls as potentially state-changing by default even when a capability appears read-only. Do not parse method names and assume safety.

## 13.6 Cleanup

After any interrupted sequence:

```text
release keys
release mouse buttons
stop capture/recording
flush artifacts
cancel pending instrumentation calls
restore runtime internal state
```

This is mandatory.

---

## 13.5 Storage, Run Packages, and Secret Boundaries

`storage_root` is the sole default location for TakeTurn-owned persistent state. Connection definitions, session metadata, protocol/schema metadata, and run packages must be straightforward for callers and developers to inspect. Secret values such as bearer tokens must not be copied into run manifests, timelines, screenshots metadata, or generated tests. A run package is created for every recorded execution, regardless of success/failure, and its timeline uses monotonic elapsed time for ordering plus optional wall-clock metadata for correlation.

Cancellation is session-scoped and idempotent. At any cancellation point the runtime must release only the keys/buttons owned by that session, finalize or mark partial video/frame recording, flush timeline/manifest data, safely settle or abandon pending instrumentation requests, and close TakeTurn-owned tasks/sockets. Repeating cleanup must not corrupt artifacts or affect another active session.

# 14. Limitations and Non-Goals

## 14.1 No Universal Application Semantic Model

The runtime will not define universal concepts such as:

```text
player.dead
current_level
document.dirty
button.enabled
```

Applications choose what they expose.

## 14.2 No Custom Test Language

The runtime may persist an internal operation format, but callers are not expected to author it manually.

## 14.3 No Requirement to Instrument Every App

Instrumentation is strongly encouraged for suitable interactable projects, not mandatory for basic runtime use.

## 14.4 No Replacement for Unit Tests

Interaction regression tests complement ordinary unit/integration tests.

They should not replace cheaper deterministic internal tests.

## 14.5 No Promise of Deterministic Real-Time Games Without App Support

Physical input timing can be repeatable, but frame scheduling, GPU load, network state, and game randomness may still vary.

Instrumentation hooks such as scenario loading/random seeding may improve determinism when the application chooses to expose them.

## 14.6 No Full RPA/Desktop Automation Product

The library is scoped to known application sessions/windows and repository/application testing.

## 14.7 No Cross-Process Memory Inspection

Instrumentation is cooperative. The runtime does not read arbitrary process memory to infer semantic state.

## 14.8 No Binary TTIC Protocol in v1

JSON-RPC over WebSocket is sufficient for TTIC control/state metadata.

## 14.9 No Claim That TTIC Is MCP

TTIC intentionally resembles a useful subset of MCP but does not promise MCP conformance or arbitrary MCP-client interoperability.

## 14.10 Latest MCP Only; No Tasks in v1

TakeTurn v1 targets MCP `2026-07-28`. It does not promise support for historical MCP revisions, deprecated transports, or MCP Tasks/asynchronous task orchestration. If an existing application plugin only speaks an older revision, TakeTurn should fail clearly and identify the unsupported revision rather than silently downgrading unless a future compatibility feature explicitly adds that behavior. Normal instrumentation calls are bounded request/response operations.

## 14.11 One Instrumentation Provider per Session in v1

Keep provider routing simple: registered connections have stable IDs and runtime calls identify both `session_id` and, when needed, `instrument_id`. Avoid sophisticated automatic routing or namespace aggregation in v1.

## 14.12 No OCR or Semantic Visual Judgement in TakeTurn v1

TakeTurn captures pixels and structured observations; it does not interpret screenshots semantically, run OCR, or decide whether visual output is good. Higher-level interpretation is the caller's responsibility.

## 14.13 No Mobile, Remote-Machine, DOM, or Accessibility Automation in v1

V1 targets local desktop/browser windows and application instrumentation. Mobile device control, remote desktop automation, browser DOM abstraction, accessibility-tree reasoning, and distributed controllers are deferred.


# 15. Common Failures and Gotchas

## 15.1 TTIC App Never Connects

Possible causes:

```text
TTIC launch/bootstrap configuration not passed
bridge disabled in current build
wrong port/token/session ID
browser CSP blocks WebSocket connection
HTTPS/mixed-content rules block ws://
Origin rejected
application network thread failed
app crashed before connection
```

Return:

```text
listener endpoint without secret
wait duration
process/window status
allowed origins
connection attempts without token value
```

## 15.2 Instrumentation Capability/Provider Mismatch

Possible cases:

```text
requested tool missing
resource support not advertised
TTIC schema changed
MCP server uses unsupported protocol revision
MCP server only exposes legacy/deprecated transport
MCP call returns unsupported Task/MRTR/input-required result
MCP endpoint requires auth TakeTurn was not configured to provide
wrong MCP server attached to the application window being tested
```

Return as applicable:

```text
provider kind
provider protocol revision
requested capability
advertised tools/resources
schema fingerprint mismatch
endpoint identity without secrets
unsupported feature/result type
```

Do not silently attempt a similarly named tool or fall back to another provider.

## 15.3 Sequence Fails Mid-Key-Hold

Required behavior:

```text
release all tracked held keys/buttons
capture failure observation if safe
persist partial results
report cleanup status
```

## 15.4 Observation Inside Sequence Is Not Available During Planning

This is expected.

A queued `window_observe` operation is executed only when the sequence executes.

If a caller needs to inspect a screenshot before deciding the next action, it should end the current captured sequence or use immediate mode.

## 15.5 Caller-Side Decision Latency

Never use the time between queued tool calls as runtime timing.

All interaction timing must be explicit in the operations.

## 15.6 Stale Coordinates

A replayed sequence may fail if the window size/layout changed.

Prefer:

```text
client coordinates
percent coordinates
grid coordinates derived from stable observation/setup
```

Avoid persisted absolute desktop coordinates.

## 15.7 Generated Test Requires Undeclared External Infrastructure

This is an architectural failure. A generated regression test must run from its declared project/test dependencies plus TakeTurn. If a target needs a server, build fixture, or already-running application, that dependency must be explicit in the generated test configuration or surrounding repository fixture.

## 15.8 Public and Internal Execution Paths Drift

Direct calls, captured interactions, replay, CLI paths, and generated tests must all delegate to the same runtime services. Do not create a second low-level input/capture implementation for a convenience wrapper; shared behavior belongs behind the public/internal service boundary.

## 15.9 App State Is Too Large

`get_state` should return bounded test state.

Enforce protocol maximum message size and provide clear error.

## 15.10 Browser Reload Loses Instrumentation

The app should reconnect using the same active TTIC endpoint/token if its test bootstrap configuration survives reload.

TakeTurn should tolerate one controlled replacement connection for the same application/session identity within configured limits and invalidate pending calls from the old connection.

## 15.11 Engine Main-Thread Violations

Unreal, Godot, Unity, GUI frameworks, and browsers may require semantic operations to execute on a specific thread/event loop.

A TTIC bridge that invokes engine APIs directly from its WebSocket callback may crash, deadlock, or create nondeterministic failures.

TakeTurn documentation and reference fixtures must demonstrate marshaling instrumentation calls onto the appropriate application thread when required.

## 15.12 MCP Ecosystem Version Lag

Existing third-party MCP plugins may lag the latest MCP specification.

Because TakeTurn v1 intentionally targets only `2026-07-28`, discovery must identify this before planners assume a plugin is usable. Failure should report the detected/suspected revision and point to the latest-only support policy.

---

# 16. Error Handling Strategy

## 16.1 Typed Error Families

Define explicit exceptions/models such as:

```text
InteractionError
WindowNotFoundError
WindowOwnershipError
WindowFocusError
InputSafetyError
ObservationError
InstrumentationUnavailableError
InstrumentationAuthenticationError
InstrumentationProtocolError
InstrumentationProviderError
InstrumentationMethodError
UnsupportedMcpVersionError
UnsupportedMcpFeatureError
InstrumentationSchemaChangedError
InteractionSequenceError
InteractionTimeoutError
RegressionGenerationError
```

Exact names may change but callers must be able to distinguish major failure categories.

## 16.2 Window Errors

| Error | Handling |
|---|---|
| target missing | return/raise with candidate/window/process diagnostics |
| focus failure | retry according to existing proven behavior, then fail safely |
| out-of-bounds input | reject before dispatch |
| capture failure | preserve platform diagnostic and do not fabricate observation |

## 16.3 Instrumentation Errors

| Error | Handling |
|---|---|
| no provider/connection | typed unavailable error with provider/process diagnostics |
| TTIC auth failure | reject connection; do not leak expected token |
| TTIC unsupported protocol | return current TTIC version |
| MCP unsupported revision | reject with supported revision (`2026-07-28`) and endpoint metadata |
| tool missing | return advertised tool names and schema fingerprint data |
| resource unsupported/missing | typed resource error with advertised support |
| call timeout | cancel/abandon local pending request and report request ID |
| invalid JSON/result | protocol/provider error with bounded diagnostic payload |
| oversized message | reject with size limit diagnostic |
| schema changed on replay | warn or fail according to configuration |
| unsupported MCP extension/result | return `UnsupportedMcpFeatureError` preserving raw metadata |
| provider disconnect | invalidate pending calls and apply reconnect/failure policy |

## 16.4 Sequence Errors

| Error | Handling |
|---|---|
| operation validation | reject before execution where possible |
| operation runtime failure | stop sequence by default |
| timeout | stop, clean held input, persist partial trace |
| cancellation | clean held input, persist partial trace |
| target disappears | stop immediately and report process/window state |
| instrumentation disconnect | fail that call and sequence under default policy |

## 16.5 Regression Generation Errors

Never overwrite files silently.

Return:

```text
requested path
existing-file status
generation validation failure
missing launch info
invalid assertion reference
```

---

# 17. Configuration

The core library should use explicit runtime configuration objects. A TOML representation may be provided for CLI/default use.

Suggested configuration:

```toml
[taketurn]
storage_root = ".taketurn"
supported_platforms = ["windows", "linux"]

[interaction]
artifact_root = ".interaction-artifacts"
max_sequence_steps = 200
max_sequence_seconds = 120
stop_on_error = true
release_input_on_cleanup = true

[interaction.window]
require_registered_window = true
allow_screen_coordinates = false
allow_unregistered_windows = false
allow_dangerous_hotkeys = false
focus_before_keyboard = true
bounds_check = true

[interaction.observe]
recording = "on_failure"
max_image_width = 1600

[interaction.instrumentation]
enabled = true
default_provider = "none"
call_timeout_seconds = 5
schema_change_policy = "warn"

[interaction.instrumentation.mcp]
supported_protocol = "2026-07-28"
allow_remote = false
allow_legacy_protocols = false
allow_legacy_sse = false

[interaction.instrumentation.ttic]
bind_host = "127.0.0.1"
port = 0
require_token = true
connection_timeout_seconds = 10
max_message_bytes = 1048576
max_connections = 4
validate_origin = true

[interaction.persistence]
write_sequence_json = true
write_results_json = true
write_steps_jsonl = true

[interaction.regression]
default_framework = "pytest"
preserve_artifacts_on_failure = true
```

Consumers may construct these configuration objects programmatically rather than using the optional standalone TOML file.

---

# 18. Testing Requirements

## 18.1 Unit Tests

| Component | Target | Required Cases |
|---|---:|---|
| models/serialization | 95% | versioning, round-trip, invalid inputs |
| WindowRegistry | 95% | ownership/register/update/remove |
| coordinates/safety | 95% | client/percent/grid/screen restrictions |
| input state tracker | 95% | down/up, cleanup after exception |
| instrumentation provider contract | 95% | normalized tools/resources/results/errors |
| real MCP provider | 90% | 2026-07-28 tools/resources, revision rejection, result normalization |
| TTIC protocol | 95% | registration/auth/tools/resources/call/result/error/version |
| TTIC connection registry | 90% | connect/disconnect/reconnect/timeouts/origin |
| sequence builder | 95% | ordering, operation IDs, limits |
| sequence executor | 95% | ordering, stop-on-error, cleanup |
| persistence | 95% | save/load/version rejection |
| regression generator | 95% | Python output/assertion mapping/file safety |

## 18.2 Mocked Integration Tests

Required flows:

```text
window control immediate mode
window observe immediate mode
instrument call immediate mode
mixed interaction sequence
sequence failure after key_down cleans key state
sequence persistence/reload/replay
regression Python generation
```

## 18.3 Instrumentation Integration Fixtures

### TTIC Fixture

Create a simple instrumented fixture application that exposes:

```text
get_state
change_scene
reset
optional game://state resource
```

Test:

1. runtime starts TTIC WebSocket listener;
2. fixture registers/authenticates;
3. `tools/list` appears through normalized API;
4. tool call succeeds;
5. state updates;
6. optional resource read succeeds;
7. disconnect/reconnect behaves correctly;
8. invalid token/origin is rejected;
9. unsupported method returns structured error;
10. schema fingerprint is persisted and mismatch is detected.

### Real MCP Fixture

Run a current MCP `2026-07-28` fixture/server using the official SDK.

Test at minimum:

```text
Streamable HTTP tools/list
tools/call
resources/list/resources/read if supported
structuredContent preservation
legacy revision rejection
unsupported extension/result handling
secret/header redaction
```

Add stdio coverage if the official SDK path is stable on the supported platform matrix.

## 18.4 Real GUI E2E Fixture

Create/retain a deterministic sample interactive app.

Scenario:

```text
1. Start/obtain the fixture through the external test harness.
2. Create/attach a TakeTurn session and register its window.
3. Connect instrumentation.
4. Set menu scene using instrumentation.
5. Capture screenshot.
6. Queue physical click + screenshot + get_state.
7. Execute sequence.
8. Verify semantic result reports new scene.
9. Verify screenshots/artifacts exist.
10. Close/detach the TakeTurn session and verify the SUT remains running until the external harness decides otherwise.
```

## 18.5 Direct3D/Windows Regression Tests

Game-compatible Windows behavior must be proven by equivalent automated or documented GUI tests before Windows platform support is considered complete.

Where CI cannot run them continuously, provide a clearly marked Windows GUI suite and documented local command.

## 18.6 Generated-Test E2E

This is critical.

Test generation pipeline:

```text
1. Execute an interaction.
2. Generate pytest from interaction + assertion.
3. Create isolated temporary project/environment.
4. Install TakeTurn, pytest, and only the fixture/SUT dependencies declared by the isolated project.
5. Run generated pytest.
6. Verify pass.
7. Change fixture behavior to create regression.
8. Run same generated test.
9. Verify failure and failure artifacts.
```

## 18.7 Cross-Language TTIC Reference Tests

V1 must provide minimal TTIC examples/reference fixtures for all seven target language families:

```text
C#
C++
Python
TypeScript/JavaScript
Java
Go
Rust
```

These are protocol fixtures, not SDKs. Keep each implementation intentionally small and use ordinary WebSocket/JSON facilities available in that ecosystem. Every fixture must connect to TakeTurn, present the expected session identity/token, answer `tools/list`, execute at least two `tools/call` operations returning structured JSON, and disconnect cleanly. Resources are optional for language fixtures unless needed by another test.

One shared language-neutral test vector should drive the expectations so implementations cannot drift semantically. CI should compile/start each fixture using its normal toolchain, execute the same TakeTurn contract test, and fail if any fixture requires the TakeTurn Python package inside the application process.

## 18.8 Concurrency and Timing Tests

V1 must include tests that create at least two simultaneous sessions with independent targets/providers. Verify unique session IDs/tokens, artifact roots, lifecycle, and held-input state; cancel/detach/fail one while the other continues; and deliberately attempt overlapping physical operations against one window to prove target locking/serialization. Timing tests must verify `before_ms` and `after_ms` around window control, screenshots, and instrumentation calls within practical scheduler tolerance without asserting impossible millisecond precision. Instrumentation timeout must stop/fail the relevant operation without leaking cancellation into another session.

## 18.9 CI Strategy

Always run:

```text
unit tests
TTIC protocol tests
real-MCP provider tests
mocked integration tests
generator tests
```

Run real GUI tests on configured GUI-capable runners.

Mark platform-specific suites explicitly.

---

# 19. Implementation Phases

## Phase 1: Platform Discovery, Compatibility Baselines, and Protocol Lock

- Run focused Windows probes for discovery, focus, coordinates, DPI, multi-monitor behavior, input, screenshot capture, and Direct3D/native windows.
- Run focused Linux probes and document supported X11/Wayland/session combinations and capability limitations.
- Verify the official MCP Python SDK against MCP `2026-07-28`.
- Lock latest-only/no-Tasks v1 policy.
- Draft TTIC v1 schemas and recommended baseline instrumentation guidance.
- Produce the required discovery reports under `docs/discovery/`.

Exit requirement: platform compatibility reports, MCP compatibility matrix, API sketch, TTIC v1 draft, and no unresolved architecture blocker.

## Phase 2: Standalone Foundation, Timing, Storage, and Session/Concurrency Primitives

- Create Poetry package and typed public models/errors/config.
- Define central session create/attach/list/get/close APIs with explicit IDs.
- Implement configurable `storage_root` and persistent MCP connection registry.
- Implement session IDs/tokens/run namespaces.
- Define common `before_ms`/`after_ms` timing model.
- Establish async-capable internal runtime and synchronous wrappers.
- Implement session-scoped cancellation and per-window lock primitives.
- Prove package imports/runs in a clean environment containing only declared dependencies.

Exit requirement: API examples type-check and two fake sessions run independently without global state.

## Phase 3: Windows and Linux Window Runtime

- Implement registry/locator/bounds behavior behind platform adapters.
- Implement observation/capture services.
- Implement input controller and safety guard.
- Implement Windows Direct3D/native behavior established by discovery.
- Implement the declared Linux v1 capability set.
- Apply common timing fields to executable operations.
- Add platform capability detection and typed unsupported-feature errors.

Exit requirement: created and attached sessions perform real input/observation on supported Windows and Linux fixtures; same-window controls serialize and cleanup releases held input safely.

## Phase 4: Quick Architecture-Validation Spikes

Use the real Phase 2–3 API for four short spikes:

1. Direct3D/native input + observation + video/frame recording.
2. Browser outbound TTIC under realistic HTTP/HTTPS/CSP/mixed-content conditions.
3. Real representative third-party MCP server with MCP `2026-07-28`.
4. Concurrent physical-window session plus independent MCP/TTIC session; cancel/detach/fail one and verify the other remains healthy.

Exit requirement: spike findings are incorporated into the design and no unresolved blocker remains before deeper instrumentation/persistence work.

## Phase 5: Instrumentation Providers and TTIC Contract Matrix

- Implement provider-neutral models/client.
- Integrate official MCP SDK, Streamable HTTP, and stdio as verified.
- Implement synchronous `tools/call`/resource operations; no Tasks.
- Implement TTIC loopback listener, session token registration/auth, versioning, Origin checks, and connection registry.
- Implement TTIC `tools/list` / `tools/call`; optional resources when simple.
- Implement schema fingerprinting.
- Publish recommended instrumentation baseline guidance.
- Add C#, C++, Python, TypeScript/JavaScript, Java, Go, and Rust fixtures and shared protocol tests.

Exit requirement: all seven fixtures pass the shared contract and real MCP normalization works.

## Phase 6: Interaction Sequence Runtime and Evidence

- Implement typed operations and builder/recorder.
- Implement local executor with common timing fields.
- Treat instrumentation calls as barriers.
- Implement partial results and input-state cleanup.
- Implement per-session concurrency and per-window locking in sequence execution.
- Implement structured trace/screenshots and video where reliable with frame fallback.

Exit requirement: mixed semantic/physical/visual sequence executes repeatably while another session remains active.

## Phase 7: Persistence, Replay, and Drift Diagnostics

- Persist complete run packages under `storage_root` with manifest, monotonic timeline, concrete operations, results, provider/protocol/TTIC version, schema fingerprints, observations, instrumentation records, and video/frames when available.
- Implement replay.
- Implement schema/version mismatch diagnostics.
- Implement diagnostics/CLI paths.

Exit requirement: successful and failed runs are inspectable/replayable from stored packages and drift failures are actionable.

## Phase 8: Regression Test Generator

- Generate readable pytest from successful/reproduction interactions.
- Select assertions after observed results are known.
- Optimize first for repeatability/stability, second for diagnostics, third for hand-editability.
- Add isolated pass/fail E2E using only declared dependencies.
- Preserve Playwright-style failure artifacts through the runtime rather than generated boilerplate.

Exit requirement: generated test passes, deliberate target regression fails, and failure evidence is retained.

## Phase 9: Reference Integrations and Application-Author Guidance

- Finalize public examples for direct window control, real MCP, TTIC, interaction recording, replay, and regression generation.
- Publish recommended instrumentation baseline guidance without imposing domain-specific semantics.
- Finalize and test all seven TTIC language fixtures.
- Document main-thread marshaling, development-only instrumentation, security/token handling, and browser integration patterns.

Exit requirement: a developer unfamiliar with any external system can implement a TTIC endpoint and consume TakeTurn using only repository/public documentation.

## Phase 10: Cross-Platform Hardening, Packaging, and Documentation

- Complete Windows and Linux CI matrices.
- Add direct/native GUI test convention.
- Validate wheel/sdist and optional dependency errors.
- Complete protocol/API/CI/troubleshooting docs and explicit v1 non-goals.
- Audit every example and acceptance path for public-API-only usage and standalone assumptions.

Exit requirement: full v1 acceptance suite passes from TakeTurn's declared dependencies and documented SUT fixtures only.

# 20. Acceptance Criteria Summary

## 20.1 Standalone Library

- [ ] `taketurn` installs and imports in a clean environment from declared dependencies.
- [ ] The SOW/design/public protocol documents are sufficient to implement the library without access to another private product/codebase.
- [ ] Public Python API supports storage, sessions, MCP connections, window input, observation, instrumentation, interactions, runs, replay, and regression generation.
- [ ] Examples and generated tests use public APIs rather than private platform modules.

## 20.2 Window Interaction

- [ ] Uninstrumented application can be created/attached, observed, and controlled on supported Windows and Linux environments.
- [ ] Registered-window safety remains enabled by default.
- [ ] Game/native-compatible Windows input passes the Direct3D/native validation suite.
- [ ] Direct3D/hardware-accelerated observation passes the Windows validation suite.
- [ ] Declared Linux capability set passes its integration suite or reports typed capability limitations.
- [ ] Held input is cleaned after every success/failure/cancel/timeout path.

## 20.3 Instrumentation

- [ ] TakeTurn defines a provider-neutral instrumentation API.
- [ ] Real MCP provider supports MCP `2026-07-28`.
- [ ] Streamable HTTP MCP `tools/list` and `tools/call` work.
- [ ] MCP `resources/list` and `resources/read` work when advertised.
- [ ] Legacy MCP revisions/transports are rejected clearly rather than silently downgraded.
- [ ] TTIC runtime hosts a loopback-only WebSocket listener by default.
- [ ] TTIC app registers/authenticates and advertises tools.
- [ ] TTIC `tools/list` and `tools/call` normalize through the same API as real MCP.
- [ ] Optional TTIC resource calls normalize through the same API when implemented.
- [ ] Invalid TTIC auth/origin/protocol are rejected.
- [ ] Provider kind, protocol revision, TTIC version, and schema fingerprint are recorded with persisted interactions.
- [ ] Schema changes are detected on replay.
- [ ] Target applications do not require TakeTurn/Python dependencies.
- [ ] Instrumentation remains optional for black-box interaction.

## 20.4 Interaction Sequences

- [ ] Sequence can contain window-control, observation, and instrumentation operations.
- [ ] Captured operations do not execute until sequence execution begins.
- [ ] Caller-side API issuance latency does not affect sequence timing.
- [ ] Every executable operation supports validated `before_ms` / `after_ms` semantics.
- [ ] Sequence results contain per-operation results and partial evidence after failure.
- [ ] Sequence is persisted in versioned form and can be replayed.
- [ ] Every recorded execution creates a run package with monotonic timeline and required evidence.

## 20.5 Public Integration Surface

- [ ] Active sessions can be listed and every target operation requires explicit `session_id`.
- [ ] MCP endpoints can be registered/connected programmatically and persisted independently from active sessions.
- [ ] Consumers can use immediate operations and captured interactions through public APIs.
- [ ] Consumers can inspect run packages and replay interactions through public APIs.
- [ ] Two independent sessions can operate concurrently without shared mutable session state.
- [ ] Cancelling/closing one session does not terminate the SUT or disturb another session.

## 20.6 Regression Generation

- [ ] Generated test is ordinary readable Python/pytest.
- [ ] Generated test imports `taketurn` and only declared project/test dependencies.
- [ ] Generated test can create/attach the target as explicitly configured.
- [ ] Generated test can replay physical interaction and assert instrumentation results.
- [ ] Generated test passes in an isolated declared-dependency environment.
- [ ] Intentional target regression causes the same test to fail.
- [ ] Failure artifacts are preserved according to policy.

## 20.7 Quality and Scope

- [ ] Unit/integration coverage meets targets; mypy and formatting/linting pass.
- [ ] TTIC protocol documentation and MCP support matrix are complete.
- [ ] No production/non-loopback TTIC listener is enabled by default.
- [ ] No custom TakeTurn scripting DSL is introduced.
- [ ] TTIC v1 fixtures for C#, C++, Python, TypeScript/JavaScript, Java, Go, and Rust all pass the shared contract test without importing TakeTurn.
- [ ] Recommended instrumentation baseline guidance exists but does not impose domain-specific semantic names.
- [ ] Failure artifacts support Playwright-style retention and include video when reliable or timestamped frames when unavailable.
- [ ] Direct3D/native, browser TTIC, real MCP, timing/cancellation, and multi-session spikes are completed using the real baseline API before final hardening.
- [ ] V1 documentation explicitly defers OCR/semantic visual judgement, mobile/remote automation, DOM/accessibility intelligence, macOS, historical MCP versions, MCP Tasks, and intent inference/persistence.

# 21. Appendices

## Appendix A: Main Menu Example — Direct TakeTurn Flow

```python
from taketurn import TakeTurn

turn = TakeTurn(storage_root='.taketurn')
session_id = turn.sessions.attach(window_title='Example Game')

interaction_id = turn.interactions.start(
    session_id=session_id,
    name='main-menu-start',
    stop_on_error=True,
    record_video='on_failure',
)

turn.instrument.call(
    session_id=session_id,
    instrument_id='runtime',
    name='change_scene',
    arguments={'scene': 'menu'},
)
turn.window.click_percent(session_id=session_id, x=0.5, y=0.5)
turn.observe.take_screenshot(session_id=session_id, label='after-menu-click')
turn.instrument.call(
    session_id=session_id,
    instrument_id='runtime',
    name='get_state',
    arguments={'path': 'current_scene'},
)

result = turn.interactions.end(interaction_id=interaction_id, execute=True)
```

The resulting run package contains physical, visual, semantic, and timing evidence.

## Appendix B: Main Menu Example — Promoted Regression Test

```python
from taketurn import TakeTurn


def test_main_menu_starts_game() -> None:
    turn = TakeTurn(storage_root='.taketurn')
    session_id = turn.sessions.attach(window_title='Example Game')
    try:
        turn.instrument.call(
            session_id=session_id,
            instrument_id='runtime',
            name='change_scene',
            arguments={'scene': 'menu'},
        )
        turn.window.click_percent(session_id=session_id, x=0.5, y=0.5)
        turn.observe.take_screenshot(session_id=session_id, label='after-menu-click')
        scene = turn.instrument.call(
            session_id=session_id,
            instrument_id='runtime',
            name='get_state',
            arguments={'path': 'current_scene'},
        )
        assert scene == 'game'
    finally:
        turn.sessions.close(session_id)
```

## Appendix C: Gameplay Example

```python
interaction_id = turn.interactions.start(
    session_id=session_id,
    name='fire-while-moving',
    record_video='on_failure',
)

turn.instrument.call(session_id=session_id, instrument_id='runtime', name='load_scenario', arguments={'name': 'combat_test'})
turn.window.key_down(session_id=session_id, key='w')
turn.window.key_up(session_id=session_id, key='w', before_ms=1200)
turn.window.mouse_move(session_id=session_id, dx=250, dy=-10, relative=True, duration_ms=150)
turn.window.click(session_id=session_id, button='left')
turn.observe.take_screenshot(session_id=session_id, label='after-fire')
turn.instrument.call(session_id=session_id, instrument_id='runtime', name='get_state', arguments={'path': 'player.ammo'})
turn.instrument.call(session_id=session_id, instrument_id='runtime', name='get_state', arguments={'path': 'target.health'})

result = turn.interactions.end(interaction_id=interaction_id, execute=True)
```

A persisted regression can assert that ammo decreased and target health changed while preserving the actual physical movement/fire path.

## Appendix D: Why Instrumentation Does Not Own Input/Screenshots

Duplicating physical input or screenshots through app instrumentation creates two behavior paths that may behave differently. Therefore the division is intentional:

```text
window subsystem      -> physical input + visual evidence
instrumentation       -> semantic setup + semantic state
```

## Appendix E: Design Principles

1. **Standalone first.** The repository documents and implements a complete independent library.
2. **One runtime, many consumers.** All integrations use the same public TakeTurn runtime.
3. **No custom DSL.** Callers use ordinary Python APIs; serialized operations are internal/replay data.
4. **Black-box first.** Applications remain testable without instrumentation.
5. **Semantic side channel when useful.** Instrumentation adds state/setup information pixels cannot provide.
6. **Protocol, not semantics.** Instrumentation transports capabilities but does not prescribe an application model.
7. **Use real MCP when it exists.** Do not duplicate a suitable existing MCP integration with TTIC.
8. **TTIC is intentionally smaller than MCP.** Align useful shapes without claiming conformance.
9. **Physical user actions stay physical.** Instrumentation should not bypass behavior under test.
10. **Explicit timing.** Caller-side decision latency never becomes interaction timing.
11. **Evidence before assertion.** Execute and observe first; persist selected expectations afterward.
12. **Replay concrete operations.** Intent inference is outside v1.
13. **Safety is intrinsic.** Standalone does not mean unrestricted desktop automation.
14. **Validate native behavior.** Real platform compatibility outranks abstraction neatness.
15. **Session isolation is fundamental.** IDs, locks, cleanup, artifacts, and connections are session-scoped.

## Appendix F: Compatibility and Clean-Break Notes

- TakeTurn has no compatibility obligation to a previous private automation architecture.
- Public API and persisted format compatibility begin with TakeTurn's own released versions.
- TTIC begins at version 1; no pre-v1 compatibility is required.
- MCP v1 support targets only `2026-07-28`; older MCP compatibility requires a later explicit scope change.
- Platform-specific implementations may differ substantially between Windows and Linux as long as the public capability model is accurate.
- Consumer-specific job/command IDs are not TakeTurn concepts; consumers map them to TakeTurn session/connection identifiers externally.
- Artifact layouts are rooted under configurable `storage_root`; consumers may export/copy artifacts elsewhere without changing TakeTurn's canonical run records.

## Appendix G: MCP Standards Baseline

Implementation planning must verify current official MCP documentation at execution time. This design was written against MCP `2026-07-28`, released July 28, 2026.

Key baseline assumptions for v1:

```text
protocol core: MCP 2026-07-28
real-MCP client: official current Python SDK preferred
remote transport: Streamable HTTP
local child-process transport: stdio
legacy HTTP+SSE: not supported
tools: supported
resources: supported when advertised
advanced extensions/features: excluded unless low-cost and explicitly justified
```

Do not copy older MCP lifecycle/transport examples into TakeTurn's MCP provider without verifying them against the selected current SDK/specification.


Reference during planning/implementation:

- https://blog.modelcontextprotocol.io/posts/2026-07-28/
- https://modelcontextprotocol.io/

TTIC is separately versioned and is not governed by the MCP specification.

---

**End of Design and Implementation Reference**  
**Document Version:** 1.4  
**Last Updated:** September 17, 2026

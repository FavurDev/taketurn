# Statement of Work — TakeTurn

**Version:** 1.4  
**Date:** 2026-09-17  
Status: Ready for Implementation Planning  
**Companion design:** `taketurn-design.md`

## Overview

TakeTurn is a standalone Python 3.13 library for programmatically interacting with, observing, instrumenting, recording, replaying, and regression-testing running applications. It is intended for Python applications, automated test systems, developer tooling, and human-authored test suites that need a reliable external controller for GUI applications. The library must work when the target application is completely unmodified by using operating-system window discovery, targeted keyboard/mouse input, and window-focused capture. When the target application exposes an instrumentation endpoint, TakeTurn must also be able to discover semantic capabilities, invoke application-defined operations, and read structured state without requiring the application to import or link against TakeTurn.

The project stresses four behaviors that distinguish it from ordinary GUI automation: preservation of proven Direct3D/Windows capture and input behavior; mixed interaction sequences that combine physical input, visual observations, and semantic instrumentation calls; protocol interoperability through real MCP client support plus a lightweight MCP-shaped TakeTurn Instrumentation Contract (TTIC); and promotion of successful live interactions into ordinary Python/pytest regression tests that execute through the same TakeTurn runtime. TakeTurn is test-side infrastructure only. Black-box target applications may be written in any runtime and must never be required to depend on the TakeTurn Python package. For v1, the TTIC application-side contract must be demonstrated and continuously tested with C#, C++, Python, TypeScript/JavaScript, Java, Go, and Rust implementations.

## Goals

- **SG1**: Provide one reusable, standalone Python runtime that any Python consumer and repository regression tests can use for safe window input and observation without duplicating platform-specific automation code.
- **SG2**: Allow a caller or test author to combine window control, window observation, and optional semantic instrumentation into ordered interaction sequences that execute locally with deterministic timing independent of caller-side latency.
- **SG3**: Interoperate with existing MCP-enabled applications as a real MCP client while also offering a simpler language-neutral TTIC WebSocket contract for applications that need only TakeTurn-compatible instrumentation.
- **SG4**: Convert selected successful or bug-reproducing interaction sequences into readable standalone Python/pytest regression tests that depend only on TakeTurn and the system under test.
- **SG5**: Preserve strict target-window safety, reproducible diagnostics, artifacts, schema/version metadata, and actionable failure reporting across explicitly supported Windows and Linux environments.
- **SG6**: Keep application-side integration simple: no TakeTurn dependency, no custom scripting DSL, no universal game/app semantic model, and only a small optional instrumentation contract implemented natively by the target application.
- **SG7**: Treat multiple simultaneous application and instrumentation sessions as a core capability so one controller can safely coordinate independent targets such as a running game and a Blender/Unreal/Photoshop MCP endpoint without global-state collisions.

## Requirements

| ID | Requirement | Priority | Verification Method |
|---|---|---|---|
| SOW-REQ-001 | Package TakeTurn as a standalone Python 3.13 Poetry project whose runtime installs, imports, and executes using only its declared package dependencies. | Critical | Isolated install/import test |
| SOW-REQ-002 | Implement robust window discovery, input, capture, coordinate, focus, and Direct3D/Windows behavior behind platform adapters, validating each behavior with dedicated Windows and Linux integration tests rather than assuming generic GUI automation is sufficient. | Critical | Platform discovery report + GUI E2E |
| SOW-REQ-003 | Provide public APIs for application/session lifecycle, window management, window control, observation, instrumentation, interaction sequences, replay, artifacts, and regression-test generation. | Critical | API contract tests |
| SOW-REQ-004 | Require registered/owned target windows by default; raw arbitrary desktop automation must remain disabled unless explicitly configured. | Critical | Safety unit/integration tests |
| SOW-REQ-005 | Support physical keyboard and mouse actions including key press/down/up, text entry, hotkeys, click, double-click, move, drag, scroll, wait, and explicit-duration holds where the existing platform implementation can support them safely. | Critical | Cross-platform control tests |
| SOW-REQ-006 | Support window-focused observations including screenshots, optional grids/crops, metadata, bounds, and observation identifiers suitable for later coordinate resolution and sequence artifacts. | Critical | Observation integration tests |
| SOW-REQ-007 | Keep instrumentation optional; all physical interaction and observation features must remain usable against completely uninstrumented applications. | Critical | Uninstrumented fixture E2E |
| SOW-REQ-008 | Define one stable instrumentation provider interface normalized around tool discovery/calls and resource discovery/reads. | Critical | Provider contract tests |
| SOW-REQ-009 | Implement a real MCP client provider for MCP 2026-07-28 only in v1, using the official Python SDK when its verified behavior satisfies TakeTurn's client requirements; do not implement historical MCP revisions merely for compatibility. | High | Real MCP integration fixture |
| SOW-REQ-010 | Support the practical official MCP transports needed by the selected SDK, initially Streamable HTTP and stdio; legacy HTTP+SSE compatibility is out of scope unless discovery proves it necessary. | High | Transport integration tests |
| SOW-REQ-011 | Limit MCP v1 behavior to instrumentation-relevant request/response capabilities: `tools/list`, `tools/call`, `resources/list`, and `resources/read`; do not advertise MCP Tasks or other asynchronous extensions, and fail clearly when a required unsupported capability is encountered. | High | MCP capability tests |
| SOW-REQ-012 | Define TTIC as JSON-RPC 2.0 over an outbound application-to-TakeTurn WebSocket connection with MCP-aligned method names, tool schemas, and structured result conventions. | Critical | TTIC protocol integration tests |
| SOW-REQ-013 | TTIC must not require the target application to import TakeTurn or Python; v1 must prove the contract is implementable natively in C#, C++, Python, TypeScript/JavaScript, Java, Go, and Rust without TakeTurn language bindings. | Critical | Seven-language TTIC fixture tests |
| SOW-REQ-014 | TTIC must clearly document that it is MCP-shaped but not a conforming MCP server and must not claim generic MCP-client interoperability. | High | Documentation review |
| SOW-REQ-015 | TTIC must minimally support capability discovery and invocation equivalent to `tools/list` and `tools/call`; `resources/list` and `resources/read` should be supported when implementation remains simple. | Critical | Protocol tests |
| SOW-REQ-016 | Permit arbitrary application-defined tool/resource names and JSON-serializable schemas; TakeTurn must not define universal game, editor, browser, or app semantics. | Critical | Provider tests with arbitrary schemas |
| SOW-REQ-017 | Allow live instrumentation calls outside sequences and recorded instrumentation operations inside sequences using the same public API semantics; every instrumentation call is blocking request/response in v1 and must wait for a result or bounded timeout before the sequence proceeds. | Critical | Mixed live/recorded tests |
| SOW-REQ-018 | Support interaction sequence capture without introducing a user-facing DSL; sequences must be typed internal operations created through normal TakeTurn Python API calls. | Critical | API/code review |
| SOW-REQ-019 | When sequence capture is active, record supported control, observation, and instrumentation operations without executing them until the sequence is finalized, unless an explicitly documented capture mode requires otherwise. | Critical | Sequence recorder tests |
| SOW-REQ-020 | Execute finalized sequences locally in deterministic order with explicit logical timing; every executable public operation must accept optional non-negative `before_ms` and `after_ms` delays with zero defaults, and caller-side latency between API calls must never become recorded interaction timing. | Critical | Timing integration test |
| SOW-REQ-021 | Persist sequence provenance including operation type, arguments, timing, instrumentation provider type, protocol/version metadata, and tool/resource schema fingerprints where available. | High | Persistence schema tests |
| SOW-REQ-022 | Capture Playwright-inspired evidence for sequence execution including step results, screenshots/observations, instrumentation results, timing, warnings/errors, and per-interaction video when a reliable backend is available; if video encoding/capture is unavailable, preserve timestamped frame evidence without failing the interaction solely for missing video. | High | Artifact E2E tests |
| SOW-REQ-023 | Permit persisted sequences to be replayed later against a launched or attached application and produce equivalent structured result envelopes. | Critical | Replay E2E test |
| SOW-REQ-024 | Detect and clearly report instrumentation schema drift during replay when a recorded MCP/TTIC tool or resource contract no longer matches its stored fingerprint. | High | Schema-drift regression test |
| SOW-REQ-025 | Generate readable ordinary Python/pytest regression tests from selected interactions; generated tests must import TakeTurn directly and depend only on declared project/test dependencies. | Critical | Generated-test E2E |
| SOW-REQ-026 | Generated regression tests must be able to create or attach to a session, bind its window and optional instrumentation endpoint, execute interaction operations, assert selected structured results, preserve run artifacts, and cleanly detach TakeTurn resources without requiring shutdown of the system under test. | Critical | Isolated generated-test E2E |
| SOW-REQ-027 | Expose a complete public Python API for session management, window management, control, observation, instrumentation, sequence lifecycle, replay, run inspection, and diagnostics so external consumers do not need private internals or duplicated platform code. | Critical | Public API contract tests |
| SOW-REQ-028 | Define actionable typed exceptions for window, input, observation, instrumentation, MCP, TTIC, sequence, replay, launch, schema-drift, and regression-generation failures. | High | Error-contract unit tests |
| SOW-REQ-029 | Use Loguru where library logging is appropriate and maintain strict public typing compatible with mypy; optional platform/MCP dependencies must fail lazily with actionable messages. | High | Static analysis + dependency tests |
| SOW-REQ-030 | Unit tests must run headlessly; real GUI tests must be opt-in or routed to configured GUI runners, and no unit test may depend on a user's desktop state. | Critical | CI configuration inspection |
| SOW-REQ-031 | Treat third-party MCP endpoint identity separately from window/process identity; TakeTurn must not assume an MCP server controls the same application window without explicit binding/configuration. | High | Binding/identity tests |
| SOW-REQ-032 | Default instrumentation networking to loopback/local process scope with authentication/token support for TTIC and explicit opt-in for remote endpoints. | Critical | Security integration tests |
| SOW-REQ-033 | Support both creating sessions around newly started targets and attaching sessions to already-running applications/windows or instrumentation targets; closing/detaching a TakeTurn session must never implicitly terminate or restart the system under test. | Critical | Session creation/attach lifecycle E2E |
| SOW-REQ-034 | Generate and propagate a cryptographically strong per-session identifier/token for TakeTurn-provisioned TTIC connections so multiple simultaneous instrumented instances are unambiguously bound to the correct session. | Critical | Multi-instance TTIC binding tests |
| SOW-REQ-035 | Provide first-class concurrent session handling from v1 through a central session registry: multiple active sessions must operate independently with session-scoped windows, instrumentation bindings, pressed-input state, run artifacts, lifecycle, and cancellation. | Critical | Multi-session concurrency E2E |
| SOW-REQ-036 | Serialize conflicting physical control against the same target window by default while permitting independent sessions/targets to execute concurrently; no mutable process-wide singleton may hold session-specific window, instrumentation, timing, or artifact state. | Critical | Concurrency/locking tests |
| SOW-REQ-037 | Publish a recommended baseline instrumentation profile for application authors covering useful readiness, state, reset, setup, and deterministic-test concepts while keeping all domain-specific tool/resource names optional and application-defined. | High | Guidance review + fixture examples |
| SOW-REQ-038 | Version TTIC independently from the TakeTurn Python package and MCP; persist the negotiated TTIC version in session and sequence metadata and reject unsupported TTIC major versions with actionable diagnostics. | High | TTIC version negotiation tests |
| SOW-REQ-039 | Provide small tested TTIC reference fixtures for C#, C++, Python, TypeScript/JavaScript, Java, Go, and Rust that connect, authenticate, expose at least two tools, answer `tools/list`/`tools/call`, and disconnect cleanly. | Critical | Cross-language CI matrix |
| SOW-REQ-040 | Define TakeTurn v1 scope around Windows/Linux window input, window observation, optional MCP/TTIC instrumentation, session concurrency, interaction recording/replay, run artifacts, and pytest regression generation; OCR, semantic visual interpretation, intent inference, mobile automation, remote-machine control, DOM/accessibility intelligence, macOS support, and full historical MCP compatibility are explicitly deferred. | Critical | Scope/documentation review |
| SOW-REQ-041 | Schedule short architecture-validation spikes after the baseline public API, timing contract, and initial window primitives exist: Direct3D/native capture/input, browser TTIC, real third-party MCP, and simultaneous multi-session operation must all be proven before regression-generation/final hardening phases. | Critical | Phase-gate spike reports |

| SOW-REQ-042 | Provide a configurable TakeTurn `storage_root` that contains persistent connection definitions, session metadata, run packages, protocol/schema metadata, and other TakeTurn-owned internal state; no subsystem may silently write persistent data outside this root except caller-requested exports. | Critical | Storage-root isolation tests |
| SOW-REQ-043 | Provide a programmatic MCP connection registry API that can connect/register, list, inspect, reconnect, and remove named MCP connection definitions; connection details must be persistable under `storage_root`, while secrets/credentials must be redacted from logs and run artifacts and stored only through an explicitly documented secure mechanism. | Critical | MCP registry persistence tests |
| SOW-REQ-044 | Provide a central session registry API to create/attach sessions, list current active sessions, inspect a session by ID, and close/detach a session; every runtime operation in window control, observation, instrumentation, interaction recording, and replay must require an explicit `session_id`. | Critical | Session registry/API contract tests |
| SOW-REQ-045 | TakeTurn v1 must not expose SUT restart/kill semantics as a testing capability; session close/detach releases only TakeTurn-owned resources and must not terminate the controlled application. Process lifecycle outside TakeTurn sessions remains the caller/test harness responsibility. | Critical | Non-termination lifecycle E2E |
| SOW-REQ-046 | Cancellation, timeout, exception, and normal session close must perform idempotent session-scoped cleanup: release only that session's held keys/buttons, stop/finalize its recording, flush its timeline/run manifest, settle or abandon pending instrumentation calls safely, close TakeTurn-owned sockets/tasks, and leave other sessions untouched. | Critical | Cancellation/cleanup fault-injection suite |
| SOW-REQ-047 | Every recorded interaction execution, successful or failed, must produce an inspectable run package under `storage_root/runs/<run-id>/` containing a manifest, monotonic timeline, recorded operations, screenshots/frames, instrumentation request/result records, warnings/errors, and video when available; the package must remain available to callers according to retention policy. | Critical | Run-package E2E |
| SOW-REQ-048 | TakeTurn v1 must explicitly support Windows and Linux. Platform capabilities must be queryable per session; unsupported platform/backend features must fail with typed capability errors. macOS is deferred rather than best-effort v1 support. | Critical | Windows/Linux CI + capability tests |
| SOW-REQ-049 | Persist and replay the concrete operations TakeTurn actually executed; higher-level interaction intent reconstruction or semantic intent persistence is out of scope for v1 and remains the responsibility of the calling application. | High | Scope/schema inspection |

## Reference Documents & File Locations

- `taketurn-design.md` — detailed TakeTurn design and implementation reference, including API examples, MCP/TTIC protocol details, interaction models, regression generation, diagnostics, storage, concurrency, and extended risk discussion.
- MCP specification and official Python SDK documentation for the selected latest supported protocol revision; exact versions must be verified during pre-implementation research.
- Windows and Linux platform/API documentation relevant to window discovery, targeted input injection, client-area capture, DPI/scaling, compositor behavior, and process/window identity.
- Current official Model Context Protocol specification and official Python SDK documentation for the MCP revision selected during discovery; pin the SDK version in `pyproject.toml` after verifying tool/resource client flows.
- Playwright documentation for artifact-retention patterns such as screenshots, trace-like timelines, and video-on-failure behavior used as design inspiration for TakeTurn run packages.

## Working Agreement

TakeTurn is a greenfield standalone library and must be implementable from this SOW, its companion design document, public platform documentation, and public protocol specifications alone. Use Python 3.13, Poetry, Loguru, pytest, and mypy. The package must use a `src/` layout and expose typed public APIs while keeping operating-system and protocol dependencies behind adapters. Generated repository tests may depend on TakeTurn, pytest, and explicitly declared SUT/test dependencies only. The target application must never be required to import, link, embed, or vendor TakeTurn; application instrumentation is out-of-process and language neutral.

Test isolation is non-negotiable. Unit tests must use fake window/platform/instrumentation adapters and require no live desktop. Protocol tests should use local ephemeral servers/processes. Real GUI and Direct3D tests must be marked and executed only on runners with a desktop session. Network access outside loopback must not be required by the default suite. Sequence tests must use explicit timing and deterministic fixture state rather than wall-clock delays introduced by the caller between API operations. All executable operations use the common `before_ms`/`after_ms` timing contract, and instrumentation calls are synchronous barriers in v1: request, response-or-timeout, then continuation. Concurrency is a core design constraint rather than a later optimization; session-specific state must never live in mutable process-wide singletons, and independent sessions must be able to operate simultaneously. Scope is limited to safe target-window interaction, observation, optional instrumentation, sequence recording/replay, and regression-test support. Do not build a general RPA platform, an autonomous reasoning system, a custom scripting language, application-side language SDKs, OCR/semantic visual reasoning, mobile/remote automation, or a universal semantic model. Prefer the smallest stable public API and latest MCP support over broad backward compatibility. Preserve existing Windows-specific behavior when generic abstractions would reduce reliability.

## Pre-Implementation Research

Before architecture is finalized, the implementation team must complete and record focused spikes. The design intentionally separates window registry/discovery, screenshots/observations, coordinate resolution, safety, input, action logging, instrumentation providers, sessions, and run storage; research must validate that these boundaries map cleanly to real Windows and Linux platform behavior. The project has also selected a provider model for instrumentation: a real MCP client plus a smaller TTIC WebSocket provider normalized behind one interface. The following research must convert those design assumptions into verified implementation facts.

1. **Windows/Linux platform spike.** Build minimal probes for window enumeration, client-area bounds, foreground/focus behavior, keyboard/mouse injection, screenshot capture, DPI/scaling, multi-monitor coordinates, and hardware-accelerated/Direct3D windows. Record which APIs/backends are reliable and where platform-specific adapters are required. **Verified (Phase 1 Sprints 1-3):** probes/windows/* and probes/linux/* confirm Win32 APIs (EnumWindows, GetClientRect, SendInput, BitBlt) are reliable; hardware-accelerated capture via ctypes-only BitBlt/PrintWindow/WGC recorded as NEGATIVE_RESULT (see probes/windows/capture_accelerated.py); Linux X11/Wayland/headless axes mapped in docs/discovery/linux-platform.md.
2. **MCP SDK/version spike.** Pin a candidate official MCP Python SDK and prove `tools/list`, `tools/call`, `resources/list`, and `resources/read` against an MCP server using the latest target revision, preferably 2026-07-28. Verify whether the SDK silently negotiates older revisions, requires initialization/session behavior not desired by TakeTurn, exposes Streamable HTTP and stdio cleanly, and how it reports unsupported capabilities. The outcome must state exactly which version TakeTurn supports rather than relying on "latest" at runtime. **Verified (Phase 1 Sprints 1-2):** official SDK pinned at mcp 2.2.0 (pyproject.toml, probes/mcp/VERSION_PIN.md); stdio + Streamable HTTP parity confirmed via probes/mcp/probe_transports.py; revision guard verdict FEASIBLE_WITH_CAVEATS (probes/mcp/probe_revision_guard.py).
3. **Existing MCP application spike.** Select at least one practical existing MCP integration representative of the intended ecosystem and prove that TakeTurn can discover/call it without assuming the MCP endpoint maps automatically to a particular GUI window. Record authentication, startup, transport, and lifecycle pain points.
4. **TTIC browser spike.** Create a tiny browser fixture that opens an outbound WebSocket to a local TakeTurn listener and implements `tools/list`/`tools/call`. Verify behavior from both HTTP and HTTPS origins, including CSP, mixed-content, Origin headers, port discovery, reconnection, and token handling. If browser restrictions make raw `ws://127.0.0.1` unreliable, choose and document the simplest viable local transport strategy before implementing the full contract.
5. **Native-engine threading spike.** Implement a minimal TTIC-style endpoint in at least one native/game-engine fixture or representative test process and verify that tool calls requiring engine state are marshalled safely onto the application's main/game thread. Document timeout and cancellation behavior rather than allowing the WebSocket thread to mutate engine state directly.
6. **Timing-contract spike.** After the baseline public API exists, exercise `before_ms`/`after_ms`, key-down/key-up holds, screenshot delays, and blocking instrumentation calls. Prove that caller-side API issuance latency is absent from recorded timing and that timeouts/cleanup are deterministic without inventing a DSL.
7. **Direct3D/native spike.** Immediately after the baseline window API is operational, prove input, observation, and per-interaction recording against a representative Direct3D/native window so the project does not mistake simple fixture success for game compatibility.
8. **Multi-session concurrency spike.** Run at least two independent sessions simultaneously—for example a game window/TTIC target plus a real or fixture MCP target—cancel, detach, or fail one session, and prove the other remains healthy with isolated windows, tokens, held-input state, artifacts, and cancellation.
9. **Generated-test isolation spike.** Generate a minimal pytest from a recorded interaction, create a clean environment containing only TakeTurn, pytest, and the fixture application's declared dependencies, verify that it passes, introduce a deliberate regression, and verify that the same test fails with useful Playwright-style artifacts.
10. **Security spike.** Prove window ownership enforcement, TTIC token/origin validation, per-session identity, remote-endpoint opt-in, secret redaction from artifacts, and safe TakeTurn cleanup after malformed protocol input. Record whether MCP authentication is delegated entirely to the official SDK/provider or requires TakeTurn configuration.

The platform/MCP/version research must be completed before architecture is locked. The Direct3D, browser-TTIC, real-MCP, timing, and concurrency spikes are deliberately scheduled immediately after the baseline API and initial window runtime exist so they validate the real proposed implementation rather than disposable prototypes. Those spikes are phase gates before persistence/regression generation and final hardening; discovered incompatibilities must be reflected in `taketurn-design.md` and the implementation plan before later phases proceed.

## Project Structure

```text
taketurn/
├── pyproject.toml
├── README.md
├── src/
│   └── taketurn/
│       ├── __init__.py
│       ├── errors.py
│       ├── models.py
│       ├── session.py
│       ├── runtime.py
│       ├── timing.py
│       ├── concurrency.py
│       ├── artifacts.py
│       ├── window/
│       │   ├── registry.py
│       │   ├── management.py
│       │   ├── control.py
│       │   ├── observe.py
│       │   └── adapters/
│       ├── instrument/
│       │   ├── base.py
│       │   ├── manager.py
│       │   ├── mcp.py
│       │   ├── ttic.py
│       │   └── schemas.py
│       ├── sequence/
│       │   ├── models.py
│       │   ├── recorder.py
│       │   ├── executor.py
│       │   └── persistence.py
│       └── regression/
│           └── generator.py
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── e2e/
│   └── fixtures/
│       ├── gui_app/
│       ├── ttic_app/
│       └── mcp_server/
└── docs/
    └── instrumentation-contract.md
```

## Implementation Details

### src/taketurn/session.py

Define the central `SessionRegistry` and immutable/session-scoped `SessionRecord` models. The registry creates or attaches sessions, returns stable opaque `session_id` values, lists active sessions, resolves session metadata, and closes/detaches sessions. Runtime APIs do not rely on an implicit current session: every window, observe, instrument, interaction, and replay operation accepts an explicit `session_id`. A session may bind a target window/process identity and zero or more instrumentation connections, but closing the session never terminates or restarts the SUT. Each session owns its TTIC token when provisioned, held-input state, active run IDs, lifecycle/cancellation state, and synchronization primitives. Multiple sessions must remain independently usable without mutable global session state.

### src/taketurn/runtime.py, timing.py, and concurrency.py

Define the shared execution substrate used by immediate calls, recorded sequences, and concurrent session-ID-routed operations. `timing.py` owns one `OperationTiming` contract with validated non-negative `before_ms` and `after_ms` values; executable window, observation, and instrumentation methods must apply `before_ms`, execute/await the operation, then apply `after_ms`. `runtime.py` coordinates async-capable internal execution and exposes synchronous wrappers suitable for ordinary pytest usage. `concurrency.py` owns per-session task/cancellation coordination and per-window control locks. Independent sessions/targets may execute concurrently, but conflicting physical control against the same window must serialize by default. No module may use process-wide mutable state for current window, current instrumentation provider, held keys/buttons, artifacts, or interaction capture.

### src/taketurn/window/*

Implement the visual subsystem as neutral services for registry/ownership, management, physical control, observations, coordinates, capture, and platform adapters. Public operations must remain target-window-relative and safety-checked. `WindowController` should provide key, mouse, drag, scroll, wait, and duration-aware actions; `WindowObserver` should produce stable observation records with image paths/bytes, client/window bounds, coordinate metadata, and optional grid/crop helpers. Low-level Windows and Linux logic must stay behind adapter interfaces so tests can substitute fakes; macOS is explicitly deferred from v1. Direct3D/Windows behavior established by the Phase 1 platform spike and documented platform tests is authoritative for v1 compatibility.

### src/taketurn/instrument/base.py and manager.py

Define protocol-neutral `InstrumentProvider` interfaces and normalized models such as `InstrumentTool`, `InstrumentResource`, `InstrumentCallResult`, and `InstrumentReadResult`. `InstrumentClient`/manager must expose `list_tools()`, `call(name, arguments)`, `list_resources()`, and `read(uri)` without leaking provider-specific SDK objects. It must preserve provider name/version/endpoint metadata, normalize structured JSON content where possible, retain raw diagnostic content when normalization is impossible, and provide schema fingerprints used by sequence persistence. Provider connection must be optional, lazy, independently closable from the application process/window lifecycle, and session-scoped. Normal instrumentation calls are synchronous barriers in v1: `call()` does not return until the provider returns a final response or the configured timeout elapses. The MCP provider must not advertise Tasks support.

### src/taketurn/instrument/mcp.py

Implement the real MCP provider using the official Python SDK version selected during research. Support only the chosen latest MCP revision for v1 and only instrumentation-relevant client capabilities. Streamable HTTP and stdio should be supported when the SDK permits them without custom protocol reimplementation. Map MCP tool definitions and resource descriptors into TakeTurn models, normalize `structuredContent` and resource content, and surface unsupported task/input-required/subscription behavior as explicit `UnsupportedInstrumentationCapabilityError` rather than silently hanging. Authentication and transport failures must retain enough context for diagnosis without logging credentials.

### src/taketurn/instrument/ttic.py and schemas.py

Implement TTIC as TakeTurn's intentionally small application-side compatibility contract. TakeTurn hosts a loopback WebSocket listener; an instrumented application connects outward with a token and identifies itself. Messages use JSON-RPC 2.0 envelopes and MCP-aligned operations, minimally `tools/list` and `tools/call`, with optional `resources/list` and `resources/read`. A connecting application must present the expected session identity/token before capability access; TTIC has its own independently versioned protocol identifier. Tool records use `name`, `description`, and JSON Schema `inputSchema`; successful calls may return `structuredContent`. TTIC does not implement the full MCP initialization, auth, extension, sampling, prompt, task, or transport requirements and must never be advertised as MCP. The module must validate message size, request IDs, timeouts, origins/tokens where applicable, malformed JSON, duplicate responses, disconnections, and reconnection behavior. Documentation must include a recommended—but non-mandatory—baseline integration profile and compact working fixtures for C#, C++, Python, TypeScript/JavaScript, Java, Go, and Rust.

### src/taketurn/sequence/*

Define typed `InteractionSequence` and operation variants for window control, observation, instrumentation calls, instrumentation reads, and explicit waits/timing. `InteractionRecorder` must capture compatible normal API operations rather than exposing a new language. `InteractionExecutor` must execute a finalized sequence locally in order, capture step timing/results, guarantee key/button cleanup on interruption, and optionally record video/frames through artifact services. `persistence.py` must serialize a versioned portable representation containing provider identity, protocol/version metadata, tool/resource schema fingerprints, window targeting metadata, and artifact references. Replay must detect incompatible sequence versions and instrumentation schema drift before performing unsafe or misleading operations.

### src/taketurn/artifacts.py

Provide a `StorageManager` rooted at the configured `storage_root` plus run-package creation/finalization services. Persistent TakeTurn-owned state belongs under this root, including `connections/`, `sessions/`, and `runs/`. Every recorded execution creates `runs/<run-id>/` with `manifest.json`, a monotonic `timeline.jsonl`, the concrete interaction/operation representation, observation images/frames, instrumentation request/results, warnings/errors, and video when available. Run packages exist for successful and failed recordings, subject only to explicit retention policy. Artifacts must redact secrets/tokens, avoid embedding large binary blobs directly in JSON, and never escape the configured storage root except through an explicit export API.

### src/taketurn/regression/generator.py

Generate stable Python/pytest source from an already-executed interaction and caller-selected expectations. The generator must emit ordinary TakeTurn API calls with explicit `session_id` routing, not deserialize an opaque macro and call a hidden runner unless the caller explicitly asks for replay-based tests. Generated code must create/attach the required session, reference persisted/programmatically configured instrumentation connections when used, perform physical operations and selected observations, make normal Python assertions on structured results, and close/detach TakeTurn resources without terminating the SUT. Generated tests must not depend on undeclared orchestration or automation frameworks. Generation should prefer semantic assertions over brittle whole-image comparisons and preserve comments identifying the original interaction ID/schema fingerprints for provenance.

### src/taketurn/errors.py and models.py

Define stable typed data and exception contracts shared across the library. Required exception families include `TakeTurnError`, `WindowNotFoundError`, `WindowOwnershipError`, `WindowFocusError`, `InputRejectedError`, `ObservationError`, `InstrumentationError`, `InstrumentationConnectionError`, `InstrumentationTimeoutError`, `UnsupportedInstrumentationCapabilityError`, `InstrumentationSchemaDriftError`, `SequenceError`, `SequenceVersionError`, `ReplayError`, `LaunchError`, and `RegressionGenerationError`. Models must avoid importing types. Pydantic or dataclass usage should be chosen during discovery based on dependency cost, but public serialization must be explicit and versioned.

### src/taketurn/__init__.py and README.md

Expose a deliberately small top-level API centered on a `TakeTurn` runtime with `storage_root`, a session registry, an instrumentation-connection registry, and explicit session-ID-routed operation services. Do not expose platform-adapter implementation classes as the recommended API. README examples must show four workflows: uninstrumented GUI control/observation; real MCP instrumentation; TTIC instrumentation; and generated pytest regression. Documentation must state prominently that applications do not install TakeTurn and that TTIC is MCP-shaped, not a conforming MCP server.

### tests/unit/*

Unit tests must cover models, coordinate conversion, window ownership/safety, control validation, observation metadata, provider normalization, TTIC JSON-RPC parsing/validation, MCP adapter mapping through fakes, sequence recording/execution logic, persistence versioning, schema fingerprints, artifact redaction, and regression-source generation. These tests must require no GUI, external network, MCP server, or live application. Critical safety and sequence modules should target at least 90% branch coverage; other new runtime modules should target at least 85% line coverage.

### tests/integration/* and tests/e2e/*

Integration fixtures must prove TTIC over loopback WebSocket, real MCP provider behavior against a local fixture server, launch/attach behavior, mixed control-observe-instrument sequences, replay, schema drift, and generated regression execution. E2E GUI tests must include an uninstrumented app plus a TTIC-instrumented app and should include a Windows Direct3D representative when the environment permits. GUI tests must be explicitly marked and skipped cleanly when no interactive desktop is available.

## Error Handling Strategy

TakeTurn must fail predictably and leave the desktop/application in a safe state. **Invalid API or sequence input** must raise `ValueError` for simple caller validation or a specific `SequenceError`/`InputRejectedError` when the request is syntactically valid but unsafe; errors must include the rejected operation and safe bounds/alternatives where applicable. **Window/process failures** such as missing windows, dead processes, changed ownership, focus failure, or out-of-bounds coordinates must raise the corresponding `WindowNotFoundError`, `WindowOwnershipError`, `WindowFocusError`, or `InputRejectedError` and must not fall back to arbitrary active-window control.

**Observation failures** such as unavailable capture backend, minimized/unrenderable windows, black/stale capture detection, invalid crop metadata, or artifact-write failure must raise `ObservationError` or a platform-specific subclass while retaining window and backend diagnostics. **Instrumentation failures** must distinguish connection/auth/transport errors, JSON-RPC/protocol errors, tool-level application errors, timeouts, unsupported MCP capabilities, and schema drift. TTIC malformed JSON, unknown request IDs, duplicate responses, oversized messages, and disconnects must not crash the listener; affected calls fail with `InstrumentationError` subclasses and the provider remains recoverable where safe.

**Mid-sequence failure** must stop later steps by default, release held keys/mouse buttons, finalize currently available artifacts, disconnect transient resources, and return/raise with the failing step index and prior successful step results. **Post-failure reuse** must permit a new session or replay after failure without stale recorder state, leaked WebSocket tasks, or held input; TakeTurn must not restart or terminate the SUT as part of this recovery. Cleanup failures must be reported without masking the primary exception. Optional dependencies missing on unsupported platforms must produce actionable lazy errors rather than preventing `import taketurn` on headless machines.

## Testing Requirements

The test suite must use pytest and separate headless correctness from real-GUI proof. **Unit suite:** validate all public models, invalid values, sequence versions, schema fingerprints, artifact path constraints, TTIC message parsing, timeout mapping, MCP normalization, regression source generation, coordinate conversions, safety checks, and cleanup idempotency. Assert exact exception classes and important diagnostic fields rather than only truthy failure. Unit tests use fake adapters/providers and must run on ordinary CI without a display.

**Window integration suite:** with a small deterministic GUI fixture, assert registration/ownership, focus, key press/down/up, explicit-duration hold, client-relative click, drag, scroll, screenshot capture, observation IDs, bounds-change handling, session detach/cleanup, and refusal to touch unrelated windows. On Windows, include the existing Direct3D-capable capture/input path or an equivalent fixture to prove implementation handles hardware-accelerated applications.

**TTIC suite:** run a local TakeTurn listener and fixture application/client; assert token/identity handshake, `tools/list`, `tools/call`, optional resource operations, arbitrary JSON Schema arguments, structured results, malformed messages, duplicate IDs, timeout/disconnect, reconnection policy, message-size limits, and main-thread dispatch behavior in the representative native fixture. **MCP suite:** use the pinned official SDK and local current-version server; assert tool/resource discovery, calls/reads, Streamable HTTP, stdio, unsupported capabilities, authentication configuration where testable, and no accidental dependency on legacy SSE.

**Sequence suite:** assert queueing versus execution, explicit logical timing, mixed physical/visual/semantic operations, failure short-circuit, input cleanup, persistence round-trip, replay, schema-drift detection, and artifact manifests. **Generated-regression E2E:** create a clean virtual environment with TakeTurn, pytest, and only the fixture application dependencies; execute generated pytest successfully, introduce a known behavior regression, rerun the same test, and assert failure plus retained evidence. **Public-API integration suite:** verify all documented workflows use only supported public TakeTurn APIs and do not require private platform internals. Critical modules should meet the coverage thresholds stated in Implementation Details, and the full headless suite must pass with zero network calls outside loopback.

## Implementation Phases

### Phase 1 — Platform discovery, compatibility baselines, and protocol lock

Build focused platform probes and establish Windows/Linux compatibility baselines for window discovery, input, observation, focus, DPI/scaling, multi-monitor coordinates, and hardware-accelerated/Direct3D capture. Verify the official MCP Python SDK against MCP 2026-07-28 and finalize TTIC/MCP scope. This phase is research/design plus minimal probes only; do not build throwaway full-system prototypes. **Exit criterion:** platform compatibility report, MCP support matrix, public API sketch, TTIC v1 message/schema draft, and no unresolved architecture blocker remains.

### Phase 2 — Standalone package, baseline API, timing, and session primitives

Create the Poetry package, public models/errors/config, configurable `storage_root`, central session registry (`create`/`attach`/`list_active`/`get`/`close`), stable session IDs/tokens, persistent MCP connection registry, common `before_ms`/`after_ms` timing contract, async-capable internal runtime, synchronous pytest-facing wrappers, and concurrency/session-isolation primitives. **Exit criterion:** package imports independently; two fake sessions execute independently through explicit session IDs; MCP definitions persist under the configured root; timing contract tests pass; API examples compile/type-check.

### Phase 3 — Implement window input/observation runtime

Implement registry, discovery, bounds, control, observation, coordinate, focus, Direct3D/Windows behavior, Linux behavior, and safety behind the standalone API. Prefer platform-specific implementations where generic automation is unreliable. **Exit criterion:** created and attached sessions both control/observe real Windows and Linux fixtures; Windows Direct3D/native behavior is proven; same-window control locking and held-input cleanup are verified.

### Phase 4 — Early architecture-validation spikes

Using the actual Phase 2–3 API—not disposable prototypes—run four short spikes: (A) Direct3D/native control + screenshot + video/frame capture; (B) browser outbound TTIC WebSocket under realistic HTTP/HTTPS/CSP conditions; (C) a real third-party/representative MCP server using MCP 2026-07-28; and (D) simultaneous multi-session operation such as game + MCP target with one session cancelled/detached or deliberately failed during the run. **Exit criterion:** spike reports identify no unresolved blocker; necessary transport/capture/concurrency changes are folded into the design before instrumentation/persistence work continues.

### Phase 5 — Instrumentation providers and TTIC language contract

Implement normalized instrumentation models, the real MCP provider, TTIC listener/registration/token/version handling, synchronous request/response calls, schema fingerprinting, optional resources, and the recommended baseline instrumentation guidance. Add working TTIC fixtures for C#, C++, Python, TypeScript/JavaScript, Java, Go, and Rust. **Exit criterion:** all seven fixtures pass one shared `tools/list`/`tools/call` contract suite; real MCP normalization passes; unsupported Tasks/legacy versions fail clearly.

### Phase 6 — Interaction recording, deterministic execution, and evidence

Implement sequence capture/builder/executor, local ordered execution, common timing fields, instrumentation barriers, per-window locks, partial results, cleanup, screenshots, trace artifacts, and per-interaction video where reliable with frame fallback. **Exit criterion:** one mixed sequence combining semantic setup, physical input, screenshots, semantic verification, and deliberate timing records and executes repeatably while another independent session remains active.

### Phase 7 — Persistence, replay, schema/version drift, and diagnostics

Persist versioned interaction manifests/results, provider/protocol metadata, timing, TTIC version, schema fingerprints, artifact references, and replay configuration as complete run packages under `storage_root`. Implement replay and clear mismatch diagnostics. **Exit criterion:** a completed run package can be inspected/replayed later against a newly created or attached compatible session, and intentionally changed TTIC/tool schemas produce deterministic pre-execution drift diagnostics.

### Phase 8 — Regression generation and isolated execution

Generate stable ordinary Python/pytest tests from selected interactions and assertions. Optimize first for repeatability/stability, second for diagnosability, and third for hand-editability. **Exit criterion:** generated test passes in a clean environment containing TakeTurn, pytest, and only declared SUT dependencies, then fails after a deliberate regression while preserving configured Playwright-style artifacts.

### Phase 9 — Reference integrations and instrumentation authoring guidance

Publish complete public integration examples and recommended TTIC/MCP instrumentation guidance for application authors without making the baseline profile mandatory. Add reference fixtures for C#, C++, Python, TypeScript/JavaScript, Java, Go, and Rust. **Exit criterion:** each supported-language fixture follows the documented TTIC contract without importing TakeTurn, and all example consumers use only public TakeTurn APIs.

### Phase 10 — Cross-platform hardening, CI, packaging, and documentation

Run Windows and Linux GUI suites, concurrency stress tests, seven-language TTIC CI, packaging/install checks, MCP/TTIC troubleshooting, security tests, and explicit unsupported-platform capability checks. **Exit criterion:** v1 acceptance suite passes, wheel/sdist installs cleanly, documented scope/non-goals are accurate, and release artifacts contain no dependency.

## Acceptance Criteria

- [ ] `taketurn` installs and imports under Python 3.13 in an isolated environment with absent. (SG1, SOW-REQ-001)
- [ ] Windows Direct3D/native and Linux visual-control behavior passes the platform compatibility suite. (SG1, SOW-REQ-002)
- [ ] An uninstrumented fixture application can be associated with a created or attached session, focused, physically controlled, observed, and detached from TakeTurn without terminating the SUT. (SG1, SOW-REQ-007)
- [ ] Unsafe input to an unregistered or non-owned window is rejected by default with a typed error. (SG5, SOW-REQ-004)
- [ ] Public APIs expose session, window, observe, instrument, sequence/replay, artifact, and regression-generation capabilities without importing types. (SG1, SOW-REQ-003)
- [ ] A real current-version MCP fixture can be connected through TakeTurn and supports tool list/call plus resource list/read through the normalized instrumentation API. (SG3, SOW-REQ-009)
- [ ] TakeTurn v1 does not require legacy MCP HTTP+SSE compatibility and documents its exact supported MCP revision/SDK version. (SG3, SOW-REQ-010)
- [ ] Unsupported MCP capabilities return an explicit unsupported-capability failure rather than hanging or silently succeeding. (SG5, SOW-REQ-011)
- [ ] A non-Python TTIC fixture can connect outward to TakeTurn via loopback WebSocket and expose at least two arbitrary tools without linking TakeTurn. (SG6, SOW-REQ-012)
- [ ] TTIC `tools/list` returns MCP-aligned tool names, descriptions, and JSON Schema input definitions, and `tools/call` returns structured JSON results. (SG3, SOW-REQ-015)
- [ ] Documentation states that TTIC is MCP-shaped but not a conforming MCP server and does not promise compatibility with arbitrary MCP clients. (SG6, SOW-REQ-014)
- [ ] Real MCP and TTIC providers present equivalent TakeTurn-level `list_tools`, `call`, `list_resources`, and `read` semantics where capabilities exist. (SG3, SOW-REQ-008)
- [ ] A captured interaction sequence can contain window control, explicit timing, window observation, instrumentation call, and instrumentation read operations without a user-facing DSL. (SG2, SOW-REQ-018)
- [ ] Sequence capture queues operations and final execution performs them locally without incorporating caller-side delays into timing. (SG2, SOW-REQ-020)
- [ ] Mid-sequence failure releases held input, stops later operations by default, and preserves the failing step plus earlier results/artifacts. (SG5, SOW-REQ-022)
- [ ] Persisted sequences serialize and reload with a versioned schema and retain provider/protocol metadata plus instrumentation schema fingerprints. (SG2, SOW-REQ-021)
- [ ] Replay detects changed instrumentation schemas and reports `InstrumentationSchemaDriftError` or equivalent before misleading execution. (SG5, SOW-REQ-024)
- [ ] A selected interaction can be emitted as readable Python/pytest source using normal TakeTurn APIs rather than APIs. (SG4, SOW-REQ-025)
- [ ] Generated pytest creates/attaches a session for the fixture, performs interaction through explicit session IDs, asserts structured results, and detaches TakeTurn cleanly in an environment with no installed. (SG4, SOW-REQ-026)
- [ ] The generated regression test fails after a deliberate fixture regression and retains configured screenshots/results sufficient to diagnose the failure. (SG4, SOW-REQ-026)
- [ ] All documented consumer workflows use the public TakeTurn API without requiring private platform-adapter access. (SG1, SOW-REQ-027)
- [ ] TTIC defaults to loopback/local scope, authenticates instrumented applications with a token or equivalent mechanism, and requires explicit configuration for remote endpoints. (SG5, SOW-REQ-032)
- [ ] Third-party MCP endpoints are not implicitly bound to a target window/process; explicit session binding or configuration is required. (SG5, SOW-REQ-031)
- [ ] All headless unit and integration tests pass with zero failures and no dependency on a live user's desktop or non-loopback network. (SG5, SOW-REQ-030)
- [ ] Package documentation includes working examples for uninstrumented control, real MCP, TTIC, interaction replay, and generated regression tests. (SG6, SOW-REQ-003)
- [ ] A clean wheel/sdist install exposes the documented public API and optional GUI/MCP dependency failures are lazy and actionable. (SG5, SOW-REQ-029)

- [ ] Session create/attach APIs are first-class, active sessions are listable by ID, and closing any TakeTurn session never terminates or restarts the SUT. (SG1, SOW-REQ-033)
- [ ] Executable window, observation, and instrumentation operations accept `before_ms`/`after_ms`; a screenshot invoked with `before_ms=250` demonstrably waits before capture, and negative delays are rejected before side effects. (SG2, SOW-REQ-020)
- [ ] Instrumentation calls block until final response or bounded timeout; TakeTurn does not advertise MCP Tasks support in v1. (SG3, SOW-REQ-017, SOW-REQ-011)
- [ ] Two or more independent sessions can operate concurrently without sharing current-window, token, held-input, artifact, cancellation, or provider state; cancelling/detaching/failing one does not disturb the other. (SG7, SOW-REQ-035)
- [ ] Concurrent physical control directed at the same window serializes by default, while operations against different windows/sessions may proceed concurrently. (SG7, SOW-REQ-036)
- [ ] TTIC uses per-session identity/token binding and rejects an instrumented instance presenting another active session's credentials. (SG5, SOW-REQ-034)
- [ ] TTIC reference fixtures for C#, C++, Python, TypeScript/JavaScript, Java, Go, and Rust all pass the shared discovery/call contract in CI without importing TakeTurn. (SG6, SOW-REQ-039)
- [ ] Documentation provides a recommended baseline instrumentation profile while clearly stating that domain-specific tools/resources are optional and application-defined. (SG6, SOW-REQ-037)
- [ ] Interaction failure artifacts follow the configured Playwright-inspired retention policy and include video when supported or timestamped frame evidence when video is unavailable. (SG5, SOW-REQ-022)
- [ ] Direct3D/native, browser TTIC, real MCP, and multi-session spikes run after the baseline API/window runtime exists and gate later persistence/regression phases. (SG7, SOW-REQ-041)
- [ ] v1 documentation explicitly limits platform support to Windows/Linux and excludes OCR, semantic visual judgment, intent inference, mobile/remote automation, DOM/accessibility intelligence, macOS, historical MCP compatibility, and MCP Tasks. (SG6, SOW-REQ-040)

- [ ] `TakeTurn(storage_root=...)` confines persistent connection definitions, session metadata, internal state, and run packages beneath the configured root. (SG5, SOW-REQ-042)
- [ ] MCP endpoints can be registered/connected programmatically, listed later, reconnected by stable ID/name, and removed without requiring a session to be active. (SG3, SOW-REQ-043)
- [ ] Every runtime window/observe/instrument/interaction/replay call requires an explicit valid `session_id`; there is no implicit global current session. (SG7, SOW-REQ-044)
- [ ] Cancelling a sequence with keys/buttons held releases only that session's owned input, finalizes its run package, closes its TakeTurn-owned tasks/sockets, and leaves another concurrent session unchanged. (SG5, SOW-REQ-046)
- [ ] Cleanup is idempotent: repeated cancellation/close calls do not double-release another session's input, corrupt a run package, or mask the original failure. (SG5, SOW-REQ-046)
- [ ] Every successful and failed recorded run leaves an inspectable run package with manifest, monotonic timeline, concrete operations, observations, instrumentation records, and video or frame evidence when requested/available. (SG5, SOW-REQ-047)
- [ ] Windows and Linux have explicit CI-backed v1 support and unsupported platform/backend functionality reports a typed capability error; macOS is not represented as supported. (SG5, SOW-REQ-048)
- [ ] Persisted interactions record concrete executed operations only and contain no required high-level intent model. (SG2, SOW-REQ-049)
## Design Decisions

### [SOW-ADR-001] TakeTurn is exclusively a test-side external controller

**Status**: Accepted
**Context**: Target applications may be browser, Unreal, Godot, native C++/Rust/C#, Java, or other runtimes that cannot or should not depend on a Python package.
**Decision**: TakeTurn is a standalone Python-side controller. Target applications must never be required to import, link, embed, or vendor TakeTurn. Optional instrumentation is exposed through an external protocol implemented natively by the target application or an existing plugin/server.
**Rationale**: This preserves language/runtime independence and keeps shipped applications free of TakeTurn/Python dependencies. The rejected alternative was an application SDK imported by generated apps; that would immediately exclude or complicate Unreal, Godot, native, and browser targets and would duplicate instrumentation bindings across languages.

### [SOW-ADR-002] Support real MCP and a separate MCP-shaped TTIC provider

**Status**: Accepted
**Context**: Existing applications and plugins may already expose MCP, while instrumented applications need a very small instrumentation endpoint that is easy to implement in any runtime.
**Decision**: Implement real MCP as a genuine TakeTurn client provider and implement TTIC separately as a JSON-RPC 2.0 WebSocket contract that borrows MCP tool/resource shapes but is not MCP. Normalize both behind one instrumentation API.
**Rationale**: Requiring every generated app to be a conforming MCP server adds unnecessary transport, capability, authentication, and versioning burden. A proprietary unrelated RPC would forfeit MCP's familiar discovery/schema model. The two-provider approach obtains interoperability without making simple apps implement the full standard.

### [SOW-ADR-003] Prefer latest-MCP-only compatibility for v1

**Status**: Accepted
**Context**: TakeTurn is new and has no compatibility obligations, while MCP has evolved through multiple transport/session models.
**Decision**: Pin one current MCP revision and official SDK during discovery, preferring MCP 2026-07-28. Support only the instrumentation-relevant subset needed by TakeTurn and do not intentionally implement legacy HTTP+SSE/session-era compatibility unless a required real-world integration proves this decision untenable.
**Rationale**: Backward compatibility would increase code, tests, ambiguous behaviors, and support burden before TakeTurn has users. The rejected alternative was broad negotiation across historical MCP revisions; that optimizes for hypothetical integrations at the expense of simplicity and reliability.

### [SOW-ADR-004] TTIC uses an outbound WebSocket and MCP-aligned JSON-RPC shapes

**Status**: Accepted
**Context**: Browser applications cannot normally host local HTTP servers, while most languages/runtimes can initiate WebSocket connections.
**Decision**: TakeTurn hosts a loopback WebSocket listener and the instrumented application connects outward. TTIC uses JSON-RPC 2.0 request/response envelopes and MCP-aligned `tools/list`, `tools/call`, optional resource operations, JSON Schema `inputSchema`, and structured result concepts.
**Rationale**: Outbound WebSocket works across browsers and native applications and keeps TakeTurn responsible for listener lifecycle. The rejected alternatives were requiring every target to host a server and requiring stdio, both of which fit some applications poorly. Discovery may adjust browser security details without changing this architectural direction.

### [SOW-ADR-005] Interaction sequences are internal typed operations, not a DSL

**Status**: Accepted
**Context**: callers already understand tool schemas and Python, and a new macro language would add authoring, parsing, validation, and training burden.
**Decision**: Record normal TakeTurn/operations into typed internal sequence models; expose start/end/persist/replay concepts through normal APIs/tools. Persist those operations as versioned structured data, but never require users or callers to author the serialization manually.
**Rationale**: This reuses existing tool knowledge and keeps the execution engine inspectable without creating another programming language. The rejected alternative was an AutoIt-like TakeTurn DSL.

### [SOW-ADR-006] Public consumers and generated tests share exactly the same TakeTurn runtime

**Status**: Accepted
**Context**: Live agent testing and committed regression tests must not disagree because they use different automation implementations.
**Decision**: Keep one authoritative TakeTurn runtime behind the public Python API; generated Python/pytest tests use that same API rather than embedding copied platform automation code. Generated tests may use explicit Python operations or persisted replay where appropriate.
**Rationale**: A single implementation minimizes drift and lets a live verified interaction become durable coverage. The rejected alternative was code-generating raw OS automation into each test, which would duplicate platform-specific code and diverge from the runtime used during development.

### [SOW-ADR-007] Use one common before/after timing contract

**Status**: Accepted
**Context**: tool calls need a simple way to express small deterministic delays without creating a macro DSL or leaking caller latency into runtime behavior.
**Decision**: Every executable TakeTurn operation supports optional non-negative `before_ms` and `after_ms` values with zero defaults. The runtime waits `before_ms`, executes/awaits the operation to completion, then waits `after_ms`. Long key/button holds may still use key-down/key-up or explicit duration APIs where semantically appropriate.
**Rationale**: A shared timing shape maps directly onto tool schemas and recorded operations. The rejected alternatives were wall-clock spacing between model calls and a separate wait-heavy textual macro format, both of which are less deterministic or harder to author.

### [SOW-ADR-008] Concurrency and session isolation are core v1 architecture

**Status**: Accepted
**Context**: Expected workflows may control a running game while simultaneously calling Blender, Unreal, Photoshop, or another MCP-enabled tool, and one target/session may fail or detach while the other remains active.
**Decision**: TakeTurn is designed around a central registry of multiple simultaneous sessions from v1. Every runtime operation routes through an explicit `session_id`; session-specific window/provider/input/run/cancellation state is never stored in mutable global singletons. Physical control of the same window serializes by default; independent targets may progress concurrently through an async-capable internal runtime with synchronous convenience wrappers.
**Rationale**: Retrofitting concurrency after globals and one-current-session assumptions are established would require invasive changes. The rejected alternative was sequential-only v1, which conflicts with the anticipated primary workflow.

### [SOW-ADR-009] Failure evidence follows a Playwright-inspired retention model

**Status**: Accepted
**Context**: Black-box interaction regressions are difficult to diagnose from an assertion message alone, especially for games and animated UIs.
**Decision**: TakeTurn records structured traces/results and explicit screenshot checkpoints, supports configurable `off`/`on_failure`/`always` retention for continuous interaction video where a reliable backend exists, and falls back to timestamped frames rather than failing solely because video is unavailable.
**Rationale**: This provides familiar, high-value diagnostics without making media capture a platform blocker. The rejected alternatives were mandatory video on every platform/run and assertion-only failures with no execution evidence.

### [SOW-ADR-010] Explicit session IDs are the routing boundary

**Status**: Accepted
**Context**: tool calls, concurrent application control, persistent run records, and externally attached MCP targets need an unambiguous target identifier that does not depend on Python object identity or implicit global state.
**Decision**: TakeTurn maintains a central session registry and returns stable opaque `session_id` values. Every runtime operation that acts on a target requires an explicit session ID. The registry exposes create/attach, list-active, get, and close/detach operations.
**Rationale**: Explicit IDs map directly to tool-call schemas, logs, persisted runs, and concurrent coordination. The rejected alternative was an `ApplicationSession` object as the primary routing API, which is convenient for hand-written Python but weaker for agent tooling and cross-run diagnostics.

### [SOW-ADR-011] Persistent state is rooted under one configurable directory

**Status**: Accepted
**Context**: TakeTurn needs durable MCP connection definitions, session metadata, protocol/schema records, run packages, screenshots, and recordings without scattering state across directories or platform-specific defaults.
**Decision**: A caller-supplied `storage_root` is the authoritative root for TakeTurn-owned persistent data, including `connections/`, `sessions/`, and `runs/`. MCP connections are registered programmatically and persisted independently of active sessions.
**Rationale**: One root makes cleanup, CI collection, inspection by an caller, and project isolation straightforward. The rejected alternative was subsystem-specific hidden storage locations, which would complicate reproducibility and artifact discovery.

### [SOW-ADR-012] Session cleanup never restarts or terminates the SUT

**Status**: Accepted
**Context**: TakeTurn is an interaction/test controller, not a process supervisor, and valid interaction tests do not need a built-in SUT restart primitive.
**Decision**: v1 exposes no restart/kill testing capability. Closing or cancelling a session releases TakeTurn-owned input, sockets, tasks, recordings, and metadata but does not terminate the controlled application. External fixtures/harnesses remain responsible for SUT process lifecycle when needed.
**Rationale**: Removing process supervision simplifies lifecycle semantics and prevents destructive behavior against already-running Unreal, Photoshop, Blender, or other attached applications.

## Risk Assessment

1. **Platform-specific visual behavior is unreliable — Likelihood: Medium; Impact: High.** Generic automation libraries may not reliably capture or control Windows Direct3D windows, Linux compositor-managed windows, DPI-scaled clients, or focused game input. Mitigation: establish platform baselines in Phase 1, keep Windows/Linux backends behind explicit adapters, and require real GUI/native E2E tests before declaring support.
2. **MCP ecosystem version lag — Likelihood: High; Impact: Medium.** Third-party Unreal/editor plugins may implement older MCP revisions or nonstandard transports even while TakeTurn deliberately supports only the selected latest revision. Mitigation: research at least one representative integration before locking the SDK; document unsupported endpoints clearly; broaden compatibility only for demonstrated high-value integrations rather than speculative backward compatibility.
3. **Browser WebSocket restrictions — Likelihood: Medium; Impact: High.** HTTPS pages, CSP, mixed-content policy, Origin validation, enterprise browser settings, or localhost restrictions may prevent the naive `ws://127.0.0.1` TTIC design. Mitigation: complete the browser spike before freezing TTIC transport details, keep provider abstractions transport-neutral internally, and adopt the simplest secure localhost workaround supported across target browsers if necessary.
4. **Engine threading/state safety — Likelihood: High; Impact: High.** Unreal, Godot, Unity, and native apps may require semantic operations to execute on a main/game thread rather than a WebSocket worker. Mitigation: TTIC documentation must require application-side dispatch into the appropriate thread/event loop, include representative native/engine guidance, and define bounded request timeouts rather than encouraging direct state mutation from networking callbacks.
5. **MCP endpoint and GUI identity mismatch — Likelihood: Medium; Impact: High.** A server may control a different project, process, document, or remote application than the registered target window. Mitigation: treat instrument and window bindings as separate session configuration, record endpoint/server metadata in artifacts, and never infer same-process ownership solely from tool names or localhost location.
6. **Timing nondeterminism in games — Likelihood: Medium; Impact: Medium.** OS scheduling, frame rates, animation timing, and asynchronous app behavior can make fixed waits flaky. Mitigation: support explicit timing but encourage semantic instrumentation/setup when available, allow observations between batches, keep replay evidence, and avoid claiming frame-deterministic behavior unless the application itself provides deterministic stepping.
7. **Regression-test brittleness — Likelihood: Medium; Impact: Medium.** Persisted coordinates or pixel assertions can fail after harmless layout changes. Mitigation: prefer semantic assertions, stable client-relative/grid coordinates, narrow visual assertions, and schema-drift detection. Generated tests should be readable so maintainers can intentionally update them.
8. **Unsafe desktop or instrumentation access — Likelihood: Low to Medium; Impact: High.** GUI automation can interact with unrelated windows, and instrumentation endpoints can expose powerful application operations. Mitigation: registered/owned-window defaults, blocked global controls, loopback-only TTIC defaults, per-session tokens/origin checks, explicit remote opt-in, bounded messages/timeouts, artifact redaction, and clear documentation that callers are responsible for higher-level authorization policy.
9. **Concurrency leaks through hidden global state — Likelihood: Medium; Impact: High.** Platform libraries or adapters may assume one active window/session, causing one session to steal focus, release another session's keys, overwrite artifacts, or disturb the wrong target/session. Mitigation: prohibit mutable global session state, require session-scoped dependencies, add same-window locks, use explicit session IDs, use unique run/session namespaces, and make simultaneous-session E2E a Phase 4 gate.
10. **Video capture destabilizes timing or portability — Likelihood: Medium; Impact: Medium.** High-rate capture/encoding may consume CPU/GPU, alter gameplay timing, or fail on some window backends. Mitigation: make structured trace/screenshots mandatory but video backend-conditional, benchmark capture overhead in the Direct3D spike, support `on_failure` retention and timestamped-frame fallback, and never fail core interaction solely because video is unavailable.
11. **Seven-language TTIC examples drift or become maintenance-heavy — Likelihood: Medium; Impact: Medium.** Toolchain/version differences can turn examples into brittle mini-SDKs. Mitigation: keep fixtures deliberately tiny, use only ordinary WebSocket/JSON facilities, share one language-neutral protocol test vector, avoid publishing language SDKs in v1, and test exactly the minimum connect/auth/list/call/disconnect contract in CI.
12. **Persistent registry secrets leak into artifacts or source control — Likelihood: Medium; Impact: High.** MCP definitions may require credentials while run packages are intended for easy inspection and CI retention. Mitigation: separate connection metadata from secret material, redact tokens/credentials from manifests/logs, document secure credential injection, and test that run-package export never copies secret fields.
13. **Cancellation crosses session boundaries — Likelihood: Low to Medium; Impact: High.** A global key-release or task-cancellation routine could interrupt another active target. Mitigation: track input ownership and async tasks per session, make cleanup idempotent, fault-inject cancellation at every sequence stage, and verify another concurrent session remains unchanged.

## Open Questions & Assumptions

| ID | Question | Status |
|---|---|---|

_No open questions._

## Resumed Run Protocol

This project is a **resumed run (--force)** of a previously interrupted TakeTurn development cycle. The workspace already contains work from a prior run, so this SOW is executed under the following resume rules, which are part of the working agreement for every phase and sprint of this run:

1. **Read current state before acting.** Before any planning or delegation, read `registry://active_context.md` and `registry://progress.md` to understand the current project state and what has already been completed, and read `registry://sprints/` to see which sprints are done and which remain.
2. **Determine the lifecycle position.** Identify the current phase, sprint, and wave from the registry documents and the sprint plan's Parallel Execution Plan, and continue from where the prior run left off.
3. **Do NOT restart from scratch.** Completed phases, sprints, and reviewed work are authoritative; re-planning or re-implementing finished deliverables is out of scope for this run. Only incomplete work (the current sprint's remaining tasks and all later sprints/phases) is executed.
4. **Resume point at intake (2026-09-30).** Phases 1-5 are complete (all sprints reviewed APPROVE). Phase 6 Sprints 1-2 are complete and reviewed APPROVE. Phase 6 Sprint 3 is planned (registry://sprints/phase-6-sprint-3.md, 9 tasks, 3 waves) with Wave 1 pseudocode already authored; development resumes at Phase 6 Sprint 3 Wave 1 (Tasks 1, 2, 3, 7), then proceeds through Waves 2-3, sprint review, and Phases 7-10 per the Implementation Phases section above.

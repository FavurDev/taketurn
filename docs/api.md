# TakeTurn Public API Reference

This document defines the public Python and CLI API surface of TakeTurn 1.0.

## Stability & Compatibility Promise

- **`stable`**: Covered by the TakeTurn 1.0 compatibility promise. Breaking changes require a major version bump.
- **`experimental`**: May change or be removed in minor releases. Currently, the `selkies_wayland` window backend (and its `taketurn doctor --json` entry marked `"experimental": true`) is experimental and outside the 1.0 compatibility promise.
- **Internal modules**: Modules under `taketurn` not listed below (including `taketurn.facades.*`, `taketurn.sequence.*`, `taketurn.instrument.*`, `taketurn.window.*`, and `taketurn.regression.*` internals) are internal implementation details and are not covered by the compatibility promise.
- **Typing**: TakeTurn ships with a `py.typed` marker (PEP 561) and is type-checked with `mypy --strict`.

---

## `taketurn` Top-Level Exports (`taketurn.__all__`)

| Name | Kind | Stability | Summary |
|---|---|---|---|
| `CleanupWarning` | class | stable | Structured warning recorded when a cleanup step encounters an issue. |
| `CloseReport` | class | stable | Summary returned when closing a session, including any cleanup warnings. |
| `ConnectionDefinition` | class | stable | Persistent MCP connection definition record. |
| `ConnectionExistsError` | class | stable | Raised when registering a connection ID that already exists (TT-101). |
| `ConnectionId` | class | stable | Strongly typed identifier for a registered connection. |
| `ConnectionNotFoundError` | class | stable | Raised when looking up an unknown connection ID (TT-100). |
| `ConnectionRegistry` | class | stable | Persistent registry for MCP `ConnectionDefinition` records. |
| `Expectation` | type alias | stable | Union of `StepStatusExpectation`, `StructuredFieldExpectation`, and `ObservationExpectation`. |
| `ExpectationSet` | class | stable | Ordered collection of regression expectations validated against a `RunPackage`. |
| `FactoryTarget` | class | stable | Regression target specification backed by a callable factory. |
| `GenerationResult` | class | stable | Result returned by `generate_regression` containing path, run ID, and source. |
| `InstrumentFacade` | class | stable | Synchronous facade namespace for MCP and TTIC instrumentation providers (`tt.instrument`). |
| `InstrumentTarget` | class | stable | Regression target specification for an instrumentation binding. |
| `ObservationExpectation` | class | stable | Regression expectation asserting observation presence and dimensions. |
| `ObserveFacade` | class | stable | Facade namespace for visual window observation (`tt.observe`). |
| `OperationTiming` | class | stable | Timing configuration applied to session operations. |
| `RegressionFacade` | class | stable | Facade namespace for regression generation, execution, and failure evidence (`tt.regression`). |
| `RegressionGenerator` | class | stable | Validate-before-write deterministic pytest regression module generator. |
| `ReplayComparison` | class | stable | Comparison summary between a recorded run and a replayed run. |
| `ResourceKind` | class | stable | Enumeration of session-owned resource categories tracked for cleanup. |
| `RunPackage` | class | stable | Frozen RunPackage v1 domain model for persisted interaction runs. |
| `RunSummary` | class | stable | Lightweight metadata summary of a persisted run in the catalog. |
| `RunsFacade` | class | stable | Facade namespace for run inspection, replay, and animation export (`tt.runs`). |
| `RuntimeConfig` | class | stable | Programmatic runtime configuration with construction-time storage validation. |
| `SchemaVersionError` | class | stable | Raised when a persisted artifact has an unsupported schema version (TT-073). |
| `SecretToken` | class | stable | Redacting wrapper for sensitive authentication tokens. |
| `SessionAction` | class | stable | Enumeration of session lifecycle actions. |
| `SessionHandle` | class | stable | Handle representing an active TakeTurn session. |
| `SessionId` | class | stable | Strongly typed identifier for a TakeTurn session. |
| `SessionRecord` | class | stable | Persisted metadata record for a session. |
| `SessionStatus` | class | stable | Enumeration of session lifecycle states. |
| `SessionSummary` | class | stable | Lightweight summary of a session. |
| `SessionTarget` | class | stable | Protocol for session execution targets. |
| `SessionsFacade` | class | stable | Facade namespace for session creation, attachment, and lifecycle (`tt.sessions`). |
| `ShutdownReport` | class | stable | Summary returned by `TakeTurn.shutdown()` listing closed sessions and failures. |
| `StepDifference` | class | stable | Single step-level difference reported inside a `ReplayComparison`. |
| `StepStatusExpectation` | class | stable | Regression expectation asserting a step's execution status. |
| `StorageContainmentError` | class | stable | Raised when a storage path escapes the configured storage root (TT-071). |
| `StorageEntryNotFoundError` | class | stable | Raised when a requested storage entry does not exist (TT-072). |
| `StorageManager` | class | stable | Containment-checked JSON storage boundary owning the on-disk layout contract. |
| `StorageRootError` | class | stable | Raised when the storage root cannot be created or validated (TT-070). |
| `StructuredFieldExpectation` | class | stable | Regression expectation asserting a JSON pointer value on an instrument step. |
| `TakeTurn` | class | stable | Primary public facade and composition root for TakeTurn. |
| `TakeTurnError` | class | stable | Base class for all typed TakeTurn exceptions carrying a stable TT error code. |
| `TargetSpec` | type alias | stable | Union of `WindowTarget`, `InstrumentTarget`, and `FactoryTarget`. |
| `TticListenerHandle` | class | stable | Handle for a running TTIC loopback listener. |
| `WindowFacade` | class | stable | Facade namespace for window discovery, focus, and input control (`tt.window`). |
| `WindowTarget` | class | stable | Regression target specification for a window binding. |
| `failure_evidence` | function | stable | Context manager recording sanitized failure evidence on exception. |
| `generate_regression` | function | stable | Generate a deterministic pytest regression test module from a recorded run. |
| `resolve_pointer` | function | stable | Resolve an RFC 6901 JSON pointer against a JSON-compatible value. |
| `run_regression` | function | stable | Execute a generated regression module in-process without pytest. |
| `__version__` | constant | stable | Installed package version string derived from package metadata. |

---

## `taketurn.errors` Exports (`taketurn.errors.__all__`)

All exceptions in `taketurn.errors` subclass `TakeTurnError` and carry a stable `TT-xxx` code and structured `envelope()`.

| Name | Kind | Stability | Summary |
|---|---|---|---|
| `AnimationExportError` | class | stable | Base error for animation export failures (TT-160). |
| `AnimationInputError` | class | stable | Invalid animation export input, layout, or empty frame sequence (TT-162). |
| `AnimationOutputError` | class | stable | Animation encode, atomic write, or output verification failure (TT-164). |
| `AnimationSizeBudgetError` | class | stable | Encoded animation exceeds the preset byte budget after step-down (TT-163). |
| `CapabilityNotAdvertisedError` | class | stable | Target does not advertise the requested instrumentation capability (TT-139). |
| `CapabilityUnavailableError` | class | stable | Requested platform or backend capability is unavailable (TT-090). |
| `ConnectionExistsError` | class | stable | Connection ID already exists in the registry (TT-101). |
| `ConnectionNotFoundError` | class | stable | Connection ID not found in the registry (TT-100). |
| `EndpointPolicyError` | class | stable | Instrumentation endpoint violates loopback/security policy (TT-131). |
| `EvidenceWriteError` | class | stable | Sequence evidence persistence failed (TT-126). |
| `ExpectationStepMissingError` | class | stable | Regression expectation references a missing or incompatible step (TT-152). |
| `InputRejectedError` | class | stable | Window input verb or payload was rejected (TT-013). |
| `InstrumentTimeoutError` | class | stable | Instrumentation operation timed out (TT-137). |
| `InstrumentUnavailableError` | class | stable | Instrumentation provider or optional extra is unavailable (TT-130). |
| `InstrumentationError` | class | stable | Base error for MCP and TTIC instrumentation failures (TT-001). |
| `InstrumentationSchemaDriftError` | class | stable | Pre-flight replay check detected instrumentation schema drift (TT-142). |
| `InvalidOperationError` | class | stable | Sequence operation verb or arguments are invalid (TT-124). |
| `MediaDependencyMissingError` | class | stable | Required optional dependency (`taketurn[media]` Pillow or `ffmpeg`) is missing (TT-161). |
| `NestedCaptureError` | class | stable | Attempted to open a nested interaction capture while one is active (TT-122). |
| `ObservationError` | class | stable | Visual window observation failed (TT-014). |
| `OutputPathRefusedError` | class | stable | Regression output path is invalid or outside allowed boundaries (TT-154). |
| `PayloadTooLargeError` | class | stable | Instrumentation payload exceeded the maximum allowed size (TT-136). |
| `ProtocolVersionUnsupportedError` | class | stable | Peer negotiated an unsupported instrumentation protocol version (TT-132). |
| `ProtocolViolationError` | class | stable | Peer sent a malformed or protocol-violating frame (TT-135). |
| `QueueWaitTimeoutError` | class | stable | Timed out waiting for the per-target FIFO interaction lock (TT-120). |
| `RegressionGenerationError` | class | stable | Base error for regression generation failures (TT-150). |
| `ReplayBindingError` | class | stable | Replay target binding could not be resolved (TT-143). |
| `ReplayError` | class | stable | Base error for sequence replay failures (TT-141). |
| `RunNotEligibleError` | class | stable | Run package is not eligible for regression generation (TT-151). |
| `RunNotFoundError` | class | stable | Requested run ID was not found in the run catalog (TT-145). |
| `RunPackageCorruptError` | class | stable | Persisted run package failed integrity or schema validation (TT-144). |
| `RuntimeConflictError` | class | stable | Conflicting runtime state or lifecycle transition (TT-110). |
| `RuntimeLimitExceededError` | class | stable | Sequence execution exceeded its configured runtime budget (TT-123). |
| `RuntimeShutdownError` | class | stable | Operation attempted after `AsyncRuntime` shutdown (TT-111). |
| `SchemaInvalidError` | class | stable | Instrumentation schema payload failed validation (TT-133). |
| `SchemaVersionError` | class | stable | Unsupported persisted artifact schema version (TT-073). |
| `SecretTokenEmptyError` | class | stable | Empty or whitespace-only secret token supplied (TT-146). |
| `SequenceError` | class | stable | Base error for sequence recording and execution failures (TT-001). |
| `SequenceStepError` | class | stable | Individual sequence step execution failed (TT-125). |
| `SequenceVersionError` | class | stable | Unsupported sequence or run package version during replay (TT-140). |
| `SessionClosedError` | class | stable | Operation attempted on an already closed session (TT-081). |
| `SessionNotFoundError` | class | stable | Session ID not found in the active registry (TT-080). |
| `SessionTargetError` | class | stable | Session target construction or binding failed (TT-082). |
| `StaleFrameRefusalError` | class | stable | Observation refused because the captured frame was stale (TT-127). |
| `StepLimitExceededError` | class | stable | Sequence exceeded the maximum allowed step count (TT-121). |
| `StorageContainmentError` | class | stable | Path escaped the configured storage root (TT-071). |
| `StorageEntryNotFoundError` | class | stable | Requested storage entry was not found (TT-072). |
| `StorageRootError` | class | stable | Storage root is invalid or inaccessible (TT-070). |
| `TakeTurnError` | class | stable | Root exception class for all TakeTurn errors (TT-001). |
| `TargetOperationError` | class | stable | Underlying session target raised an operation error (TT-083). |
| `ToolCallFailedError` | class | stable | Remote instrumentation tool call returned an error (TT-138). |
| `TticAuthRejectedError` | class | stable | TTIC registration handshake rejected authentication token (TT-134). |
| `UnsupportedOperationError` | class | stable | Sequence operation cannot be emitted into a regression module (TT-153). |
| `WindowFocusError` | class | stable | Window could not be focused or brought to the foreground (TT-012). |
| `WindowNotFoundError` | class | stable | Target window could not be found (TT-010). |
| `WindowOwnershipError` | class | stable | Window is not owned by the active session (TT-011). |

---

## `taketurn.media` Exports (`taketurn.media.__all__`)

Importing `taketurn.media` never imports Pillow. Pillow (`taketurn[media]`) and `ffmpeg`/`ffprobe` (system binaries on `PATH`) are loaded lazily when encoding.

| Name | Kind | Stability | Summary |
|---|---|---|---|
| `AnimationExport` | class | stable | Result value describing an encoded animated WebP artifact. |
| `ExportPreset` | class | stable | Named export preset parameters for animated WebP encoding. |
| `FrameRef` | class | stable | Reference to a frame image and timestamp within a run package. |
| `Mp4EncodeParams` | class | stable | Encoding parameters for FFmpeg-backed MP4 export. |
| `Mp4Export` | class | stable | Result value describing an encoded MP4 artifact. |
| `PRESETS` | constant | stable | Mapping of built-in export preset names to `ExportPreset` definitions. |
| `PacingPolicy` | class | stable | Frame pacing and duration schedule policy for animation export. |
| `append_caption_strip` | function | stable | Compose a caption strip below a frame image. |
| `build_captions` | function | stable | Build per-frame caption strings from a label mapping. |
| `compose_side_by_side` | function | stable | Compose left and right frame sequences into a side-by-side layout. |
| `decimate_indices` | function | stable | Deterministically decimate frame indices to fit a target frame cap. |
| `encode_webp` | function | stable | Encode frames to an animated WebP with quality ladder and atomic write. |
| `get_preset` | function | stable | Look up a named `ExportPreset` from `PRESETS`. |
| `load_captions_jsonl` | function | stable | Load frame captions from a `frames.jsonl` file. |
| `select_frames` | function | stable | Select frames from a run package according to a `PacingPolicy`. |
| `step_down_x_preset` | function | stable | Compute the next deterministic step-down `Mp4EncodeParams` for the `x` preset. |
| `validate_layout` | function | stable | Validate a media export layout name. |

---

## Command-Line Interface (`taketurn` / `python -m taketurn`)

| Command | Stability | Summary |
|---|---|---|
| `taketurn --version` | stable | Print `taketurn <version>` from installed package metadata and exit 0. |
| `taketurn doctor --json` | stable | Emit a JSON diagnostic report of host platform, selected backend, and probes. Exits 0 when all critical probes pass, 2 when a critical probe fails. The `selkies_wayland` backend entry is marked `"experimental": true`. |
| `taketurn runs export` | stable | Export a recorded run package to animated WebP or MP4. |

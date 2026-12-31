# TakeTurn Public API Reference

The [`TakeTurn` client](../src/taketurn/__init__.py) exposes a synchronous Python API.
Use a session ID to address a target, an operation ID to find a step and a run ID to load a saved execution.

[Sessions](#sessions-and-cleanup) · [Window input](#window-input-and-capture) · [Sequences](#sequences-and-results) · [MCP and TTIC](#application-tools) · [Replay and export](#saved-runs-and-media) · [Regression](#regression-tests) · [CLI](#command-line-interface) · [Troubleshooting](troubleshooting.md)

## Match a queued operation to its result

This example needs only the base package. The target echoes the key in memory, so no desktop receives input. The temporary directory holds the run until the example exits.

```python
from collections.abc import Mapping
from tempfile import TemporaryDirectory

from taketurn import TakeTurn


class EchoTarget:
    def target_key(self) -> str:
        return "example"

    def required_capabilities(self) -> frozenset[str]:
        return frozenset()

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        return {"op": op, "key": payload["key"]}

    async def release(self) -> None:
        pass


with TemporaryDirectory() as root:
    tt = TakeTurn(storage_root=root)
    try:
        with tt.open(EchoTarget()) as session:
            seq = session.interact()
            queued = seq.window.key("enter")
            result = session.execute(seq.run())

        step = result.result_for(queued.operation_id)
        assert isinstance(step.value, dict)
        print(result.status, step.status, step.value["op"], step.value["key"])
    finally:
        tt.shutdown()
```

Expected output is `completed ok key_press enter`. The first two values describe the sequence and the individual step. The [dispatcher](../src/taketurn/sequence/dispatch.py) translates the builder’s `key` operation to `key_press`, which the target echoes along with `enter`.

## Common calls

The tables show common calls and their return values. Follow the implementation links for optional parameters. Here `tt` is a `TakeTurn` instance and `session_id` identifies a session on that instance.

### Sessions and cleanup

| Call | Return value and lifetime |
|---|---|
| `TakeTurn(storage_root=path)` | A client with a writable storage directory. Reuse the same path to find saved runs in another process. |
| `tt.open(target, timing=None)` | A `SessionHandle`. Use `with` to close it automatically. Access the ID as `session.session_id`. |
| `tt.sessions.create(target)` or `tt.sessions.attach(target)` | A `SessionId`. Close it with `tt.sessions.close(session_id)`. |
| `tt.sessions.list()` | A list of active `SessionSummary` objects. `tt.sessions.get(session_id)` returns a full `SessionRecord`. |
| `tt.sessions.close(session_id)` | A `CloseReport` with `already_closed`, `released` and `warnings`. The application stays open. |
| `tt.shutdown(timeout_s=5.0)` | A `ShutdownReport` with `closed`, `failures`, `timed_out`, `elapsed_ms` and `runtime_stopped`. Call this in `finally` even when a handle closes itself. |

[Session guide](sessions.md) · [Target protocol](../src/taketurn/session_target.py) · [Session implementation](../src/taketurn/facades/sessions_facade.py)

### Window input and capture

| Call | Result |
|---|---|
| `tt.window.find_windows(title_contains=title)` | A list of candidates. Inspect `title`, `process_id` and `handle` before choosing one. |
| `tt.window.attach_window(title_contains=title, process_id=pid)` | A `SessionId` for exactly one matching window. Use `assume_ownership=True` only for a test window you control. |
| `tt.window.launch(argv, accessibility=False)` | Linux: starts a program, waits for its window and attaches a session. Returns a `LaunchedApp`. |
| `tt.window.key(session_id, "enter")` | Sends input immediately and returns a mapping from the target. On Selkies Wayland it has `delivery`, which says who received the input. |
| `tt.observe.capture(session_id, label="start")` | An observation with `observation_id`, `client_bounds`, `dpi_scale` and image data in `image_bytes` or `image_ref`. |

[Window guide](window.md) · [Capture guide](observe.md) · [Window implementation](../src/taketurn/facades/window_facade.py) · [Observation model](../src/taketurn/window/models.py)

### Sequences and results

| Call | Result |
|---|---|
| `tt.interact(session_id, max_steps=256, max_runtime_ms=60000)` | A builder for one interaction. The runtime budget includes waiting for the target lock. |
| `seq.window.key("enter")` or `seq.observe.screenshot(label="after")` | A queue acknowledgement with `operation_id` and one-based `position`. Both operations wait for execution. |
| `seq.run()` | A frozen interaction. Call `seq.discard()` instead to abandon an open builder. |
| `tt.execute(interaction)` | A result with `run_id`, `status`, `steps` and `cleanup_issues`. A step failure raises `SequenceStepError` with a partial `result`. |
| `result.result_for(operation_id)` | A step with zero-based `index`, `status`, `value`, `artifact_ref` and `error_code`. An unknown operation ID raises `KeyError`. |

A run has status `completed` or `failed`. Steps have status `ok`, `failed` or `not_executed`. Check the returned values when the test depends on application behavior.

[Sequence guide](sequence.md) · [Builder](../src/taketurn/sequence/builder.py) · [Result fields](../src/taketurn/sequence/results.py)

### Application tools

| Call | Result |
|---|---|
| `tt.connections.register(definition)` | A persistent `ConnectionId` for an MCP `ConnectionDefinition`. |
| `tt.instrument.attach_mcp(session_id, connection=name)` | A handshake for a registered name or ID. Inspect `provider_kind` and `protocol_version`. |
| `tt.instrument.start_ttic_listener()` | A loopback listener handle. Get the session endpoint with `tt.instrument.ttic_endpoint(session_id)` and stop the listener with `listener.stop()`. |
| `tt.instrument.await_ttic(session_id, timeout_ms=10000)` | A handshake after the application registers. |
| `tt.instrument.list_tools(session_id)` | A tuple of tool descriptors. Use a descriptor's `name` in the next call. |
| `tt.instrument.call(session_id, name, arguments={})` | A tool result with `content`, `structured` and `is_error`. Use `raise_on_error=True` to raise `ToolCallFailedError` on a tool-reported error. |
| `tt.instrument.detach(session_id)` | Closes the session's provider bindings. Returns `None`. |

For a queued `seq.instrument.call(...)`, inspect the executed step's `value`. For example, `resolve_pointer(step.value, "/structured/score")` reads a score exposed by the app.

[Connection walkthrough](instrumentation.md) · [Instrumentation implementation](../src/taketurn/facades/instrument_facade.py) · [Tool result fields](../src/taketurn/instrument/models.py)

### Saved runs and media

| Call | Result |
|---|---|
| `tt.runs.list()` | A tuple of `RunSummary` objects sorted by start time and run ID. |
| `tt.runs.load(run_id)` | A validated `RunPackage` with the recorded `operations`, `steps`, `timeline` and `bindings`. |
| `tt.runs.replay(run_id, session_id=session_id)` | Executes against a live, compatible session. The new run's `source_run_id` identifies the original. |
| `tt.runs.compare(original_id, replay_id)` | A `ReplayComparison` with `equivalent` and `differences`. The second argument can also be the replay result itself. |
| `tt.runs.export_animation(run_id, preset="github")` | An `AnimationExport` with `webp_path`, `poster_path` and `sidecar_path`. |
| `tt.runs.export_mp4(run_id, preset="x")` | An `Mp4Export` with `mp4_path`, `frames`, `fps` and `duration_s`. |

Comparison checks step count and each step’s family, verb, status, value and error code. Each difference includes `index`, `field`, `expected` and `actual`. Compare captured pixels separately. Export requires a saved run with screenshot artifacts.

[Replay guide](runs.md) · [Media guide](media.md) · [Run implementation](../src/taketurn/facades/runs_facade.py) · [Comparison logic](../src/taketurn/sequence/replay.py)

### Regression tests

Use a completed run with at least one step. Expectation step numbers start at **1**, so `StepStatusExpectation(step=1)` checks `result.steps[0]`.

| Call | Result |
|---|---|
| `tt.regression.generate(run, expectations=checks, targets=bindings, output_path=path)` | A `GenerationResult` with `output_path`, `run_id`, `test_name`, `source`, `step_count` and `expectation_count`. |
| `tt.regression.run_regression(generated.output_path)` | A test report with `test_path`, `passed`, `returncode`, `tests_run` and `failures`. The default runner calls each `test_*` function without arguments. Use pytest for tests that require fixtures. |

Pass a run ID or `RunPackage` as `run`, an `ExpectationSet` as `checks` and a tuple of target specifications as `bindings`. With an active session, the separate module function `taketurn.run_regression(module, tt=tt, session_id=session_id)` executes a generated interaction and returns its sequence result.

[Regression guide](regression.md) · [Generator](../src/taketurn/regression/generator.py) · [Test runner](../src/taketurn/facades/regression_facade.py) · [Module functions](../src/taketurn/regression/__init__.py)

## Stability & Compatibility Promise

- **Stable.** Breaking changes to the [covered interfaces](versioning.md) require a major release.
- **Experimental.** The `selkies-wayland` backend appears in `doctor --json` with `"experimental": true` and may change in a minor release.
- **Imports.** Import public names from `taketurn`, `taketurn.errors` and `taketurn.media`. Implementation links in this reference are for reading the source. Internal module paths may change.
- **Typing.** The distribution includes a [`py.typed` marker](../src/taketurn/py.typed).

---

## `taketurn` Top-Level Exports (`taketurn.__all__`)

| Name | Kind | Stability | Summary |
|---|---|---|---|
| `CleanupWarning` | class | stable | Structured warning recorded when a cleanup step encounters an issue. |
| `CloseReport` | class | stable | Summary returned when closing a session, including any cleanup warnings. |
| `ConnectionDefinition` | class | stable | Persistent MCP connection definition record. |
| `ConnectionExistsError` | class | stable | Raised when registering a connection ID that already exists (TT-101). |
| `ConnectionId` | NewType | stable | Strongly typed identifier for a registered connection. |
| `ConnectionNotFoundError` | class | stable | Raised when looking up an unknown connection ID (TT-100). |
| `ConnectionRegistry` | class | stable | Persistent registry for MCP `ConnectionDefinition` records. |
| `Expectation` | type alias | stable | Union of `StepStatusExpectation`, `StructuredFieldExpectation`, and `ObservationExpectation`. |
| `ExpectationSet` | class | stable | Ordered collection of regression expectations validated against a `RunPackage`. |
| `FactoryTarget` | class | stable | Regression target specification backed by a callable factory. |
| `GenerationResult` | class | stable | Result of `tt.regression.generate` or `generate_regression`. Read `output_path` for the generated file. |
| `InstrumentFacade` | class | stable | Synchronous facade namespace for MCP and TTIC instrumentation providers (`tt.instrument`). |
| `InstrumentTarget` | class | stable | Regression target specification for an instrumentation binding. |
| `LaunchedApp` | class | experimental | A session and the program that `tt.window.launch` started for it. `close()` ends both. |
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
| `SessionAction` | class | stable | A target operation with a `verb`, a `payload` mapping and optional `timing`, sent with `session.dispatch(action)`. |
| `SessionHandle` | class | stable | Handle representing an active TakeTurn session. |
| `SessionId` | NewType | stable | Strongly typed identifier for a TakeTurn session. |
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
| `VideoBackend` | class | experimental | Protocol of a video recorder that `TakeTurn(video_backend=...)` takes. |
| `WindowFacade` | class | stable | Facade namespace for window discovery, focus, and input control (`tt.window`). |
| `WindowTarget` | class | stable | Regression target specification for a window binding. |
| `a11y_env` | function | experimental | The settings that make a program offer its accessibility tree. A program reads them only while it starts. |
| `failure_evidence` | function | stable | Context manager recording sanitized failure evidence on exception. |
| `generate_regression` | function | stable | Generate a pytest module from a recorded run. Pass a `storage` manager, a `catalog` or a configured `generator`. |
| `resolve_pointer` | function | stable | Resolve an RFC 6901 JSON pointer against a JSON-compatible value. |
| `run_regression` | function | stable | Execute a module directly. With `session_id`, returns the generated interaction’s result. With no session ID, runs a test function and returns `None`. |
| `__version__` | constant | stable | Installed package version string derived from package metadata. |

---

## `taketurn.errors` Exports (`taketurn.errors.__all__`)

Catch `TakeTurnError` for [typed errors](../src/taketurn/errors.py). Use `exc.code` for branching. `exc.envelope()` returns a mapping with `code`, `message` and an optional `recovery_hint`. See [troubleshooting](troubleshooting.md) for recovery steps.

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
| `InputDeliveryUncertainError` | class | stable | Input was sent, but its arrival at the window is not proven. `status` is `uncertain`, `misdelivered` or `partial` (TT-017). |
| `InputRejectedError` | class | stable | Window input verb or payload was rejected (TT-013). |
| `InstrumentTimeoutError` | class | stable | Instrumentation operation timed out (TT-137). |
| `InstrumentUnavailableError` | class | stable | Instrumentation provider or optional extra is unavailable (TT-130). |
| `InstrumentationError` | class | stable | Base error for MCP and TTIC instrumentation failures (TT-001). |
| `InstrumentationSchemaDriftError` | class | stable | Pre-flight replay check detected instrumentation schema drift (TT-142). |
| `InvalidOperationError` | class | stable | Sequence operation verb or arguments are invalid (TT-124). |
| `MediaDependencyMissingError` | class | stable | A required media dependency such as Pillow or FFmpeg is unavailable (TT-161). |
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
| `SeatBusyError` | class | stable | Another session uses the keyboard and pointer that all windows share. Nothing was sent (TT-018). |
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
| `WindowNotFoundError` | class | stable | The window selector found zero or multiple matches, or a bound window disappeared (TT-010). |
| `WindowOwnershipError` | class | stable | The session has no bound window or the requested handle belongs to another window (TT-011). |

---

## `taketurn.media` Exports (`taketurn.media.__all__`)

Install `taketurn[media]` for Pillow. To encode MP4, put `ffmpeg` with `libx264` on `PATH`. The MP4 integration tests use `ffprobe` to inspect the output. See [media export](media.md) and the [media module](../src/taketurn/media/__init__.py).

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

## Command-Line Interface

Run `taketurn` or use `python -m taketurn` with the same interpreter as your script. The following commands need no run ID.

```sh
python -m taketurn --version
python -m taketurn doctor --json
python -m taketurn runs export --help
```

| Command | Stability | Summary |
|---|---|---|
| `taketurn --version` | stable | Print the installed version and exit with code 0. |
| `taketurn doctor --json` | stable | Report `backend`, `experimental`, `ok`, `capabilities` and `probes`, and on Selkies Wayland the `contract`. Exit code 0 means the critical probes passed. Exit code 2 indicates a failed probe or invalid arguments. |
| `taketurn runs export <run_id> --format webp --preset github` | stable | Write a WebP, poster and JSON sidecar. Pass `--out` to select an output directory. |
| `taketurn runs export <run_id> --format mp4 --preset x` | stable | Write an MP4. Pass `--out` to select a file. |

Replace `<run_id>` with a saved run ID. The CLI looks under `.taketurn` in the working directory unless you set `--storage-root` to the same directory used by the Python client.

[CLI implementation](../src/taketurn/cli.py) · [Backend detection](../src/taketurn/window/detect.py) · [Platform support](platform.md)

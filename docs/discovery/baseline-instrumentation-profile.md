# Baseline Instrumentation Profile — Recommended Guidance for Application Authors

**Status:** RECOMMENDED GUIDANCE — NON-MANDATORY. Instrumentation is optional. Every physical control and observation feature works against a completely uninstrumented application (SOW-REQ-007). An application that exposes none of the concepts below remains fully testable through window control and observation alone.
**Scope:** SOW-REQ-037. Companion contract: `protocol/ttic-v1.md`. Normalized shapes: `InstrumentTool`, `InstrumentCallResult` (`docs/phase-1-architecture.md`).
**Neutrality rule (SOW-REQ-016):** TakeTurn defines no universal game, editor, browser, or application semantics. All domain-specific tool and resource names are optional and application-defined. Every illustrative name in this document is an application-chosen placeholder, not a prescribed name.

## 1. Readiness concept (recommended)

Expose a single bounded readiness query so a test confirms the application is ready to interact before dispatching input. Pattern: one tool (application-chosen placeholder name, e.g. `<app-readiness-query>`) returning `structuredContent` with a boolean ready flag plus a short detail map (e.g. placeholder fields `<ready>`, `<reason>`). Keep the response under 4 KB. Poll it after launch or load with the 5-second synchronous-barrier timeout; treat `ok == false` as transport failure, and a ready flag of false as not-ready-yet, distinct conditions.

## 2. State concept (recommended)

Expose bounded, concise current-state queries rather than object-graph or database dumps. Pattern: one tool per state facet (application-chosen placeholder names, e.g. `<app-state-query>`, `<app-config-read>`), each accepting a narrow selector argument and returning only the requested facet in `structuredContent`. Every response fits inside `max_message_bytes = 1048576`; targets under 64 KB. Never coerce text to JSON. Assert on `structuredContent` fields; use `content_blocks` and `raw` for diagnosis only.

## 3. Reset concept (recommended)

Expose an idempotent restore-to-known-state operation between tests. Pattern: one tool (application-chosen placeholder name, e.g. `<app-reset-to-known>`) accepting a named snapshot or seed identifier (application-defined string) and returning a small confirmation record in `structuredContent` (e.g. placeholder fields `<restored>`, `<snapshot-id>`). Reset is synchronous and bounded by the call timeout; on timeout the caller treats state as unknown and re-queries readiness. Reset never restarts the application process.

## 4. Setup concept (recommended)

Expose deterministic test-environment preparation as application-defined tools. Pattern: setup tools (application-chosen placeholder names, e.g. `<app-setup-scenario>`, `<app-seed-fixture>`) that place the application into a scripted starting condition (level, document, scene, dataset — all application-defined) from explicit arguments only, with no hidden ambient state. Each setup call is recorded with its arguments, timing, and schema fingerprint, so replay reproduces the same setup before physical input.

## 5. Deterministic-test concept (recommended)

Combine the four concepts for repeatable assertions without TakeTurn assigning semantics: seed every randomized source through setup arguments; gate input on the readiness flag; assert on bounded `structuredContent` rather than pixels; reset between cases. Instrumentation calls are synchronous barriers — request, response-or-timeout, then continuation — so ordering is deterministic. Schema drift (stored fingerprint mismatch) warns or fails before execution per policy; it never silently reinterprets a changed definition.

## Non-mandatory statement

This profile is guidance. No tool name, resource URI, schema field, or behavior in sections 1–5 is required. Applications choose whether to instrument at all, which concepts to expose, and every concrete name. TakeTurn transports and normalizes whatever the application defines over TTIC `tools/list` / `tools/call` (optionally `resources/list` / `resources/read`) and never infers safety or meaning from naming.

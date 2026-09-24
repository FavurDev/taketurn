# TakeTurn Instrumentation (MCP + TTIC)

## 1. Overview

TakeTurn instruments a session through the `client.instrument` facade, which
bridges synchronously onto `InstrumentService`. Two provider kinds are
supported: MCP (Model Context Protocol, over the pinned `mcp` SDK) and TTIC
(TakeTurn Instrumentation Contract v1, over a loopback websockets listener).

TTIC is MCP-shaped for TakeTurn interoperability. It is not a conforming MCP server and promises no generic MCP-client interoperability.

TTIC reuses MCP method names and result shapes (`tools/*`, `resources/*`) so
both providers normalize into the same frozen models, but the wire protocol is
defined by `protocol/ttic-v1.md` (authoritative) and summarized in
`docs/ttic-v1-contract.md`. Unknown fields are preserved for
forward compatibility.

## 2. InstrumentFacade API reference

All methods live on `taketurn.InstrumentFacade` (`src/taketurn/__init__.py`)
and block on the facade-owned `AsyncRuntime`:

- `attach_mcp(session_id, endpoint=None, provider=None, timeout_ms=5000)` —
  attach an MCP provider. The endpoint-only path is refused (TT-132); callers
  pass an explicit provider such as
  `McpProvider(endpoint=StdioEndpoint(command=(...)))`.
- `list_tools(session_id, instrument=None, timeout_ms=5000)` — normalized
  `tuple[ToolDescriptor, ...]` under the per-binding FIFO lock.
- `call(session_id, name, arguments=None, instrument=None, timeout_ms=5000,
  timing=None, raise_on_error=True)` — normalized `ToolResult`.
- `list_resources(session_id, instrument=None, timeout_ms=5000)` — normalized
  `tuple[ResourceDescriptor, ...]`.
- `read(session_id, uri, instrument=None, timeout_ms=5000)` — normalized
  `ResourceContent`.
- `detach(session_id, instrument=None)` — idempotent; detaching an unknown
  session returns `None` instead of raising.
- `ttic_endpoint(session_id)` — issue a `TticEndpointInfo` (url + bearer
  token) for a session validated against the facade-owned `SessionRegistry`.
- `await_ttic(session_id, timeout_ms=5000)` — block until the fixture client
  registers, then bind a `TticProvider`; raises TT-137 (InstrumentTimeoutError) on timeout.

Sessions must belong to the facade-owned registry (`client._sessions`); the
service validates every call and raises `SessionNotFoundError` for foreign
sessions.

## 3. Normalized models

Frozen dataclasses in `src/taketurn/instrument/models.py` (schema_version 1,
hand-written `to_dict`/`from_dict`):

- `ToolDescriptor(name, input_schema, fingerprint, description=None)` —
  fingerprint from `taketurn.instrument.fingerprints.fingerprint` (ADR-507).
- `ToolResult(content, structured_content=None, is_error=False)` — `content`
  is a tuple of `ContentBlock(type="text", text=...)`; v1 normalizes text
  only. `structured_content` carries optional structured payloads (e.g. TTIC
  `add` returns `{"sum": 42}`).
- `ContentBlock(type="text", text=...)`.
- `ResourceDescriptor(uri, name=None, mime_type=None)`.
- `ResourceContent(uri, text, mime_type=None)`.
- `ProviderHandshake(provider_kind, protocol_version)` — e.g.
  `("mcp", "2026-07-28")` or `("ttic", "ttic/1")`.
- Endpoints: `StdioEndpoint(command=(...))` for subprocess fixtures,
  `HttpEndpoint(url=...)` for loopback HTTP, plus `McpEndpoint` parsing from
  `ConnectionDefinition`.

## 4. MCP provider

- Revision `2026-07-28`; SDK pin `mcp==2.2.0` (sole importer:
  `src/taketurn/instrument/providers/mcp.py`, ADR-013/ADR-502).
- Loopback-only policy (TT-131): non-loopback hosts are refused; stdio child
  processes are reaped on close with terminate/wait/kill.
- Capability refusal (TT-139): unadvertised tools/resources are refused
  pre-send without touching the wire.
- Post-connect stateless revision assertion: capped/older revisions raise
  TT-132 and leave no binding.
- Loopback fixture: `python probes/mcp/fixture_server.py --revision
  2026-07-28 --transport stdio` exposes `echo_tool` (arg `message`) and
  `fixture://info`. See `examples/workflow_2_mcp.py`.

## 5. TTIC lifecycle

1. `TticListener(service, host="127.0.0.1", port=0)` starts on the facade
   runtime loop and self-registers as `service._ttic_listener`.
2. `ttic_endpoint(session_id)` returns `TticEndpointInfo` with `.url`
   (`ws://host:port/ttic/v1`) and `.reveal_token()` (masked in `repr`).
3. The fixture (`python fixtures/ttic/python/app.py`) dials with env vars
   `TAKETURN_TTIC_URL`, `TAKETURN_TTIC_SESSION`, `TAKETURN_TTIC_TOKEN` and
   sends `taketurn/register` with `protocolVersion: 1`.
4. Register/version negotiation: version 1 accepted; anything else is refused;
   bad tokens are rejected (TT-134); the token is never printed.
5. `await_ttic(session_id, timeout_ms=...)` resolves the pending future and
   binds a `TticProvider` serving `echo` (arg `text`, text-only result) and
   `add` (args `a`, `b` → structured `{"sum": a+b}`).
6. `structuredContent` is optional per ADR-506; text content is always present.
7. Teardown: `detach`, stop the listener, close the session,
   `client.shutdown()` — all bounded. See `examples/workflow_3_ttic.py`.

## 6. Errors (TT-130..TT-139) and fixture matrix

| Code | Error | When |
|------|-------|------|
| TT-130 | `InstrumentUnavailableError` | no binding or endpoint unreachable; missing `websockets` extra names `pip install taketurn[ttic]` |
| TT-131 | `EndpointPolicyError` | non-loopback endpoint host |
| TT-132 | `ProtocolVersionUnsupportedError` | default path, endpoint-without-provider, capped/old revision |
| TT-133 | `SchemaInvalidError` | fingerprint/schema validation failure |
| TT-134 | `TticAuthRejectedError` | bad TTIC token / session conflict |
| TT-135 | `ProtocolViolationError` | malformed TTIC frame / oversized message |
| TT-136 | `PayloadTooLargeError` | payload exceeds the byte size threshold |
| TT-137 | `InstrumentTimeoutError` | `await_ttic` registration timeout; transport failure, fixture unreachable |
| TT-138 | `ToolCallFailedError` | tool raised / returned `isError` |
| TT-139 | `CapabilityNotAdvertisedError` | unadvertised tool/resource refused pre-send |

Seven-language fixture matrix (`fixtures/ttic/`, contract suites in
`tests/contract/`): python, typescript, go, rust, java, csharp, cpp — each
driven against `TticListener` asserting identical descriptors, fingerprints,
echo results, and resource reads (provider equivalence).

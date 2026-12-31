# TTIC v1 — TakeTurn Instrumentation Contract v1

## 1. Non-Conformance Statement & Architectural Role

TTIC is MCP-shaped for TakeTurn interoperability, but is NOT a conforming MCP server.
TTIC method names and result shapes are aligned with the Model Context Protocol
(tools/list, tools/call, resources/list, resources/read) so TakeTurn can normalize
them into its InstrumentProvider interface without translation friction. TTIC claims
no arbitrary MCP-client interoperability: a generic MCP client must not expect to
connect to a TTIC endpoint, and a TTIC application must not expect to interoperate
with an arbitrary MCP server. Tool and resource names are application-defined;
TakeTurn assigns no universal semantics.

## 2. Transport & Lifecycle — PROVISIONAL

> **PROVISIONAL:** This transport section is provisional. No browser
> integration commitment is made here.

TakeTurn hosts a loopback WebSocket listener on 127.0.0.1 (and ::1) on a random
free port. The instrumented application connects outward to that endpoint
(application-to-TakeTurn direction). Lifecycle: connect, register
(taketurn/register), exchange (tools/resources calls), disconnect, reconnect.
JSON-RPC 2.0 text frames. Token required before capability access; loopback binding is enforced by default (the listener does not perform HTTP Origin header validation).

## 3. Registration Handshake — taketurn/register

Request (JSON-RPC 2.0):

```json
{"jsonrpc": "2.0", "id": 1, "method": "taketurn/register", "params": {"protocolVersion": 1, "token": "SECRET", "sessionId": "sess-123", "application": {"name": "demo-app", "version": "1.0.0", "language": "python"}}}
```

- First-frame enforcement: the first frame sent after connecting MUST be a
  JSON-RPC 2.0 `taketurn/register` request within `register_timeout_ms`
  (default 5000 ms). Any non-register frame, malformed JSON, missing `params`
  object, or missing `sessionId`/`token` receives JSON-RPC error `-32600` and
  closes the WebSocket with close code `1002`.
- protocolVersion (integer, value 1, or list of integers containing 1): TTIC
  major version. The loopback listener accepts either `1` or a list of integers
  containing `1`; unsupported versions receive JSON-RPC error `-32600` naming
  supported version `1` and close the WebSocket with close code `1002`.
- token (string): per-session credential minted by TakeTurn. Verified in
  constant time against the active `SessionRegistry` session secret (or the
  service-issued `ttic_endpoint` token); unknown sessions and mismatches fail
  closed with JSON-RPC error `-32000` and WebSocket close code `1008`.
- sessionId (string): session identity the connection binds to.
- application (descriptor object): optional in the listener; when validated by
  `TticHandshake`, defaults to `{"name": "unnamed", "version": "0.0.0"}` and
  retains only `name` and `version`.

Success response — result with status "registered", protocolVersion, server capabilities:

```json
{"jsonrpc": "2.0", "id": 1, "result": {"status": "registered", "protocolVersion": 1, "capabilities": {"tools": true, "resources": true}}}
```

Failure response — JSON-RPC error envelope, code -32000 (registration/auth failure,
WebSocket close code 1008) or -32600 (invalid request/params/version, WebSocket
close code 1002):

```json
{"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": "registration rejected: invalid token", "data": {"reason": "invalid token"}}}
```

## 4. Tool Operations — tools/list and tools/call

tools/list request:

```json
{"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
```

tools/list response — list of tools with name, description, JSON Schema inputSchema:

```json
{"jsonrpc": "2.0", "id": 2, "result": {"tools": [{"name": "get_state", "description": "Return test state", "inputSchema": {"type": "object", "properties": {}}}]}}}
```

tools/call request — takes name and arguments:

```json
{"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_state", "arguments": {}}}
```

tools/call response — returns content (required, minimum 1 entry) and structuredContent (optional):

```json
{"jsonrpc": "2.0", "id": 3, "result": {"content": [{"type": "text", "text": "ok"}], "structuredContent": {"state": "ready"}, "isError": false}}
```

ADR-506 structuredContent ruling: structuredContent is OPTIONAL; content is REQUIRED with a minimum of 1 entry. A text-only tools/call result without structuredContent is conformant. When structuredContent is present it carries machine-readable payload alongside content.

## 5. Resource Operations — resources/list and resources/read (optional)

A game may offer `taketurn-host` a [package](game-package.md) as two of these. A read answers
`result.contents`, a list with one entry, and the library takes the `text` of the first.

resources/list request:

```json
{"jsonrpc": "2.0", "id": 4, "method": "resources/list", "params": {}}
```

resources/list response:

```json
{"jsonrpc": "2.0", "id": 4, "result": {"resources": [{"uri": "app://config", "name": "config", "description": "App config", "mimeType": "application/json"}]}}
```

resources/read request:

```json
{"jsonrpc": "2.0", "id": 5, "method": "resources/read", "params": {"uri": "app://config"}}
```

resources/read response:

```json
{"jsonrpc": "2.0", "id": 5, "result": {"content": [{"type": "text", "text": "{}"}], "structuredContent": {}}}
```

## 6. Error-Shape Specification (Closing ADR-007)

Decision: TTIC adopts a hybrid error model. Standard JSON-RPC 2.0 error envelopes
`{"jsonrpc":"2.0","id":...,"error":{"code":...,"message":...,"data":...}}` are
strictly reserved for protocol, framing, transport, registration, and parse
failures. Application-level tool execution failures are returned inside successful
JSON-RPC result envelopes using MCP-aligned result shapes
`{"jsonrpc":"2.0","id":...,"result":{"isError":true,"content":[...],"structuredContent":{...}}}`.

Rationale: this cleanly separates protocol/network failures from domain execution
outcomes, aligns 1:1 with Model Context Protocol tools/call response semantics,
and allows InstrumentManager to normalize results across MCP and TTIC without
translation friction.

Code table:

| Code | Meaning |
|---|---|
| -32700 | parse error |
| -32600 | invalid request |
| -32601 | method not found |
| -32000 | registration/auth failure |
| -32002 | oversized message |

Application tool failure example with isError:true:

```json
{"jsonrpc": "2.0", "id": 3, "result": {"isError": true, "content": [{"type": "text", "text": "tool failed"}], "structuredContent": {"reason": "bad state"}}}
```

## 7. Version Negotiation & Rejection Rules

Version identifier: ttic/1.0. Wire field: protocolVersion integer with value 1. Supported versions: [1].

TTIC v1 uses major-version matching. The client sends `protocolVersion` as an
integer (`1`) or a list of integers containing `1` (e.g., `[1]`); the listener
accepts major version `1`. An unsupported major version yields an actionable
rejection naming the supported version (`data.supported` is `[1]` in the
listener and `1` in `TticHandshake`) and closes the WebSocket with close code
`1002`. Unsupported major version response: JSON-RPC error noting supported
version 1 (supports version 1):

```json
{"jsonrpc": "2.0", "id": 1, "error": {"code": -32600, "message": "Unsupported protocol version", "data": {"supported": [1]}}}
```

## 8. Protocol Bounds & Concurrency Policy

- max_message_bytes = 1048576 (1 MiB). Messages larger are rejected.
- call timeout: 5 seconds default (5s call timeout); every call is time-bounded. Timeout scope (ADR-509): response wait only — the 5000 ms budget covers waiting for the peer response and excludes queue and transmit time.
- synchronous request/response semantics: each request carries id (string, integer, or null for errors) and the peer returns exactly one correlated response; no notifications are used.
- connection timeout: 10 seconds (10s connection timeout) waiting for the
  outbound application connection.
- connection limit: max 4 connections per listener (connection limit 4).
- Reconnect policy: a reconnect presenting a valid `sessionId` and matching
  `token` is accepted by the listener and replaces the active connection via
  the registration callback; unknown sessions or mismatched tokens are rejected
  with JSON-RPC error `-32000` and WebSocket close code `1008` (the listener
  does not enforce a `-32001` session-conflict error).

## 9. Extensibility & Unknown-Field Preservation

Forward-compatibility rule: parsers must preserve unrecognized JSON fields.
Unknown fields are retained verbatim in normalized models (extra preservation)
so minor revisions do not require parser churn. Validators must not reject
messages solely for carrying unknown fields.

## 10. Failure-Mode Response Table

| # | Failure mode | Specified response |
|---|---|---|
| 1 | invalid token | JSON-RPC error -32000 Authentication rejected; no capability access; response sent and WebSocket closed with code 1008 |
| 2 | unknown or inactive session identity | JSON-RPC error -32000 Authentication rejected; response sent and WebSocket closed with code 1008 (listener does not emit -32001) |
| 3 | HTTP Origin header | Not enforced by TticListener; loopback host binding is enforced by default instead of Origin header validation |
| 4 | unsupported major version | JSON-RPC error -32600 Unsupported protocol version with `data.supported: [1]`; response sent and WebSocket closed with code 1002 |
| 5 | oversized message | JSON-RPC error -32002 oversized message exceeding 1048576 bytes; response sent without buffering unbounded data |
| 6 | malformed JSON | JSON-RPC error -32600 Invalid Request: first frame must be taketurn/register (with null id); response sent and WebSocket closed with code 1002 |
| 7 | unknown request ID | JSON-RPC error -32600 unknown request ID; affected call fails only; response sent |
| 8 | duplicate response | JSON-RPC error -32600 duplicate response; first request unaffected; response sent |

## 11. Worked Examples

### 11.1 Registration Handshake Examples

Register request:

```json
{"jsonrpc": "2.0", "id": 1, "method": "taketurn/register", "params": {"protocolVersion": 1, "token": "ttic-test-token-12345", "sessionId": "sess-001", "application": {"name": "test-engine", "version": "1.0.0", "language": "python"}}}
```

Register success response:

```json
{"jsonrpc": "2.0", "id": 1, "result": {"status": "registered", "protocolVersion": 1, "capabilities": {"tools": true, "resources": true}}}
```

Register failure response:

```json
{"jsonrpc": "2.0", "id": 1, "error": {"code": -32000, "message": "registration rejected: invalid token", "data": {"reason": "token_mismatch"}}}
```

### 11.2 Tool Operations Examples

tools/list request:

```json
{"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
```

tools/list response:

```json
{"jsonrpc": "2.0", "id": 2, "result": {"tools": [{"name": "query_state", "description": "Query runtime state", "inputSchema": {"type": "object", "properties": {"key": {"type": "string"}}}}, {"name": "reset_scene", "description": "Reset scene", "inputSchema": {"type": "object"}}]}}
```

tools/call request:

```json
{"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "query_state", "arguments": {"key": "player_pos"}}}
```

tools/call success response with structuredContent:

```json
{"jsonrpc": "2.0", "id": 3, "result": {"content": [{"type": "text", "text": "query success"}], "structuredContent": {"player_pos": [100.0, 200.0, 0.0]}, "isError": false}}
```

Application tool failure with isError true:

```json
{"jsonrpc": "2.0", "id": 4, "result": {"content": [{"type": "text", "text": "target entity not found"}], "structuredContent": {"error_code": "ENTITY_NOT_FOUND"}, "isError": true}}
```

### 11.3 Resource Operations Examples

resources/list request:

```json
{"jsonrpc": "2.0", "id": 5, "method": "resources/list", "params": {}}
```

resources/list response:

```json
{"jsonrpc": "2.0", "id": 5, "result": {"resources": [{"uri": "app://state/config", "name": "game_config", "description": "Active configuration", "mimeType": "application/json"}]}}
```

resources/read request:

```json
{"jsonrpc": "2.0", "id": 6, "method": "resources/read", "params": {"uri": "app://state/config"}}
```

resources/read response:

```json
{"jsonrpc": "2.0", "id": 6, "result": {"content": [{"type": "text", "text": "{\"difficulty\": \"hard\"}"}], "structuredContent": {"difficulty": "hard"}}}
```

### 11.4 Version Rejection Example

Unsupported major version rejection naming supported version 1:

```json
{"jsonrpc": "2.0", "id": 1, "error": {"code": -32600, "message": "Unsupported protocol version", "data": {"supported": [1]}}}
```

### 11.5 Error Envelope Examples by Failure Code

Parse error (-32700):

```json
{"jsonrpc": "2.0", "id": null, "error": {"code": -32700, "message": "Parse error", "data": {"details": "unexpected token"}}}
```

Invalid request (-32600):

```json
{"jsonrpc": "2.0", "id": null, "error": {"code": -32600, "message": "Invalid Request", "data": {"details": "missing jsonrpc version"}}}
```

Method not found (-32601):

```json
{"jsonrpc": "2.0", "id": 10, "error": {"code": -32601, "message": "Method not found", "data": {"method": "unknown/operation"}}}
```

Registration/auth failure (-32000):

```json
{"jsonrpc": "2.0", "id": 11, "error": {"code": -32000, "message": "Registration rejected: token invalid", "data": {"token": "provided_invalid"}}}
```

Oversized message (-32002):

```json
{"jsonrpc": "2.0", "id": null, "error": {"code": -32002, "message": "Oversized message: payload exceeds 1048576 bytes", "data": {"max_bytes": 1048576}}}
```
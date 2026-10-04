# TakeTurn Instrumentation (MCP + TTIC)

A consumer walkthrough: attach tools and resources to a session, call them,
read them, and detach — all through the public `client.instrument` facade.

## 1. Attach an MCP provider

Register a connection once, then attach it to a session by name:

```python
from collections.abc import Mapping

from taketurn import TakeTurn


class DocTarget:
    """Minimal in-snippet SessionTarget double."""

    def target_key(self) -> str:
        return "doc_target"

    def required_capabilities(self) -> frozenset[str]:
        return frozenset()

    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        return {"status": "ok", "op": op}

    async def release(self) -> None:
        return None


target = DocTarget()
tt = TakeTurn(storage_root="./storage")
try:
    session_id = tt.sessions.create(target)
    tt.instrument.attach_mcp(session_id, connection="my_stdio_server")
    tools = tt.instrument.list_tools(session_id)
    print([tool.name for tool in tools])
finally:
    tt.shutdown()
```

`attach_mcp` accepts an endpoint, a provider instance, or a registered
`connection` name. It returns the negotiated provider handshake.

## 2. Call tools and read resources

```python
result = tt.instrument.call(session_id, "echo_tool", arguments={"message": "hello"})
print(result.content[0].text)

resources = tt.instrument.list_resources(session_id)
content = tt.instrument.read(session_id, resources[0].uri)
print(content.text)
```

Tool calls return a normalized `ToolResult`; pass `raise_on_error=True` to
raise `ToolCallFailedError` when the tool reports an error. Detaching is
idempotent:

```python
tt.instrument.detach(session_id)
```

## 3. TTIC loopback lifecycle

TTIC (TakeTurn Instrumentation Contract) is a lightweight JSON-RPC 2.0
WebSocket protocol for test targets. The typical loopback flow:

1. Start the loopback listener from `client.instrument`.
2. Issue a per-session endpoint with `ttic_endpoint(session_id)` — it
   returns connection info with a `url` and a bearer token.
3. Launch the target app pointed at that URL; the app registers itself.
4. Block until registration completes with `await_ttic(session_id,
   timeout_ms=...)`, which binds the provider and returns the handshake.
5. Call tools and read resources exactly as with MCP.
6. Tear down: `detach` the session, stop the listener, close the session,
   then `tt.shutdown()`.

```python
listener = tt.instrument.start_ttic_listener(host="127.0.0.1", port=0)
print(listener.port)
print(listener.url)
try:
    endpoint = tt.instrument.ttic_endpoint(session_id)
    print(endpoint.url)
    handshake = tt.instrument.await_ttic(session_id, timeout_ms=10000)
    print(handshake.provider_kind)
    tt.instrument.detach(session_id)
finally:
    listener.stop()
    tt.shutdown()
```

The endpoint token is masked in `repr`; reveal it only when configuring the
target. Registration timeouts raise `InstrumentTimeoutError`.

## 4. Errors

Instrumentation failures use the `TT-130..TT-139` code band on the shared
`TakeTurnError` envelope (`error.code`, `error.envelope()`):

| Code | Error | When |
|------|-------|------|
| TT-130 | `InstrumentUnavailableError` | no binding, unreachable endpoint, or missing optional `ttic` extra (`pip install taketurn[ttic]`) |
| TT-131 | `EndpointPolicyError` | non-loopback endpoint host |
| TT-132 | `ProtocolVersionUnsupportedError` | unsupported protocol revision |
| TT-133 | `SchemaInvalidError` | fingerprint/schema validation failure |
| TT-134 | `TticAuthRejectedError` | bad TTIC token or session conflict |
| TT-135 | `ProtocolViolationError` | malformed TTIC frame or oversized message |
| TT-136 | `PayloadTooLargeError` | payload exceeds the byte size threshold |
| TT-137 | `InstrumentTimeoutError` | `await_ttic` registration timeout |
| TT-138 | `ToolCallFailedError` | tool raised or returned an error result |
| TT-139 | `CapabilityNotAdvertisedError` | unadvertised tool/resource refused pre-send |

See `examples/workflow_2_mcp.py` and `examples/workflow_3_ttic.py` for
complete runnable flows.

# Instrumentation (`tt.instrument`)

Call a tool or read a resource that your app exposes. An MCP server can
run as a subprocess or serve a Streamable HTTP endpoint. With TTIC, the
app connects to TakeTurn's WebSocket listener. Both use the same
[Python API](../src/taketurn/facades/instrument_facade.py) after attachment.

## Call an MCP tool

This example registers a command as `demo`, starts a local Model Context
Protocol (MCP) server and checks that it returns `Echo: hi`. It
uses temporary storage and needs no display, network service or existing app.

Use Python 3.13+ and install the [MCP extra](../README.md#installation).
From a TakeTurn checkout, run `python -m pip install ".[mcp]"`. After
publication, use `python -m pip install "taketurn[mcp]"`.

```python
import shlex
import sys
from datetime import UTC, datetime
from tempfile import TemporaryDirectory

from taketurn import ConnectionDefinition, ConnectionId, TakeTurn


class DocTarget:
    def target_key(self):
        return "demo"

    def required_capabilities(self):
        return frozenset()

    async def execute(self, op, payload):
        return {}

    async def release(self):
        pass


server = """
from mcp.server import MCPServer

app = MCPServer("demo")

@app.tool()
def echo(message: str) -> str:
    return f"Echo: {message}"

app.run(transport="stdio")
"""

with TemporaryDirectory() as root:
    tt = TakeTurn(storage_root=root)
    try:
        connection = ConnectionDefinition(
            connection_id=ConnectionId("con_docs_001"),
            name="demo",
            provider_kind="mcp",
            transport="stdio",
            endpoint=shlex.join([sys.executable, "-c", server]),
            created_at=datetime.now(UTC),
        )
        tt.connections.register(connection)
        with tt.open(DocTarget()) as session:
            sid = session.session_id
            tt.instrument.attach_mcp(sid, connection="demo", timeout_ms=10000)
            try:
                reply = tt.instrument.call(
                    sid, "echo", {"message": "hi"}, raise_on_error=True
                )
                assert reply.content[0].text == "Echo: hi"
                print(reply.content[0].text)
            finally:
                tt.instrument.detach(sid)
    finally:
        tt.shutdown()
```

Expected output

```text
Echo: hi
```

The [session target](../src/taketurn/session_target.py) is idle here.
The server subprocess handles the tool call over standard input and output.
`attach_mcp` looks up the registered connection by ID or name. If it raises
`TT-100`, check that you registered the same name in the current storage root.

## What to call next

Use these methods while the session is open and the provider is attached.

| Task | Call | Result |
|---|---|---|
| Discover tools | `tt.instrument.list_tools(sid)` | Tool descriptions and input schemas |
| Invoke a tool | `tt.instrument.call(sid, name, arguments)` | A `ToolResult` with `content`, optional `structured` data and an `is_error` flag |
| Discover resources | `tt.instrument.list_resources(sid)` | Resource names and URIs |
| Read a resource | `tt.instrument.read(sid, uri)` | A `ResourceContent` with `text` |
| Release the provider | `tt.instrument.detach(sid)` | Closes the binding and leaves the session open |

For a recorded run, queue a tool call with `seq.instrument.call(...)` in
a [sequence](sequence.md). The [2048 example](../README.md#what-is-taketurn)
checks a field from the recorded result.

For TTIC, install the TTIC extra (`pip install taketurn[ttic]` after
publication). See the [MCP and TTIC walkthrough](instrumentation.md) for
a local app, a resource read and [error recovery](instrumentation.md#errors).

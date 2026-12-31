# TakeTurn Instrumentation (MCP + TTIC)

Use a running app's tools and resources to check its internal state.
This walkthrough asks two local providers to add 20 and 22. Both return 42.
The MCP tool here returns text. The TTIC fixture supplies a structured value.

| Provider | Who connects? | Try it |
|---|---|---|
| Model Context Protocol (MCP) | TakeTurn starts a stdio server or connects to a Streamable HTTP server. | [Register a local command](#mcp-over-stdio) |
| TakeTurn Instrumentation Contract (TTIC v1) | The app connects to TakeTurn over a loopback WebSocket. | [Launch the Python fixture](#ttic-over-websocket) |

The two examples run independently with Python 3.13+ and temporary storage.
Neither requires a desktop. See the [short API guide](instrument.md) for a
single tool call.

## MCP over stdio

Install the MCP extra with `python -m pip install ".[mcp]"` from a TakeTurn
checkout or `python -m pip install "taketurn[mcp]"` from PyPI.

This example defines a local MCP server inside the script. It registers
the launch command, attaches by name, discovers the tool and resource,
reads the server status and checks the result of `add`.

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
def add(a: int, b: int) -> str:
    return str(a + b)

@app.resource("demo://status")
def status() -> str:
    return "ready"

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
                print([tool.name for tool in tt.instrument.list_tools(sid)])
                print([item.uri for item in tt.instrument.list_resources(sid)])
                status = tt.instrument.read(sid, "demo://status")
                print(status.text)
                reply = tt.instrument.call(
                    sid, "add", {"a": 20, "b": 22}, raise_on_error=True
                )
                assert reply.content[0].text == "42"
                print(reply.content[0].text)
            finally:
                tt.instrument.detach(sid)
    finally:
        tt.shutdown()
```

Expected output

```text
['add']
['demo://status']
ready
42
```

### Use your own server

- Replace `[sys.executable, "-c", server]` with the command and arguments
  for your trusted server. For a Python script, use the active interpreter
  and the script's absolute path. The [connection converter](../src/taketurn/instrument/models.py)
  uses `shlex.split`, so `shlex.join` preserves arguments containing spaces.
- For an existing Streamable HTTP server, use `transport="streamable_http"`
  and set `endpoint` to its MCP URL. Start with a loopback address.
- [Register the definition](../src/taketurn/connections.py) once per storage root. `attach_mcp` resolves
  `connection` by ID first, then by name. It returns the provider handshake.
  A missing name raises `TT-100` before the server starts.
- Choose a tool name and arguments from `list_tools`. Use the resource URI
  from `list_resources`. The app decides which capabilities it exposes.

Keep calls inside the session. `detach` closes the provider, leaving the
session available for other work. The context manager closes the session
and the outer `finally` stops TakeTurn's runtime. See the
[repository MCP example](../examples/workflow_2_mcp.py) for an alternative
that passes a provider object directly.

## MCP versions

TakeTurn works with servers on two versions of the protocol.

| Version | How it is used |
|---|---|
| `2026-07-28` | Preferred. TakeTurn asks for it first. |
| `2025-11-25` | Used when the server is older and does not know the newer one. |

You set nothing. `attach_mcp` agrees on the version each time, and the handshake
it returns names it in `protocol_version`. A saved connection does not hold on to
a version, so a server that you update is used on the newer one at the next attach.

- **Any other version is refused** with `TT-132`, before a tool is called. The
  error names what the server offered and what TakeTurn supports. A missing or
  unreadable version is refused in the same way.
- **A failure is not taken for an older server.** A refused sign-in, a server
  error, a broken connection, or no answer over HTTP ends the attempt with `TT-130`
  or `TT-137`. A stdio server that stays silent counts as an older one, as the
  protocol asks for. TakeTurn waits half of `timeout_ms` for it, and at most ten
  seconds.
- **A stdio server may be started twice.** Some older servers end when they are asked
  for their versions. TakeTurn then starts the command once more, for `2025-11-25`.
- **On `2025-11-25` an HTTP server keeps a session.** When the app restarts, that
  session is gone and calls fail with `TT-130`. Detach and attach again.
- **Runs replay across versions.** A run recorded on one version plays on the
  other. The version alone never stops a replay or counts as a difference. When a
  run names the tools it needs, a tool that is missing or takes other input still
  stops it with `TT-142`.

## TTIC over WebSocket

Install the TTIC extra with `python -m pip install ".[ttic]"` from the
checkout root. The command for the package from PyPI is
`pip install taketurn[ttic]`.

Run this example from the checkout root so that the
[Python reference app](../fixtures/ttic/python/app.py) is available.
TakeTurn picks a free loopback port, issues credentials for one session
and waits up to ten seconds for the app to register. Only the child receives
the token in its environment. Keep it out of logs and saved configuration.

```python
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from taketurn import TakeTurn


class DocTarget:
    def target_key(self):
        return "demo"

    def required_capabilities(self):
        return frozenset()

    async def execute(self, op, payload):
        return {}

    async def release(self):
        pass


fixture = Path("fixtures/ttic/python/app.py").resolve(strict=True)
with TemporaryDirectory() as root:
    tt = TakeTurn(storage_root=root)
    try:
        with tt.open(DocTarget()) as session:
            sid = session.session_id
            listener = tt.instrument.start_ttic_listener(port=0)
            try:
                endpoint = tt.instrument.ttic_endpoint(sid)
                env = dict(
                    os.environ,
                    TAKETURN_TTIC_URL=endpoint.url,
                    TAKETURN_TTIC_SESSION=str(sid),
                    TAKETURN_TTIC_TOKEN=endpoint.reveal_token(),
                )
                with subprocess.Popen([sys.executable, str(fixture)], env=env) as app:
                    try:
                        tt.instrument.await_ttic(sid, timeout_ms=10000)
                        reply = tt.instrument.call(sid, "add", {"a": 20, "b": 22})
                        assert reply.structured == {"sum": 42}
                        print(reply.structured)
                    finally:
                        try:
                            tt.instrument.detach(sid)
                        finally:
                            if app.poll() is None:
                                app.terminate()
            finally:
                listener.stop()
    finally:
        tt.shutdown()
```

Expected output

```text
{'sum': 42}
```

`await_ttic` binds the registered provider to the session. The app's
`add` tool returns its result in `reply.structured`. For your own app,
follow the [TTIC authoring guide](ttic/authoring-guide.md) and the
[wire specification](../protocol/ttic-v1.md). The
[recording example](../examples/workflow_9_ttic_reference.py) also checks
readiness, resets state and loads a saved run.

## Errors

By default, a tool can report a failure in `ToolResult.is_error`. Pass
`raise_on_error=True` to `call` to raise `ToolCallFailedError` for that
result. For exceptions, catch `TakeTurnError` and inspect `error.code`.
The [error classes](../src/taketurn/errors.py) carry additional context.

| Code | Exception | What to check |
|---|---|---|
| `TT-100` | `ConnectionNotFoundError` | Check the registered ID or name and storage root. |
| `TT-101` | `ConnectionExistsError` | Reuse the registered name or choose a new name for another server. |
| `TT-130` | `InstrumentUnavailableError` | Check the installed extra, endpoint and active provider binding. |
| `TT-131` | `EndpointPolicyError` | Check the endpoint host against the loopback policy. |
| `TT-132` | `ProtocolVersionUnsupportedError` | Read `offered` and `required`. Update the server to one of the [supported MCP versions](#mcp-versions). |
| `TT-133` | `SchemaInvalidError` | Inspect the named tool or resource schema at the reported JSON path. |
| `TT-134` | `TticAuthRejectedError` | Pass the current session ID and token to the same app instance. |
| `TT-135` | `ProtocolViolationError` | Inspect the message envelope and request ID. |
| `TT-136` | `PayloadTooLargeError` | Reduce the size of the tool arguments or reply. |
| `TT-137` | `InstrumentTimeoutError` | Check that the app started, registered and responded within the timeout. |
| `TT-138` | `ToolCallFailedError` | Check the arguments and the tool's error response. |
| `TT-139` | `CapabilityNotAdvertisedError` | Check the capabilities the provider advertised at attachment. |

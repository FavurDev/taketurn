# Instrumentation (`tt.instrument`)

Attach MCP or TTIC providers to a session, then list tools, call them,
and read resources through one normalized surface.

```python
from taketurn import TakeTurn

tt = TakeTurn(storage_root="./storage")
try:
    session_id = tt.sessions.create(target)
    tt.instrument.attach_mcp(session_id, connection="my_stdio_server")
    for tool in tt.instrument.list_tools(session_id):
        print(tool.name)
    result = tt.instrument.call(session_id, "echo_tool", arguments={"message": "hi"})
    print(result.content[0].text)
    tt.instrument.detach(session_id)
finally:
    tt.shutdown()
```

For the TTIC loopback flow (`start_ttic_listener`, `ttic_endpoint`,
`await_ttic`) and the full error code table, see the
[instrumentation guide](instrumentation.md). Install the optional
transport with `poetry install --extras ttic`.

# Instrumentation (`tt.instrument`)

Attach MCP or TTIC providers to a session, then list tools, call them,
and read resources through one normalized surface.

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
transport with `pip install taketurn[ttic]`.
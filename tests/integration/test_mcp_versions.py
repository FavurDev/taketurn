"""TakeTurn speaks two versions of MCP, and refuses the others.

Real connections, over stdio and HTTP, to a server of each version.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import shlex
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psutil
import pytest

from taketurn import ConnectionDefinition, TakeTurn
from taketurn.errors import (
    InstrumentTimeoutError,
    InstrumentUnavailableError,
    ProtocolVersionUnsupportedError,
    ToolCallFailedError,
)
from taketurn.instrument.mcp_versions import SUPPORTED_TEXT, SUPPORTED_VERSIONS
from taketurn.instrument.models import HttpEndpoint, McpEndpointUnion, StdioEndpoint
from taketurn.instrument.providers.mcp import McpProvider
from taketurn.models import ConnectionId
from taketurn.sequence.compat import CompatibilityChecker
from taketurn.sequence.model import EvidencePolicy
from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.mcp_older_server import UNKNOWN, hello

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
NEW, OLD = "2026-07-28", "2025-11-25"
LONG_MS = 20000  # for what has to work. Nothing here measures time


def listing(*versions: object) -> dict[str, Any]:
    """What ``server/discover`` answers for a list of versions."""
    return {
        "result": {
            "supportedVersions": list(versions),
            "capabilities": {"tools": {}, "resources": {}},
            "ttlMs": 0,
            "cacheScope": "private",
            "resultType": "complete",
        }
    }


def error(code: int, message: str = "no", supported: list[str] | None = None) -> dict[str, Any]:
    """A JSON-RPC error, with the versions a server names in it."""
    data = {} if supported is None else {"data": {"supported": supported, "requested": NEW}}
    return {"error": {"code": code, "message": message, **data}}


class Servers:
    """Starts servers for one test, and stops them after it."""

    def __init__(self, folder: Path) -> None:
        self.log = folder / "messages.jsonl"
        self.running: list[subprocess.Popen[bytes]] = []

    def command(self, version: str, **options: Any) -> tuple[str, ...]:
        if version == NEW:
            return (sys.executable, "-u", str(FIXTURES / "mcp_fixture_server.py"))
        command = [sys.executable, "-u", str(FIXTURES / "mcp_older_server.py")]
        command += ["--log", str(self.log)]
        for name, value in options.items():
            text = value if isinstance(value, str) else json.dumps(value)
            command += [f"--{name}", text]
        return tuple(command)

    def start(
        self, over: str, version: str = OLD, port: int = 0, **options: Any
    ) -> McpEndpointUnion:
        """Return the endpoint of a server. Over stdio, TakeTurn itself starts it."""
        command = self.command(version, **options)
        if over == "stdio":
            return StdioEndpoint(command=command)
        port = port or free_port()
        if version == NEW:
            command += ("--transport", "streamable-http")
        self.running.append(
            subprocess.Popen(
                (*command, "--port", str(port)),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        )
        until(lambda: answers(port), "the server did not start")
        return HttpEndpoint(url=f"http://127.0.0.1:{port}/mcp")

    def stop(self) -> None:
        # On Windows the Python of a virtual environment only starts the real one, which answers
        # for a moment longer than its starter lives.
        ends = [psutil.Process(process.pid) for process in self.running if process.poll() is None]
        ends += [child for process in ends for child in process.children(recursive=True)]
        for one in ends:
            with contextlib.suppress(psutil.NoSuchProcess):
                one.kill()
        for process in self.running:
            process.wait()
        assert not psutil.wait_procs(ends, timeout=30)[1], "a server did not stop"
        self.running.clear()

    def messages(self) -> list[dict[str, Any]]:
        lines = self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []
        return [json.loads(line) for line in lines]

    def methods(self) -> list[str]:
        return [entry["method"] for entry in self.messages() if "method" in entry]


def until(done: Any, otherwise: str) -> None:
    """Wait for something, for as long as a slow computer may need."""
    deadline = time.monotonic() + 30
    while not done():
        assert time.monotonic() < deadline, otherwise
        time.sleep(0.05)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def answers(port: int) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
    except OSError:
        return False
    return True


@pytest.fixture
def servers(tmp_path: Path) -> Iterator[Servers]:
    made = Servers(tmp_path)
    yield made
    made.stop()


async def refused(
    endpoint: McpEndpointUnion,
    kind: type[Exception] | tuple[type[Exception], ...],
    ms: int = LONG_MS,
) -> Any:
    """Connect, expect this error, and check that nothing of the attempt is left."""
    provider = McpProvider(endpoint)
    with pytest.raises(kind) as caught:
        await provider.connect(ms)
    assert provider.protocol_version is None
    assert (provider._session, provider._exit_stack, provider._process) == (None, None, None)
    return caught.value


@pytest.mark.parametrize("over", ["stdio", "http"])
@pytest.mark.parametrize("version", SUPPORTED_VERSIONS)
@pytest.mark.asyncio
async def test_everything_works_on_both_versions(servers: Servers, version: str, over: str) -> None:
    provider = McpProvider(servers.start(over, version))
    handshake = await provider.connect(LONG_MS)
    assert handshake.protocol_version == provider.protocol_version == version

    (tool,) = await provider.list_tools(LONG_MS)
    (resource,) = await provider.list_resources(LONG_MS)
    # One pair of values for all four: the version and the transport do not change a fingerprint.
    assert (tool.name, tool.fingerprint[:15]) == ("echo_tool", "sha256:e67de82b")
    assert (resource.uri, resource.fingerprint[:15]) == ("fixture://info", "sha256:ab8dbfb0")

    result = await provider.call_tool("echo_tool", {"text": "hi"}, LONG_MS)
    assert result.content[0].text == "Echo: hi"
    assert result.structured is not None and result.structured["echo"] == "hi"
    assert not result.is_error
    assert (await provider.call_tool("nothing", {}, LONG_MS)).is_error
    with pytest.raises(ToolCallFailedError):
        await provider.call_tool("nothing", {}, LONG_MS, raise_on_error=True)

    assert (await provider.read_resource("fixture://info", LONG_MS)).mime_type == "application/json"
    with pytest.raises(ToolCallFailedError):
        await provider.read_resource("fixture://nothing", LONG_MS)

    await provider.close()
    assert provider.protocol_version is None
    with pytest.raises(InstrumentUnavailableError):
        await provider.list_tools(LONG_MS)


@pytest.mark.asyncio
async def test_after_the_handshake_every_message_follows_the_older_rules(servers: Servers) -> None:
    provider = McpProvider(servers.start("http"))
    await provider.connect(LONG_MS)
    await provider.list_tools(LONG_MS)
    await provider.close()

    entries = [entry for entry in servers.messages() if "method" in entry]
    assert [entry["method"] for entry in entries] == [
        "server/discover",
        "initialize",
        "notifications/initialized",
        "tools/list",
        "DELETE",  # the goodbye of a session
    ]
    assert entries[0]["version"] == NEW
    assert (entries[1]["session"], entries[1]["version"]) == (None, None)
    assert all(entry["session"] == "session-1" for entry in entries[2:])
    assert all(entry["version"] == OLD for entry in entries[2:4])


@pytest.mark.parametrize(
    ("discover", "agreed"),
    [
        (listing(OLD, NEW), NEW),
        (listing("2099-01-01", NEW), NEW),
        (listing("2025-06-18", OLD), OLD),
        (error(-32022, supported=[OLD]), OLD),
        (error(-1, "what?"), OLD),  # the specification: not one certain code
        (error(-32000, "Bad Request: Server not initialized"), OLD),
        ({"result": {}}, OLD),
    ],
)
@pytest.mark.asyncio
async def test_the_newest_common_version_wins(
    servers: Servers, discover: dict[str, Any], agreed: str
) -> None:
    provider = McpProvider(servers.start("stdio", discover=discover))
    assert (await provider.connect(LONG_MS)).protocol_version == agreed
    await provider.close()
    assert ("initialize" in servers.methods()) == (agreed == OLD)


@pytest.mark.asyncio
async def test_a_silent_stdio_server_is_an_older_one(servers: Servers) -> None:
    provider = McpProvider(servers.start("stdio", discover=None))
    assert (await provider.connect(6000)).protocol_version == OLD
    assert len(await provider.list_tools(LONG_MS)) == 1
    await provider.close()


@pytest.mark.asyncio
async def test_a_server_that_ends_at_the_question_is_started_again(servers: Servers) -> None:
    provider = McpProvider(servers.start("stdio", strict=1))
    assert (await provider.connect(LONG_MS)).protocol_version == OLD
    assert len(await provider.list_tools(LONG_MS)) == 1
    await provider.close()
    assert servers.methods()[:2] == ["server/discover", "initialize"]
    pids = [entry["pid"] for entry in servers.messages() if "pid" in entry]
    assert len(pids) == 2
    until(lambda: not any(map(psutil.pid_exists, pids)), "a server still runs")


@pytest.mark.asyncio
async def test_a_server_that_does_not_stop_by_itself_is_stopped(servers: Servers) -> None:
    """Also when the time limit passes while the refusal is cleaned up."""
    endpoint = servers.start("stdio", initialize=hello("2025-06-18"), stays=120)
    # On a slow computer the limit can pass before the refusal. The cleanup is the point here.
    either = (ProtocolVersionUnsupportedError, InstrumentTimeoutError)
    await refused(endpoint, either, ms=1500)
    pids = [entry["pid"] for entry in servers.messages() if "pid" in entry]
    until(lambda: not any(map(psutil.pid_exists, pids)), "the server still runs")


def without(answer: dict[str, Any], field: str) -> dict[str, Any]:
    return {"result": {k: v for k, v in answer["result"].items() if k != field}}


@pytest.mark.parametrize(
    ("discover", "initialize", "field"),
    [
        (UNKNOWN, without(hello(), "serverInfo"), "serverInfo"),
        (UNKNOWN, without(hello(), "capabilities"), "capabilities"),
        (without(listing(NEW), "capabilities"), UNKNOWN, "capabilities"),
    ],
)
@pytest.mark.asyncio
async def test_an_incomplete_answer_is_named_for_what_it_is(
    servers: Servers, discover: Any, initialize: Any, field: str
) -> None:
    """The version is fine there, so the error must not blame the version."""
    endpoint = servers.start("stdio", discover=discover, initialize=initialize)
    err = await refused(endpoint, InstrumentUnavailableError)
    assert f"missing or wrong fields: {field}" in str(err)


NONE = "no readable version"
WITHOUT = without(hello(), "protocolVersion")


@pytest.mark.parametrize("over", ["stdio", "http"])
@pytest.mark.parametrize(
    ("discover", "initialize", "offered"),
    [
        (UNKNOWN, hello("2025-06-18"), "2025-06-18"),
        (UNKNOWN, hello("2024-11-05"), "2024-11-05"),
        (UNKNOWN, hello("2099-01-01"), "2099-01-01"),
        (UNKNOWN, hello(""), NONE),
        (UNKNOWN, hello(20251125), NONE),
        (UNKNOWN, WITHOUT, NONE),
        (UNKNOWN, hello("2025-11-25\n"), NONE),
        (UNKNOWN, hello("Bearer s3cr3t " * 40), NONE),
        (UNKNOWN, hello("s3cr3t"), NONE),
        (UNKNOWN, error(-32602, supported=["2024-11-05"]), "2024-11-05"),
        (listing("2025-06-18", "2024-11-05"), hello(), "2025-06-18, 2024-11-05"),
        (listing("2099-01-01"), hello(), "2099-01-01"),
        (error(-32022, supported=["2099-01-01"]), hello(), "2099-01-01"),
        (error(-32022), hello(), NONE),
        (listing(), UNKNOWN, NONE),
        (listing(5), UNKNOWN, NONE),
    ],
)
@pytest.mark.asyncio
async def test_other_versions_are_refused(
    servers: Servers, over: str, discover: Any, initialize: Any, offered: str
) -> None:
    endpoint = servers.start(over, discover=discover, initialize=initialize, token="s3cr3t")
    err = await refused(endpoint, ProtocolVersionUnsupportedError)
    assert (err.code, err.provider, err.offered) == ("TT-132", "mcp", offered)
    assert SUPPORTED_VERSIONS == (NEW, OLD)
    assert err.required == SUPPORTED_TEXT == f"{NEW} or {OLD}"
    assert offered in str(err) and SUPPORTED_TEXT in str(err)
    assert "s3cr3t" not in str(err)
    assert not [name for name in servers.methods() if name.startswith(("tools/", "resources/"))]
    if over == "stdio":
        pid = servers.messages()[0]["pid"]
        until(lambda: not psutil.pid_exists(pid), "the server still runs")


@pytest.mark.parametrize(
    ("status", "says"),
    [
        (401, "refused the sign-in (HTTP 401)"),
        (403, "refused the sign-in (HTTP 403)"),
        (307, "HTTP 307"),
        (429, "HTTP 429"),
        (500, "HTTP 500"),
        (503, "HTTP 503"),
    ],
)
@pytest.mark.asyncio
async def test_a_failure_is_not_an_older_server(servers: Servers, status: int, says: str) -> None:
    # This server would take the older version. Going on with it would hide the failure.
    err = await refused(servers.start("http", status=status), InstrumentUnavailableError)
    assert says in str(err)
    assert servers.methods() == ["server/discover"]


@pytest.mark.parametrize("status", [400, 404, 405, 422])
@pytest.mark.asyncio
async def test_a_plain_refusal_over_http_is_an_older_server(servers: Servers, status: int) -> None:
    provider = McpProvider(servers.start("http", status=status))
    assert (await provider.connect(LONG_MS)).protocol_version == OLD
    await provider.close()


@pytest.mark.asyncio
async def test_no_answer_over_http_is_a_timeout(servers: Servers) -> None:
    await refused(servers.start("http", wait=30), InstrumentTimeoutError, ms=1500)
    assert servers.methods() == ["server/discover"]


@pytest.mark.parametrize("over", ["stdio", "http"])
@pytest.mark.asyncio
async def test_a_newer_server_that_refuses_the_question_is_not_an_older_one(
    servers: Servers, over: str
) -> None:
    endpoint = servers.start(over, discover=error(-32020, "headers do not match"))
    err = await refused(endpoint, InstrumentUnavailableError)
    assert "headers do not match" in str(err)
    assert servers.methods() == ["server/discover"]


@pytest.mark.asyncio
async def test_nobody_there(servers: Servers) -> None:
    nobody = HttpEndpoint(url=f"http://127.0.0.1:{free_port()}/mcp")
    assert "connection" in str(await refused(nobody, InstrumentUnavailableError)).lower()
    gone = StdioEndpoint(command=(sys.executable, "-c", "input()"))
    assert "closed" in str(await refused(gone, InstrumentUnavailableError)).lower()


def saved(name: str, endpoint: McpEndpointUnion) -> ConnectionDefinition:
    stdio = isinstance(endpoint, StdioEndpoint)
    return ConnectionDefinition(
        connection_id=ConnectionId(f"con_{name}"),
        name=name,
        provider_kind="mcp",
        transport="stdio" if stdio else "streamable_http",
        endpoint=shlex.join(endpoint.command) if stdio else endpoint.url,
        created_at=datetime.now(UTC),
    )


@pytest.mark.parametrize("version", SUPPORTED_VERSIONS)
def test_a_saved_connection_works_again_later(
    servers: Servers, tmp_path: Path, version: str
) -> None:
    for again in (False, True):
        tt = TakeTurn(storage_root=tmp_path / "store")
        try:
            if not again:
                tt.connections.register(saved("game", servers.start("stdio", version)))
            session = tt.sessions.create(FakeTarget())
            for _ in range(2):
                handshake = tt.instrument.attach_mcp(session, connection="game", timeout_ms=LONG_MS)
                assert handshake.protocol_version == version
                assert tt.instrument.call(session, "echo_tool", {"text": "hi"}).structured
                tt.instrument.detach(session)
        finally:
            tt.shutdown()


def test_a_saved_connection_follows_a_server_that_was_updated(
    servers: Servers, tmp_path: Path
) -> None:
    """The version is agreed on at each attach. The one before is not held on to."""
    port = free_port()
    tt = TakeTurn(storage_root=tmp_path / "store")
    try:
        session = tt.sessions.create(FakeTarget())
        tt.connections.register(saved("game", servers.start("http", OLD, port)))
        for version in (OLD, NEW, OLD):
            servers.stop()
            servers.start("http", version, port)
            handshake = tt.instrument.attach_mcp(session, connection="game", timeout_ms=LONG_MS)
            assert handshake.protocol_version == version
            tt.instrument.detach(session)
    finally:
        tt.shutdown()


@pytest.mark.parametrize(("recorded", "played"), [(NEW, OLD), (OLD, NEW), (OLD, OLD)])
def test_a_run_replays_on_the_other_version(
    servers: Servers, tmp_path: Path, recorded: str, played: str
) -> None:
    tt = TakeTurn(storage_root=tmp_path / "store")
    try:
        first = tt.sessions.create(FakeTarget(target_key="game"))
        tt.instrument.attach_mcp(first, servers.start("stdio", recorded), timeout_ms=LONG_MS)
        builder = tt.interact(first, evidence=EvidencePolicy(retention="always"))
        builder.instrument.call("echo_tool", {"text": "hi"}, instrument="mcp")
        run = tt.execute(builder.run())

        second = tt.sessions.create(FakeTarget(target_key="game"))
        tt.instrument.attach_mcp(second, servers.start("stdio", played), timeout_ms=LONG_MS)
        again = tt.runs.replay(run.run_id, session_id=second)
        assert again.status == "completed"
        comparison = tt.runs.compare(run.run_id, again.run_id)
        assert comparison.equivalent, comparison.differences

        # A package that names its tools: the names and inputs decide, and not the version.
        views = [tt._runtime.run(tt.runs._live_view_for(one)) for one in (first, second)]
        assert [view.bindings[0].protocol_version for view in views] == [recorded, played]
        package = dataclasses.replace(tt.runs.load(run.run_id), bindings=views[0].bindings)
        CompatibilityChecker.check(package, views[1])
    finally:
        tt.shutdown()


def test_several_attempts_leave_no_process_behind(servers: Servers) -> None:
    endpoint = servers.start("stdio", initialize=hello("2025-06-18"))

    async def attempts() -> None:
        for _ in range(3):
            await refused(endpoint, ProtocolVersionUnsupportedError)

    asyncio.run(attempts())
    pids = [entry["pid"] for entry in servers.messages() if "pid" in entry]
    assert len(pids) == 3
    until(lambda: not any(map(psutil.pid_exists, pids)), "a server still runs")

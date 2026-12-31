"""A small MCP server from before 2026-07-28, written by hand with the standard library.

It keeps to the rules of 2025-11-25 and is strict about them: nothing before the
handshake, and over HTTP a session id and the agreed version with each message. So
a client that mixes the two kinds of version gets an error here. Its answers to the
first two questions can be replaced, to play servers of other versions and broken
ones. Each message it gets is a line in ``--log``, with the process id first.
"""

from __future__ import annotations

import argparse
import json
import os
import socketserver
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

VERSION = "2025-11-25"
SESSION = "session-1"
UNKNOWN = {"error": {"code": -32601, "message": "Method not found"}}
TEXT = {"type": "string"}
TOOL = {  # the same tool and resource as in mcp_fixture_server.py
    "name": "echo_tool",
    "inputSchema": {
        "type": "object",
        "properties": {
            "message": {**TEXT, "description": "Text message to echo"},
            "text": {**TEXT, "description": "Alternative text message to echo"},
        },
        "required": [],
    },
}
RESOURCE = {
    "uri": "fixture://info",
    "name": "Fixture Server Info",
    "mimeType": "application/json",
}


class OlderServer:
    """What the server answers, the same over stdio and HTTP."""

    def __init__(self, options: argparse.Namespace) -> None:
        self.options = options
        self.ready = False
        self.greeted = False
        self.note({"pid": os.getpid()})

    def note(self, entry: dict[str, Any]) -> None:
        with open(self.options.log, "a", encoding="utf-8") as log:
            log.write(json.dumps(entry) + "\n")

    def reply(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Answer one message, or return None for silence."""
        method, params = message["method"], message.get("params") or {}
        if method == "notifications/initialized":
            self.ready = True
        if "id" not in message:
            return None
        body: dict[str, Any] | None
        if method == "server/discover":
            body = json.loads(self.options.discover)
        elif method == "initialize":
            body = json.loads(self.options.initialize)
        elif not self.ready:
            body = {"error": {"code": -32602, "message": "Not initialized"}}
        elif "io.modelcontextprotocol/protocolVersion" in params.get("_meta", {}):
            body = {"error": {"code": -32602, "message": "This belongs to 2026-07-28"}}
        else:
            body = self.use(method, params)
        return None if body is None else {"jsonrpc": "2.0", "id": message["id"], **body}

    def use(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "tools/list":
            return {"result": {"tools": [TOOL]}}
        if method == "tools/call":
            if params["name"] != "echo_tool":
                said = {"type": "text", "text": f"Unknown tool: {params['name']}"}
                return {"result": {"content": [said], "isError": True}}
            text = params["arguments"].get("text") or params["arguments"].get("message") or ""
            when = "2026-07-28T00:00:00Z"
            lines = (f"Echo: {text}", f"Timestamp: {when}")
            return {
                "result": {
                    "content": [{"type": "text", "text": line} for line in lines],
                    "structuredContent": {"echo": text, "timestamp": when, "length": len(text)},
                }
            }
        if method == "resources/list":
            return {"result": {"resources": [RESOURCE]}}
        if method == "resources/read":
            if params["uri"] != RESOURCE["uri"]:
                return {"error": {"code": -32002, "message": "No such thing"}}
            content = {"uri": RESOURCE["uri"], "mimeType": "application/json", "text": "{}"}
            return {"result": {"contents": [content]}}
        return UNKNOWN


def serve_stdio(server: OlderServer) -> None:
    for line in sys.stdin:
        message = json.loads(line)
        server.note({"method": message.get("method")})
        if server.options.strict and not server.greeted and message["method"] != "initialize":
            return  # as servers do that are written with some versions of the Rust SDK
        server.greeted = True
        if answer := server.reply(message):
            print(json.dumps(answer), flush=True)
    time.sleep(server.options.stays)


class LocalServer(ThreadingHTTPServer):
    """Python's own server first asks the network for the name of 127.0.0.1, and answers nobody
    until then. On GitHub's Macs that took more than the 30 s that a test waits."""

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


def serve_http(server: OlderServer, port: int) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = message.get("method")
            session = self.headers.get("Mcp-Session-Id")
            version = self.headers.get("MCP-Protocol-Version")
            server.note({"method": method, "session": session, "version": version})
            if method == "server/discover" and server.options.wait:
                time.sleep(server.options.wait)
            if method == "server/discover" and server.options.status:
                return self.send(server.options.status, None)
            if method not in ("initialize", "server/discover"):
                if session != SESSION:
                    return self.send(404 if session else 400, None)
                if version != VERSION:
                    return self.send(400, None)
            answer = server.reply(message)
            return self.send(200 if answer else 202, answer, first=method == "initialize")

        def do_GET(self) -> None:  # noqa: N802
            self.send(405, None)

        def do_DELETE(self) -> None:  # noqa: N802
            server.note({"method": "DELETE", "session": self.headers.get("Mcp-Session-Id")})
            self.send(200, None)

        def send(self, status: int, answer: dict[str, Any] | None, first: bool = False) -> None:
            body = json.dumps(answer).encode() if answer else b""
            self.send_response(status)
            if first:
                self.send_header("Mcp-Session-Id", SESSION)
            if answer:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    LocalServer(("127.0.0.1", port), Handler).serve_forever()


def hello(version: object = VERSION) -> dict[str, Any]:
    """What ``initialize`` answers for a version."""
    capabilities = {"tools": {}, "resources": {}}
    info = {"name": "older-server", "version": "1"}
    result = {"protocolVersion": version, "capabilities": capabilities, "serverInfo": info}
    return {"result": result}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", required=True)
    parser.add_argument("--port", type=int, help="HTTP on this port instead of stdio")
    parser.add_argument("--discover", default=json.dumps(UNKNOWN), help="JSON, null for silence")
    parser.add_argument("--initialize", default=json.dumps(hello()), help="JSON")
    parser.add_argument("--status", type=int, help="HTTP status of the answer to server/discover")
    parser.add_argument("--wait", type=float, default=0, help="seconds before that answer")
    parser.add_argument("--strict", type=int, help="end when the first message is another one")
    parser.add_argument("--stays", type=float, default=0, help="seconds it lives without input")
    parser.add_argument("--token", help="not used, a secret on the command line")
    options = parser.parse_args()
    server = OlderServer(options)
    if options.port:
        serve_http(server, options.port)
    else:
        serve_stdio(server)


if __name__ == "__main__":
    main()

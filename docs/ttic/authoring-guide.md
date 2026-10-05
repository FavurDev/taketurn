# TTIC Instrumentation Authoring Guide

This guide covers one section per fixture language. Every fixture reads `TAKETURN_TTIC_URL` and `TAKETURN_TTIC_TOKEN`, registers, exposes at least `echo` and `add`, returns -32602 for invalid arguments and -32601 for an unknown tool, exits non-zero within 5 s when the registration token is rejected, and exits 0 when the connection is closed. The wire contract is `protocol/ttic-v1.schema.json`, explained in `protocol/ttic-v1.md`. The recommended profile tools are defined in `docs/ttic/baseline-profile.md`.

## C++

Prerequisites: CMake 3.20 or newer and a C++17 compiler. WebSocket library: none; the fixture frames the protocol over OS sockets directly (Winsock on Windows, POSIX sockets elsewhere). Registration: see `fixtures/ttic/cpp/main.cpp`, which builds the register frame, sends the tool list, and dispatches calls. Error mapping: invalid `add` arguments return -32602; an unknown tool name returns -32601. Run command: the build step is recorded in `fixtures/ttic/cpp/run.json` and the build-if-stale runner is `fixtures/ttic/cpp/run.py`; the project is declared in `fixtures/ttic/cpp/CMakeLists.txt`. Pitfalls: the build directory is gitignored and rebuilt when stale; client frames are masked; the app exits non-zero within 5 s on token rejection and exits 0 on server close.

## C#

Prerequisites: .NET 10 SDK. WebSocket library: System.Net.WebSockets ClientWebSocket from the shared framework, no extra package. Registration: see `fixtures/ttic/csharp/Program.cs`, which connects, sends the register frame, answers tool listing, and dispatches calls. Error mapping: invalid `add` arguments return -32602; an unknown tool name returns -32601. Run command: recorded in `fixtures/ttic/csharp/run.json` as a dotnet run invocation over the project in `fixtures/ttic/csharp/App.csproj`. Pitfalls: answer the server close handshake instead of dropping the socket; wire the cancellation token through sends and receives; the app exits non-zero within 5 s on token rejection and exits 0 on server close.

## Go

Prerequisites: Go 1.26 or newer. WebSocket library: none; the fixture performs the handshake and framing with the standard library only. Registration: see `fixtures/ttic/go/main.go`, which dials, sends the register frame, answers tool listing, and dispatches calls. The module is declared in `fixtures/ttic/go/go.mod`. Error mapping: invalid `add` arguments return -32602; an unknown tool name returns -32601. Run command: recorded in `fixtures/ttic/go/run.json` as a go run invocation. Pitfalls: hash the handshake key with SHA-1 and base64 exactly; mask every client frame; read the environment before dialing; the app exits non-zero within 5 s on token rejection and exits 0 on server close.

## Java

Prerequisites: JDK 17 or newer and Python for the jar-packaging helper. WebSocket library: java.net.http WebSocket from the JDK, no extra dependency. Registration: see `fixtures/ttic/java/App.java`, which connects, sends the register frame, answers tool listing, and dispatches calls. Error mapping: invalid `add` arguments return -32602; an unknown tool name returns -32601. Run command: recorded in `fixtures/ttic/java/run.json` as a java jar invocation; the jar is built by `fixtures/ttic/java/package_jar.py`. Pitfalls: wait for registration before serving calls; reject booleans and non-finite numbers as invalid; the app exits non-zero within 5 s on token rejection and exits 0 on server close.

## Python

Prerequisites: Python 3.11 or newer and the websockets package. WebSocket library: websockets. Registration: see `fixtures/ttic/python/app.py`, which connects, sends the register frame, answers tool listing, and dispatches `echo` and `add` calls. Error mapping: invalid `add` arguments return -32602; an unknown tool name returns -32601. Run command: recorded in `fixtures/ttic/python/run.json` as an interpreter invocation of the app file. Pitfalls: validate argument types strictly including boolean rejection; keep serving after an error response; the app exits non-zero within 5 s on token rejection and exits 0 on server close.

## Rust

Prerequisites: stable cargo toolchain. WebSocket library: tungstenite 0.24 with serde_json 1.0, declared in `fixtures/ttic/rust/Cargo.toml`. Registration: see `fixtures/ttic/rust/src/main.rs`, which connects, sends the register frame, answers tool listing, and dispatches calls. Error mapping: invalid `add` arguments return -32602; an unknown tool name returns -32601. Run command: recorded in `fixtures/ttic/rust/run.json` as a cargo release build followed by a cargo release run. Pitfalls: send text frames for JSON-RPC payloads; the release profile strips symbols so build output stays free of workspace paths; the app exits non-zero within 5 s on token rejection and exits 0 on server close.

## TypeScript

Prerequisites: Node 22 or newer, no dependencies. WebSocket library: the Node global WebSocket, declared dependency-free in `fixtures/ttic/typescript/package.json`. Registration: see `fixtures/ttic/typescript/app.js`, which connects, sends the register frame, answers tool listing, and dispatches calls. Error mapping: invalid `add` arguments return -32602; an unknown tool name returns -32601. Run command: recorded in `fixtures/ttic/typescript/run.json` as a node invocation of the app file. Pitfalls: the global WebSocket requires Node 22 or newer; terminate the process on server close for exit 0; the app exits non-zero within 5 s on token rejection.

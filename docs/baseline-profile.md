# TakeTurn Baseline Profile — Phase 9 Sprint 1 Task 9 (M2 start)

Status: FINAL. Date: 2026-10-05. Host: Windows 11 build 22631, AMD64. Live re-probed this session: all 7 toolchains present, versions confirmed.
Honesty rule: ADR-902 — an absent toolchain yields ENVIRONMENT_LIMITED with a reason, never an assumed pass. The Python row passes on this host.

## Probe evidence

Probe script: `tmp/probe_task9.py` (shutil.which plus a version invocation, 15 s timeout per binary). Run exit code 0.

- python => PRESENT path=C:\Python313\python.EXE ver=Python 3.13.16
- node => PRESENT path=C:\Program Files\nodejs\node.EXE ver=v24.19.0
- dotnet => PRESENT path=C:\Program Files\dotnet\dotnet.EXE ver=10.0.204
- cmake => PRESENT path=C:\Program Files\CMake\bin\cmake.EXE ver=cmake version 4.4.2
- javac => PRESENT ver=javac 21.0.12; java openjdk 21.0.12 present
- go => PRESENT ver=go version go1.26.7 windows/amd64
- cargo => PRESENT ver=cargo 1.97.1
- g++ => PRESENT ver=g++ 16.1.0

## Per-language availability

### python — AVAILABLE — expected verdict PASS

Fixture: `fixtures/ttic/python`. Launch: `python fixtures/ttic/python/app.py`. Toolchain key: `python`. Expected verdict: PASS.

### typescript — AVAILABLE — expected verdict PASS

Fixture: `fixtures/ttic/typescript`. Launch: `node fixtures/ttic/typescript/app.js`. Toolchain key: `node`. Expected verdict: PASS.

### csharp — AVAILABLE — expected verdict PASS

Fixture: `fixtures/ttic/csharp`. Launch: `dotnet run --project fixtures/ttic/csharp`. Toolchain key: `dotnet`. Expected verdict: PASS.

### cpp — AVAILABLE — expected verdict PASS

Fixture: `fixtures/ttic/cpp`. Launch: `python fixtures/ttic/cpp/run.py`. Toolchain key: `cmake` (g++ 16.1.0 also present). Expected verdict: PASS.

### java — AVAILABLE — expected verdict PASS

Fixture: `fixtures/ttic/java`. Launch: `java -jar fixtures/ttic/java/app.jar`. Toolchain key: `javac`. Expected verdict: PASS.

### go — AVAILABLE — expected verdict PASS

Fixture: `fixtures/ttic/go`. Launch: `go run ./fixtures/ttic/go`. Toolchain key: `go`. Expected verdict: PASS.

### rust — AVAILABLE — expected verdict PASS

Fixture: `fixtures/ttic/rust`. Launch: `cargo run --manifest-path fixtures/ttic/rust/Cargo.toml`. Toolchain key: `cargo`. Expected verdict: PASS.

## ENVIRONMENT_LIMITED fallback rule

When a toolchain is absent at matrix time, the entry verdict is ENVIRONMENT_LIMITED with reason `toolchain '<key>' not found` — never an assumed pass. No absent toolchains on this host at draft time.

## Cross-check vs Task 3 matrix

Task 3 matrix result (sprints/phase-9-sprint-1.md Files Modified, commit 49eb23c): ALL 7 ROWS LIVE PASS on this host (12 passed, 1 skipped). Live re-probing in this session agrees on all 7 rows. Mismatches: none. Follow-up: none required on this host; on any host where a toolchain is absent, record ENVIRONMENT_LIMITED with the missing-binary reason per ADR-902.

## Profile constants reference

`TAKETURN_FIXTURE_PROFILE` default `baseline`; values `baseline`, `none`. Error codes: -32602 invalid params, -32601 unknown tool, no overrides (`src/taketurn/regression/lifecycle_spec.py`).

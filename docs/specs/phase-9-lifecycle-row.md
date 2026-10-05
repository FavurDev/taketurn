# LifecycleRow Specification
**Version**: 1.0
**Date**: 2026-10-05
**Status**: Active

## Decisions

### Invalid-params error code
**Value**: -32602
**Type**: number
**Usage**: Expected JSON-RPC code for invalid fixture calls in every LifecycleRow

### Unknown-tool error code
**Value**: -32601
**Type**: number
**Usage**: Expected JSON-RPC code for unknown-tool fixture calls

### Error-code overrides
**Value**: {}
**Type**: enum
**Usage**: Per-language override map; empty means zero overrides recorded

### Fixture profile env var
**Value**: TAKETURN_FIXTURE_PROFILE
**Type**: string
**Usage**: Environment variable selecting the fixture profile

### Baseline profile
**Value**: baseline
**Type**: string
**Usage**: Default fixture profile value

### None profile
**Value**: none
**Type**: string
**Usage**: Opt-out fixture profile value

### Default profile
**Value**: baseline
**Type**: string
**Usage**: Profile used when TAKETURN_FIXTURE_PROFILE is unset

## Row Table

| language | fixture_dir | launch | toolchain | expected_error_code |
|---|---|---|---|---|
| csharp | fixtures/ttic/csharp | dotnet run --project fixtures/ttic/csharp | dotnet | -32602 |
| cpp | fixtures/ttic/cpp | python fixtures/ttic/cpp/run.py | cmake | -32602 |
| python | fixtures/ttic/python | python fixtures/ttic/python/app.py | python | -32602 |
| typescript | fixtures/ttic/typescript | node fixtures/ttic/typescript/app.js | node | -32602 |
| java | fixtures/ttic/java | java -jar fixtures/ttic/java/app.jar | javac | -32602 |
| go | fixtures/ttic/go | go run ./fixtures/ttic/go | go | -32602 |
| rust | fixtures/ttic/rust | cargo run --manifest-path fixtures/ttic/rust/Cargo.toml | cargo | -32602 |

## Overrides

Zero overrides recorded. Every row aligns to -32602.

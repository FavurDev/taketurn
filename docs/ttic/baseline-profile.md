# Baseline Profile Specification

**Status**: RECOMMENDED / NON-MANDATORY

**Version**: 1.0

**Date**: 2026-10-05

The baseline profile is guidance for TTIC app authors. It is recommended and non-mandatory: TakeTurn connects, lists, and calls tools on any conforming TTIC app, including an app that exposes none of the profile tools. An app exposing only `echo` and `add`, as in `fixtures/ttic/python/app.py`, operates with no error and no refusal. The wire contract for every tool call is `protocol/ttic-v1.schema.json`, explained in `protocol/ttic-v1.md`.

## Readiness

**Tool name**: `taketurn.readiness`

**Input**: an empty object with no arguments.

**Output**: `ready` set to true once the app finished startup and accepts tool calls, or `ready` set to false with a `detail` string while the app is still starting.

**Behavior**: a test author calls `taketurn.readiness` after registration and proceeds only when `ready` is true. The call never changes app state.

## State

**Tool name**: `taketurn.state`

**Input**: an empty object with no arguments.

**Output**: a `state` field holding the full app snapshot as a JSON-serializable object.

**Behavior**: two calls with no tool call between them return equal snapshots. The snapshot holds objects, arrays, strings, numbers, booleans, and null only.

## Reset

**Tool name**: `taketurn.reset`

**Input**: an object with an optional integer `seed`; when absent the app uses 0.

**Output**: a `reset` field set to true after the app returns to its initial deterministic state.

**Behavior**: after `taketurn.reset` returns, `taketurn.state` returns the documented initial state. The same seed and the same inputs give the same tool results.

## Setup

Setup is a convention, not a tool. The fixture accepts configuration through the environment before registration: `TAKETURN_TTIC_URL` carries the listener URL and `TAKETURN_TTIC_TOKEN` carries the registration token. Further settings use additional environment variables read before the register frame is sent. No setup tool call exists.

## Deterministic test

Deterministic test is a convention, not a tool. The same seed passed to `taketurn.reset` and the same tool inputs give the same tool results on every run. Worked deterministic call examples live in `protocol/ttic-v1.examples.json`. A loopback walkthrough driving the default fixture is `examples/workflow_3_ttic.py`, launched per `fixtures/ttic/python/run.json`.

## Optionality proof

TakeTurn places no requirement on profile tools at registration: an app listing only `echo` and `add` registers, answers tool listing, and serves calls. Invalid arguments produce JSON-RPC error -32602 and the app stays alive; an unknown tool name produces JSON-RPC error -32601. The per-language authoring companion is `docs/ttic/authoring-guide.md`.

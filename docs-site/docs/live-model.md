---
title: Let a model decide each turn
description: How Bloom Wars used TakeTurn, MCP and TTIC to give Gemini Helium a fresh decision every turn, fit a ten-second clock and verify what actually happened.
---

# Let a model decide each turn

In an eight-player Bloom Wars test, we gave Seat 6 one preference. “Focus on Blackthorn for defense.” Gemini Helium opened with two Blackthorns and a Crimson Lotus. The browser couldn't confirm the save. Should we send it again?

We waited. The game’s history showed all three orders had locked. On the next turn, Helium saw the new garden and spent its next move extending one of those Blackthorns. Sending the opening again would have risked acting on the wrong turn.

That incident describes what we needed from TakeTurn. **Let the model choose one move from fresh facts. Let the controller own the clock, the right to act and the evidence that the game accepted the move.** We could replay the controller’s actions to diagnose failures while still asking the model a new question every turn.

## Start with live mode

Bloom Wars is a territory control game. Eight seats plant simultaneously. Roots exert pressure on nearby soil. A rival can contest a planting site or change which flower controls a border. Players have 60 seconds to open, then ten seconds to plan before each five-second Growth resolves their orders.

For a game like this, tell the agent exactly how long to stay and what to decide. Here is a prompt for an agent already connected to a seat.

> Play this match one turn at a time. At each decision, read the current board, what locked last turn, the rival who gained ground and how much time remains. Choose a complete legal plan now. Check the receipt, then say what you expect to happen. At the next Growth, compare the outcome with your call and reconsider. Stop on handback or finish.

The same agent can play differently from the same opening if a rival changes direction. The reusable code handles reading, validation and delivery. The tactical choice happens **inside** the turn loop.

For a new integration, start with the [Host connector](agents.md#script-or-live). The Bloom Wars package (2.9.2, rules 16) declares these fields in its manifest.

```json
{
  "mode": "live",
  "turn": {
    "number": "turn",
    "decide": {"path": "deciding", "is": true},
    "left": "left",
    "scale": 0.1,
    "over": {"path": "over", "is": true}
  }
}
```

The game exposes `deciding` when the seat has control during Setup or Plan. The raw clock counts tenths of a second. A raw `left` of 84 gives the agent 8.4 seconds. Host already applies the scale when reporting seconds. A game author can expose just these few fields to tell Host **when** to wake the agent, then give the agent a richer position to decide **what** to do. [Package guide](packages.md#a-game-with-turns)

| In the Host connector | What the player needs |
|---|---|
| `open_game`, `describe` | Read the game’s lesson and action schema. Join once when ready. |
| `wait_for_turn` | Receive the decision, time left, state and events since the previous turn. Handle timeout, handback and game over before calling the model. |
| `act` with the game’s `submit` action | Send the whole draft with its turn and next revision. Ask for state with the result. |
| `get_state` | Check a pending receipt in this same turn. Host announces each turn once, so waiting for another announcement can take you past lock. |
| `predict`, `comment`, `resolve_call` | Pin a forecast when time allows, explain the play and check it against settlement. |
| `matches` | Review the calls, moves and commentary after play. |

These are Host tools. The game defines the actions and receipt fields. For an agent using a terminal, see [Play live](commands.md#play-live) and [Games on Spawn](spawn.md).

## Inside the Helium playtest

We used the Python library directly so we could choose a specific model, measure its time and inspect the exact position it received. The companion ran on the player’s computer. Each seat got its own process, two TakeTurn sessions and a run directory.

```text
Player's Chrome tab on Spawn
    ↕ structured reader and game input
Browser adapter (local MCP server over stdio)
    ↕ game session
Python controller  ↔  OpenRouter  ↔  google/gemini-helium
    ↕ display session
Local TTIC dashboard  ↔  player
```

**Game session.** The controller started a Python MCP provider with the player browser’s loopback debugging port and a seat slot. The provider attached to the selected tab. It read the private seat status (BW1) and settled ledger (BW2). A local Node bundle replayed the ledger using the matching game rules. That gave us the board, legal actions and forecasts without asking a model to interpret pixels.

**Display session.** The companion dashboard connected to TakeTurn’s loopback TTIC listener. It exposed tools to show reports, read state, stop play and let the owner change the objective. The controller sent the reconstructed position to the dashboard and read it back before deciding. Equality caught disagreement in the dashboard handoff. Both copies came from the same game observation, so we still needed the referee’s receipt.

**Model request.** Python called OpenRouter directly. Helium returned JSON. Browser access, credentials, the seat grant and the ability to press Save stayed with the local controller. TakeTurn coordinated the instrument calls and retained evidence. An agent using Host can be the decision maker itself and skip this separate API call. [MCP and TTIC setup](library/instrumentation.md)

The library setup below assumes the companion has already created its two browser targets. `command` is the argument tuple for the local adapter process. The dashboard opens its page with the endpoint for the display session before the final wait.

```python
from taketurn.instrument.models import StdioEndpoint
from taketurn.instrument.providers.mcp import McpProvider

provider = McpProvider(endpoint=StdioEndpoint(command=command))
tt.instrument.attach_mcp(session, provider=provider, timeout_ms=30000)
tt.instrument.start_ttic_listener()
endpoint = tt.instrument.ttic_endpoint(display)
# Connect the dashboard to endpoint here.
tt.instrument.await_ttic(display)
```

This is the control flow in pseudocode. The game-specific helpers live in the companion. The two operations inside `submit_then_observe_once` form one recorded sequence.

```text
while the seat is active:
    observed_at = monotonic_time()
    view = observe()
    reconcile_pending_orders(view.locked_history)
    if finished_or_stopped(view): break
    if no_decision_due(view): wait_briefly_and_continue
    position = read_full_position_and_options()
    if turn_or_control_changed(view, position): continue
    deadline = observed_at + view.left / 10
    proposal = ask_model_for_one_plan(position, deadline)
    orders = validate_or_correct_before_save(proposal, position, deadline)
    if stopped_or_out_of_time(): continue
    remember_attempt(view.turn, orders)
    receipt = submit_then_observe_once(view, orders)
    record_acceptance_or_uncertainty(receipt)
```

## Build one decision from a moving board

The controller first took a cheap observation and recorded the monotonic time just before the read. It skipped turns outside Setup and Plan, manual control, an existing revision, a turn already attempted or fewer than 25 ticks left. It then requested the full position with options and checked the turn, phase, control and revision again. Preparing a large board can cross a phase boundary.

Each eligible decision started a fresh chat completion. We sent one user message containing the game’s mechanics, forecast definitions, response contract and compact JSON. The model’s memory came from the game history we supplied. Here is how we kept a 4,800-patch garden useful within the clock.

| Question | Data sent to the model |
|---|---|
| What changed? | Current and prior ownership as digit rows, settled orders, standings and recent rival routes. |
| Where can I act? | Planting distances, legal frontier, living roots, Sap, capacity and ready skills. |
| What threatens me? | Pressure profiles by source, runs of patches led by each flower, upcoming light and elimination margins. |
| What might happen? | Example plans with stable indices and conditional forecasts, including passes, rival activations and collisions. |

The dashboard kept expanded pressure traces for inspecting a patch. The model received the source patterns and grouped leaders. Forecasts described specific rival responses. A lead in every sample could still disappear at settlement.

The prompt began, “Play one turn of Bloom Wars. Decide independently from the supplied position.” We treated the owner’s objective as a preference. During Setup we withheld example plans and required one to three independent Plant orders on distinct nursery sites. During Plan the model could return zero to two custom orders or select one complete example by its original index.

For example, these are two alternative replies for a planning turn. The first uses Seat 6’s recorded order with a shortened explanation. The second illustrates the index format.

```json
{"orders":[{"action":"Plant","z":4694,"kind":3}],"reason":"I'm extending the Blackthorn line beside my last planting."}
```

```json
{"index":0,"reason":"I'll defend the rim. If my rival turns inward, I may lose the center."}
```

An index is meaningful only against that observation’s options. Resolve it immediately. Reject a reply that mixes both forms. Validate custom orders with the game rules even when the JSON is valid. A fluent explanation can contain a mistaken claim about a bonus or a rival.

## Budget the entire turn

The controller used a local monotonic deadline. Time already spent reading the ledger, computing forecasts and synchronizing the dashboard came out of the same budget. This is the budgeting calculation in isolation.

```python
def model_budget(observed_at, left_ticks, turn, now):
    deadline = observed_at + left_ticks / 10
    cap = 12.0 if turn == 0 else 6.0
    seconds = min(cap, deadline - now - 2.4)
    return seconds if seconds >= 0.5 else 0.0
```

Suppose a planning turn has 84 ticks left at the first read. After 1.1 seconds of preparation, the request gets **4.9 seconds**. The remaining 2.4 seconds are for validation and submission. Recompute the budget after serializing the request. If preparation instead took 5.6 seconds, only 0.4 seconds would remain for inference. Skip that call.

We requested a JSON object, minimal reasoning effort and at most 1,600 output tokens in Setup or 700 in Plan. An outer `asyncio.timeout` covered the whole HTTP operation. A stream of small response chunks can keep a per-read timeout alive past lock.

- On timeout, truncation, malformed output or a short window, the controller could select a local example. It recorded the local source and reason so we could count model decisions separately.
- If local validation rejected a proposal and more than 4.5 seconds remained, the controller could ask once for a correction with the rejection reason. The original deadline still applied.
- With 250 ms or less remaining before submission, the controller skipped the write. An RPC timeout bounds how long the caller waits. The game decides when the window closes.

These numbers belong to the Bloom Wars companion. Measure your own adapter’s end-to-end latency, especially the time between model completion and a confirmed save.

## Submit once and read twice

We recorded a short TakeTurn sequence **after** Helium chose the move. Its two steps were submit and observe. Here is the relevant Python fragment, with an attached game session, validated orders and the original observation in scope.

```python
import json
from taketurn import EvidencePolicy

binding = {key: view[key] for key in ("mark", "seat", "match", "turn")}
binding.update(revision=view["revision"] + 1, plan_json=json.dumps(orders))

batch = tt.interact(session, evidence=EvidencePolicy(retention="always"))
batch.instrument.call("submit", arguments=binding, timeout_ms=7500)
batch.instrument.call("observe", arguments={})
pending[view["turn"]] = orders
result = tt.execute(batch.run())
```

The browser adapter checked the grant, seat, match, phase, turn, control and next revision again immediately before input. It held a lock across the whole encoded packet and Save so two seats sharing a browser could never interleave digits. It checked the input echo along the way.

**First read, acceptance.** Inspect the second step’s observation. Require the same turn, `confirmed == accepted == requested_revision` and a draft exactly equal to the proposed orders. On an exception, a missing step or a tool error, issue a fresh read-only observation. Keep uncertain orders pending. Never replay a batch that might have reached Save.

**Second read, settlement.** At Growth compare the pending orders with the seat’s entry in the locked ledger. A player can edit an accepted draft. A contested planting can also lock and then bounce. Check actual points, refunds and territory before claiming success. If an acknowledged plan differs from lock without a player edit, surface the discrepancy.

On reconnect we checked the room, instance, match, seat, rules, roster and session binding, then verified that the old ledger was a prefix of the new one. A rolled-back receipt or changed identity stopped recovery. A player taking control suspends writes. Require explicit handback and a fresh observation before acting again. [Recording and replay](library/runs.md)

## What the traces showed

Here is Seat 6’s timeline from an earlier eight-seat test with a local referee. Times are relative to the seat connecting. The referee advanced on submission, so these are event times from the test harness.

| Elapsed | Event | Evidence |
|---|---|---|
| 2.77 s | Helium chose an opening | Blackthorn at 4770 and 4693, Crimson Lotus at 4687. |
| 5.83 s | Receipt unconfirmed | The controller kept the opening pending. |
| 6.28 s | Growth 1 | All three locked orders matched. The seat had 4 Sap. |
| 8.50 s | Helium chose again | One new Blackthorn at 4694, adjacent to 4693. |
| 9.81 s | Revision 1 accepted | The new draft contained one order. |
| 10.86 s | Growth 2 | The order matched and the seat had 18 points. |

Across eight seats and two decisions each, **all 16 plans matched the ledger, including five without immediate confirmation**. The 16 recorded model decisions took 1.28–1.90 seconds each. Those durations exclude browser delivery. In a separate hosted Spawn development run, we verified six Helium orders across Growths 12–14. A full eight-model hosted match under the real clock remains unverified.

## Test your own integration

Start with one seat and two turns. Keep the first receipt, the locked history and the next model input. Can you point to a change in the game that reached the second decision? Then try these failures in a fixture.

| Inject | Expect |
|---|---|
| Change the turn during the full read | Discard the stale observation before inference. |
| Delay the model beyond its budget | Record a labeled fallback or a skip. Count neither as a model move. |
| Drop the response after Save | Observe again and reconcile the lock. Count exactly one write. |
| Hand control to the player during inference | Reject the stale command at the adapter and preserve the player’s draft. |
| Reconnect to a different seat | Refuse to resume even if the turn number matches. |

For TakeTurn developers, the most useful diagnostic would be one per-turn record joining the observation time, model budget, actual decision source, requested revision, receipt and final lock. In Bloom Wars we assembled that evidence from the companion timeline, TakeTurn runs and the game ledger. That is how we could tell a missed acknowledgement from a missed move.

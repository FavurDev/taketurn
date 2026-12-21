# Autoplayer Replays

This directory holds animated WebP replays and poster stills assembled from
recorded 2048 autoplayer games.

## File naming

Inside `autoplayer/replays/` (`DEFAULT_REPLAYS_DIR`), each assembled replay
writes two files:

- `<seed>-<run_id>.webp` — the animated replay (for example, `7-run_ab12cd34.webp`).
- `<seed>-<run_id>-poster.png` — the matching poster still.

`<seed>` is the game seed and `<run_id>` is the first entry of
`game.json["run_ids"]`.

The source game package lives under
`autoplayer/games/seed-<seed>-<policy>-<UTC stamp>/` and contains `game.json`,
`frames.jsonl`, and (when halted) `halt.json`.

## How replays are produced

Assemble a replay from a recorded game directory with the autoplayer CLI:

```bash
poetry run python -m autoplayer replay --game <game-dir>/game.json --preset social
```

`autoplayer.replay.assemble_replay` delegates encoding to the public TakeTurn
facade:

```python
turn.runs.export_animation(
    run_ids,
    preset=preset,
    captions=frames_path,
    stop_reason=stop_reason,
)
```

It then copies the resulting `.webp` and `-poster.png` files into
`autoplayer/replays/`. You can also invoke `turn.runs.export_animation`
directly with a game's run IDs, or use the equivalent CLI:
`poetry run python -m taketurn runs export <run_id>`.

## Size budget

- `social` preset (default): **15 MiB** (15,728,640 bytes) budget at **700x800**.
- `github` preset: **5 MiB** (5,242,880 bytes) budget at **700x800**.

The encoder walks the quality ladder `90 / 85 / 80 / 75` and then applies frame
decimation (`2`, `3`, `4`). If the output still cannot fit within the budget,
encoding fails with `TT-163` (`AnimationSizeBudgetError`) and writes nothing.

## Stop-reason card

When `game.json["status"] == "halted"`, `assemble_replay` passes
`game.json["halt_reason"]` (or `stop_reason`) to `turn.runs.export_animation`.
The encoder renders a stop-reason card on the final frame so a halted game
(`key-drop`, `rules-mismatch`, `max-moves`) is visibly distinguishable from a
completed game. Non-halted games pass `stop_reason=None` and omit the card.

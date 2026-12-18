# Regression patches

Deliberate regressions applied only to throwaway copies by `harness.throwaway.prepare_build`.

- `01-double-merge.diff` — `src/game/board.py`: a merged tile is not marked consumed and merges again in the same slide, so `[2, 2, 4, 0]` slid left becomes `[8, 0, 0, 0]`.
- `02-undo-score-not-restored.diff` — `src/game/app.py`: undo restores the grid but leaves the post-move score instead of the pre-move score.
- `03-achievement-never-fires.diff` — `src/game/achievements.py`: the `tile_128` ("Tile 128") unlock predicate always returns False, so reaching 128 never unlocks the achievement.

"""Throwaway Phase 1-style spike module providing pure 2048 slide/merge primitives for the freeze tests; stdlib only."""

DIRECTIONS = ("left", "right", "up", "down")
GRID_SIZE = 4


def resolve_row_left(row: list[int]) -> tuple[list[int], int]:
    """Compact one 4-cell row leftward, merging equal neighbours once each.

    Args:
        row: Sequence of exactly GRID_SIZE integers; 0 means empty.

    Returns:
        Tuple of the new row and the sum of values absorbed by merges.

    Raises:
        ValueError: On wrong length, non-int cell, or negative cell.
    """
    if len(row) != GRID_SIZE:
        raise ValueError(f"Expected row length {GRID_SIZE}, got {len(row)}")
    for i, cell in enumerate(row):
        if isinstance(cell, bool) or not isinstance(cell, int):
            raise ValueError(f"Non-integer cell {cell!r} at index {i}")
        if cell < 0:
            raise ValueError(f"Negative cell {cell!r} at index {i}")
    tiles = [v for v in row if v != 0]
    merged: list[int] = []
    delta = 0
    i = 0
    while i < len(tiles):
        if i + 1 < len(tiles) and tiles[i + 1] == tiles[i]:
            value = tiles[i] * 2
            merged.append(value)
            delta += value
            i += 2
        else:
            merged.append(tiles[i])
            i += 1
    while len(merged) < GRID_SIZE:
        merged.append(0)
    return merged, delta


def slide(grid: list[list[int]], direction: str) -> tuple[list[list[int]], int, bool]:
    """Slide and merge a 4x4 grid in the given direction.

    Args:
        grid: 4x4 list of ints; 0 means empty.
        direction: One of left, right, up, down (case-sensitive).

    Returns:
        Tuple of (new_grid, delta, changed). Never mutates the argument grid.

    Raises:
        ValueError: On unknown direction, wrong grid shape, or invalid cell.
    """
    if direction not in DIRECTIONS:
        raise ValueError(f"Unknown direction {direction!r}; valid set: {', '.join(DIRECTIONS)}")
    if len(grid) != GRID_SIZE:
        raise ValueError(f"Expected {GRID_SIZE} rows, got {len(grid)}")
    for r, g_row in enumerate(grid):
        if len(g_row) != GRID_SIZE:
            raise ValueError(f"Expected row {r} length {GRID_SIZE}, got {len(g_row)}")
    new_grid = [list(g_row) for g_row in grid]
    delta = 0
    changed = False
    if direction == "left":
        for r in range(GRID_SIZE):
            merged_row, row_delta = resolve_row_left(new_grid[r])
            if merged_row != new_grid[r]:
                changed = True
            new_grid[r] = merged_row
            delta += row_delta
    elif direction == "right":
        for r in range(GRID_SIZE):
            reversed_row = new_grid[r][::-1]
            merged_row, row_delta = resolve_row_left(reversed_row)
            restored_row = merged_row[::-1]
            if restored_row != new_grid[r]:
                changed = True
            new_grid[r] = restored_row
            delta += row_delta
    elif direction == "up":
        for c in range(GRID_SIZE):
            column = [new_grid[r][c] for r in range(GRID_SIZE)]
            merged_column, col_delta = resolve_row_left(column)
            if merged_column != column:
                changed = True
            for r in range(GRID_SIZE):
                new_grid[r][c] = merged_column[r]
            delta += col_delta
    else:  # down
        for c in range(GRID_SIZE):
            column = [new_grid[r][c] for r in range(GRID_SIZE)]
            bottom_up = column[::-1]
            merged_column, col_delta = resolve_row_left(bottom_up)
            restored_column = merged_column[::-1]
            if restored_column != column:
                changed = True
            for r in range(GRID_SIZE):
                new_grid[r][c] = restored_column[r]
            delta += col_delta
    return new_grid, delta, changed

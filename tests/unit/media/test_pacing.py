"""Headless unit tests for taketurn.media.plan.PacingPolicy (AC-2)."""

from __future__ import annotations

from taketurn.media.plan import PacingPolicy


def test_pacing_long_game_schedule() -> None:
    # Arrange
    policy = PacingPolicy()
    # Act
    durations = policy.durations(62)
    # Assert
    assert len(durations) == 62
    assert durations[0] == 1500
    assert durations[-1] == 3000
    assert durations[1] == 120
    assert durations[20] == 40
    assert all(d == 40 for d in durations[21:51])
    assert durations[51] == 40
    assert durations[60] == 120
    move_durations = durations[1:-1]
    assert all(40 <= d <= 120 for d in move_durations)
    ramp = durations[1:21]
    assert all(ramp[i] >= ramp[i + 1] for i in range(len(ramp) - 1))
    tail = durations[51:61]
    assert all(tail[i] <= tail[i + 1] for i in range(len(tail) - 1))


def test_pacing_short_game_scales_proportionally() -> None:
    # Arrange
    policy = PacingPolicy()
    # Act
    durations = policy.durations(14)
    # Assert
    assert len(durations) == 14
    assert durations[0] == 1500
    assert durations[-1] == 3000
    moves = durations[1:-1]
    assert len(moves) == 12
    assert all(40 <= d <= 120 for d in moves)
    # ramp_len = max(1, round(20 * 12 / 30)) = 8; tail_len = 4
    ramp = moves[:8]
    tail = moves[8:]
    assert ramp[0] == 120
    assert ramp[-1] == 40
    assert tail[0] == 40
    assert tail[-1] == 120


def test_pacing_single_frame() -> None:
    # Arrange
    policy = PacingPolicy()
    # Act
    durations = policy.durations(1)
    # Assert
    assert durations == (1500,)


def test_pacing_two_frames() -> None:
    # Arrange
    policy = PacingPolicy()
    # Act
    durations = policy.durations(2)
    # Assert
    assert durations == (1500, 3000)


def test_pacing_empty() -> None:
    # Arrange
    policy = PacingPolicy()
    # Act
    durations = policy.durations(0)
    # Assert
    assert durations == ()


def test_pacing_defaults() -> None:
    # Arrange / Act
    policy = PacingPolicy()
    # Assert
    assert policy.start_hold_ms == 1500
    assert policy.base_ms == 120
    assert policy.fast_ms == 40
    assert policy.ramp_moves == 20
    assert policy.end_hold_ms == 3000
    assert policy.slow_tail_moves == 10

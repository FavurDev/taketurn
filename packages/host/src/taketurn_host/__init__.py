"""Runs an agent's rules against a running game, through TakeTurn. A script imports the names below. How rules work, offline:
`taketurn-host help rules`."""

from taketurn_host.script import (
    after, around, away, before, count_near, dist, do, log, nearest, rule, safest, speed, spot, still_for, toward,
)

__all__ = ["after", "around", "away", "before", "count_near", "dist", "do", "log", "nearest", "rule", "safest", "speed", "spot",
           "still_for", "toward"]
__version__ = "1.0.0"

"""Network-free primitives for validating and replaying HEXUDON game states."""

from .day import Board, DayState, ReplayError, Spot, simulate_day

REPLAY_CONTRACT_VERSION = 1

__all__ = [
    "Board",
    "DayState",
    "ReplayError",
    "REPLAY_CONTRACT_VERSION",
    "Spot",
    "simulate_day",
]

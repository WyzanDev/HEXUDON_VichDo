from __future__ import annotations

import random

import pytest

from hexudon_cli.core.day import Board, DayState, ReplayError, Spot, simulate_day
from hexudon_solver import _beam_core as offline_core
from hexudon_solver._offline_simulator import OfflineSimulationError, simulate_day as simulate_offline_day


def make_board(cells: tuple[int, ...], spots: tuple[Spot, ...] = (), *, width: int = 6,
               fuel_limit: int = 10, step_limit: int = 4) -> Board:
    return Board(len(cells) // width, width, cells, spots, fuel_limit, (step_limit,))


def state(positions: tuple[int, ...], fuels: tuple[int, ...], types: tuple[int, ...],
          step_limit: int, road_state: dict[int, str] | None = None) -> DayState:
    return DayState(1, step_limit, positions, fuels, types, road_state or {})


def test_leave_refueler_charges_fuel_after_departure():
    board = make_board((0,) * 36, width=6, step_limit=3)
    result = simulate_day(board, state((14, 14), (4, 10), (0, 1), 3), [[2, -1], [-3]])
    assert result["fuels"][0] == 9


def test_refueler_arrives_when_patrol_starts_next_move():
    cells = [0] * 36
    cells[12] = cells[14] = 1
    board = make_board(tuple(cells), width=6, step_limit=3)
    result = simulate_day(board, state((12, 14), (10, 10), (0, 1), 3, {12: "smooth", 14: "smooth"}),
                          [[2, 2], [5, -2]])
    assert result["fuels"][0] == 9


def test_empty_patrol_can_leave_as_refueler_arrives():
    cells = [0] * 36
    cells[14] = 1
    board = make_board(tuple(cells), width=6, step_limit=3)
    result = simulate_day(board, state((13, 14), (0, 10), (0, 1), 3, {14: "smooth"}),
                          [[-1, 2], [5, -2]])
    assert result["fuels"][0] == 9


def test_empty_patrol_refills_before_step_zero_command():
    board = make_board((0,) * 36, width=6, step_limit=3)
    result = simulate_day(board, state((14, 14), (0, 10), (0, 1), 3), [[2, -1], [-3]])
    assert result["fuels"][0] == 9


def test_move_without_fuel_or_refueler_fails():
    board = make_board((0,) * 36, width=6, step_limit=2)
    with pytest.raises(ReplayError) as raised:
        simulate_day(board, state((14,), (0,), (0,), 2), [[2]])
    assert raised.value.reason == "insufficient_fuel"


def test_mountain_move_from_refueler_charges_two_on_arrival():
    cells = [0] * 36
    cells[14] = 2
    board = make_board(tuple(cells), width=6, step_limit=4)
    result = simulate_day(board, state((14, 14), (3, 10), (0, 1), 4), [[2, -1], [-4]])
    assert result["fuels"][0] == 8


def _offline_inputs(board: Board, day_state: DayState):
    return (
        offline_core.Board(board.height, board.width, list(board.cells),
                           [offline_core.Spot(s.brand, s.pos, s.stocks) for s in board.spots],
                           board.fuel_limit, list(board.day_steps)),
        offline_core.DayState(day_state.day, day_state.step_limit, list(day_state.positions),
                              list(day_state.fuels), list(day_state.types), dict(day_state.road_state)),
    )


def test_offline_simulator_matches_canonical_on_random_plans():
    valid = refueled = 0
    for seed in range(200):
        rng = random.Random(seed)
        width = height = 6
        cells = [0] * (width * height)
        for pos in rng.sample(range(6, 30), 8):
            cells[pos] = rng.choice((1, 2, 3))
        positions = rng.sample(range(6, 30), 3)
        positions.append(positions[0])
        spots = tuple(Spot(i + 1, pos, rng.randint(1, 3)) for i, pos in enumerate(positions[:3]))
        cells[positions[3]] = 0
        board = make_board(tuple(cells), spots, width=width, step_limit=12)
        types = (0, 0, 0, 1)
        day_state = state(tuple(positions), tuple(rng.randint(0, 10) for _ in positions), types, 12,
                          {i: "smooth" for i, terrain in enumerate(cells) if terrain == 1})
        actions: list[list[int]] = []
        for pos in positions:
            remaining = 12
            agent_actions = []
            moved = False
            while remaining:
                terrain = cells[pos]
                move_steps = 1 if terrain == 1 else 3 if terrain == 2 else 2
                if moved or rng.random() < 0.7 or terrain == 3 or move_steps > remaining:
                    wait = rng.randint(1, min(3, remaining))
                    agent_actions.append(-wait)
                    remaining -= wait
                    continue
                row, col = divmod(pos, width)
                offsets = (((-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (0, -1))
                           if row % 2 == 0 else
                           ((-1, -1), (-1, 0), (0, 1), (1, 0), (1, -1), (0, -1)))
                directions = [d for d, (dr, dc) in enumerate(offsets)
                              if 0 <= row + dr < height and 0 <= col + dc < width]
                direction = rng.choice(directions)
                dr, dc = offsets[direction]
                target = (row + dr) * width + col + dc
                agent_actions.append(direction)
                remaining -= move_steps
                pos = target
                moved = True
            actions.append(agent_actions)
        offline_board, offline_state = _offline_inputs(board, day_state)
        try:
            canonical = simulate_day(board, day_state, actions)
        except ReplayError:
            with pytest.raises(OfflineSimulationError):
                simulate_offline_day(offline_board, offline_state, actions)
            continue
        try:
            offline = simulate_offline_day(offline_board, offline_state, actions)
        except Exception as exc:
            pytest.fail(f"offline rejected seed {seed} accepted by canonical: {exc}")
        valid += 1
        refueled += int(canonical["refuel_events"] > 0)
        assert canonical["positions"] == offline["positions"]
        assert canonical["fuels"] == offline["fuels"]
        assert canonical["servings"] == offline["servings"]
        assert canonical["brands"] == offline["day_brands"]
        assert canonical["road_stay"] == offline["road_stay"]
        assert canonical["stock_left"] == offline["stock_left"]
    assert valid >= 50
    assert refueled >= 10

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from hexudon_cli.core.day import Board, DayState, Spot, simulate_day


def test_patrol_collects_spot_underfoot_at_day_start():
    board = Board(2, 2, (0, 0, 0, 0), (Spot(7, 0, 1),), 10, (2,))
    state = DayState(1, 2, (0,), (10,), (0,), {})
    result = simulate_day(board, state, [[-2]])
    assert result["servings"] == 1
    assert result["brands"] == [7]
    assert result["visited_spots_per_agent"] == [1]

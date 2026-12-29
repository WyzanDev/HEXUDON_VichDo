"""Road stays as the BTC server counts them (hexa.game.Game.server_stays).

The rule was matched against the server's replay road_condition: each agent's
cell after every step counts, except after the first step of the day, and an
agent mid-move still sits on its source cell. Synthetic boards only.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from hexa.game import Game  # noqa: E402


def make(cells: list[int], width: int, busy: float = 2, jammed: float = 4) -> Game:
    return Game(height=len(cells) // width, width=width, cells=cells, spots=[], agents=[0],
                day_steps=[8], day_seconds=[30.0], fuel_limit=10, players=1, busy=busy, jammed=jammed)


def test_first_step_is_not_counted():
    g = make([1, 1, 0, 0], 4)
    # smooth road moves take 1 step: after step 1 on cell 1 (skipped), then cell 2 (plain)
    assert g.server_stays([0], [[2, 2, -2]], {0: 0, 1: 0}, 4) == {}


def test_mid_move_counts_source_cell():
    g = make([1, 1, 0, 0], 4)
    # jammed road: 4 steps on cell 0, arrival on cell 1 after step 4
    stays = g.server_stays([0], [[2, -2]], {0: 2, 1: 0}, 6)
    assert stays == {0: 2, 1: 3}


def test_waiting_on_road_counts_every_step_but_first():
    g = make([0, 1, 0, 0], 4)
    stays = g.server_stays([1], [[-5]], {1: 0}, 5)
    assert stays == {1: 4}


def test_status_thresholds():
    g = make([1, 1, 1, 0], 4, busy=2, jammed=4)
    st = g.statuses_from_stays({0: 1, 1: 2, 2: 3}, {2: 1})
    assert st == {0: 0, 1: 1, 2: 2}

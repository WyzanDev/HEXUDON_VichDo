"""The single-source gate in research_v3.plan_day.

A board is single-source when every stocked brand has exactly one stocked spot.
`single_source_skips_short_routes` and the cover handoff only act on such boards.
"""
import pytest

from hexudon.core.models import Board, Spot
from hexudon.solvers.research_v3 import plan_day

SKIPPED = {'status': 'skipped on a single-source board'}
POSITIONS = [4, 7, 9, 12, 16, 19]
# Small budgets with the expensive steps turned off, so each call is quick.
CHEAP = {'coverage_seeds': 3, 'alns_iterations': 8, 'coverage_beam_width': 16,
         'coverage_beam_branches': 8, 'local_candidates': 4, 'rescue_candidates': 8,
         'exchange_candidates': 4, 'exchange_rounds': 1, 'polish_rounds': 1,
         'swap_star_candidates': 8, 'route_master': False, 'prefix_points': 4,
         'solo_columns': 0, 'base_restarts': 0, 'final_restarts': 0,
         'patrol_beam_rounds': 0, 'patrol_local_iterations': 0, 'exact_route_steps': 0,
         'handoff_candidates': 0}
SHORT = {**CHEAP, 'short_route_steps': 24, 'short_route_work': 20_000}


def make_board(brands, day_steps=(24,)):
    spots = {p: Spot(p, brand, 2) for p, brand in zip(POSITIONS, brands)}
    # Plenty of fuel so no polish guard applies.
    return Board(6, 4, [0] * 24, spots, [0, 5, 23], 100, list(day_steps), 3, 5)


def single_source_board(day_steps=(24,)):
    return make_board(range(len(POSITIONS)), day_steps)


def shared_source_board(day_steps=(24,)):
    # Brand 0 is stocked at two spots (and brand 1 too).
    return make_board([0, 1, 2, 3, 0, 1], day_steps)


def run(board, search, *, day=None):
    agents = board.initial_agents([1, 0, 0])
    return plan_day(board, agents, {}, board.day_steps[day or 0], seed=7, search=search, day=day)


def test_boards_have_the_intended_source_shape():
    assert len({spot.brand for spot in single_source_board().spots.values()}) == len(POSITIONS)
    brands = [spot.brand for spot in shared_source_board().spots.values()]
    assert max(brands.count(brand) for brand in brands) == 2


def test_non_bool_option_is_rejected():
    with pytest.raises(ValueError):
        run(single_source_board(), {**CHEAP, 'single_source_skips_short_routes': 1})


def test_single_source_board_skips_short_routes_only_when_enabled():
    board = single_source_board()
    skipped = run(board, {**SHORT, 'single_source_skips_short_routes': True})
    assert skipped.diagnostics['short_routes'] == SKIPPED
    kept = run(board, {**SHORT, 'single_source_skips_short_routes': False})
    assert kept.diagnostics['short_routes']['status'] != SKIPPED['status']


def test_option_has_no_effect_on_shared_source_board():
    board = shared_source_board()
    enabled = run(board, {**SHORT, 'single_source_skips_short_routes': True})
    disabled = run(board, {**SHORT, 'single_source_skips_short_routes': False})
    assert enabled.diagnostics['short_routes']['status'] != SKIPPED['status']
    assert enabled.diagnostics['short_routes'] == disabled.diagnostics['short_routes']
    assert enabled.actions == disabled.actions


def test_cover_handoff_is_disabled_on_shared_source_board():
    board = shared_source_board(day_steps=(24, 24))
    handoff = run(board, {**CHEAP, 'cover_handoff_steps': 200}, day=0)
    plain = run(board, {**CHEAP, 'cover_handoff_steps': 0}, day=0)
    assert handoff.diagnostics['cover_handoff'] == {'status': 'disabled'}
    assert handoff.actions == plain.actions

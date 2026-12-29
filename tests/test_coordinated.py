from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from hexudon.solvers.coordinated import coverage_beam, exchange_neighborhood, plan_day
from hexudon.solvers.greedy import plan_day as greedy_day
from hexudon.solvers.hybrid import Decoder
from hexudon.core.models import Board, Spot
from hexudon.core.simulator import simulate_day
from hexudon.app.api import Settings
from hexudon.solvers.planning import plan, day_seed, configure_record


SEARCH = {'coverage_seeds': 3, 'alns_iterations': 8, 'coverage_beam_width': 16,
          'coverage_beam_branches': 8, 'local_candidates': 4, 'rescue_candidates': 8,
          'exchange_candidates': 4, 'exchange_rounds': 1}


def test_joint_coverage_assignment_finds_four_brands_in_short_day():
    board = Board(5, 3, [0] * 15,
                  {p: Spot(p, i, 1) for i, p in enumerate([1, 6, 8, 13])},
                  [0, 4, 14], 50, [8], 3, 5)
    agents = board.initial_agents([1, 0, 0])
    decoder = Decoder(board, agents, {}, 8, set(), .25)
    candidates = coverage_beam(decoder, 32, 16)
    assert candidates
    plans = [decoder.decode(goals, fill=True).plan for goals in candidates]
    assert max(len(p.result.brands) for p in plans) == 4


def test_search_is_reproducible_and_does_not_mutate_input():
    board = Board(6, 4, [0] * 24,
                  {p: Spot(p, p % 3, 2) for p in [4, 7, 9, 12, 16, 19]},
                  [0, 5, 23], 8, [24], 3, 5)
    agents = board.initial_agents([1, 0, 0])
    original = deepcopy(agents)
    first = plan_day(board, agents, {}, 24, seed=123, search=SEARCH)
    second = plan_day(board, agents, {}, 24, seed=123, search=SEARCH)
    assert first.actions == second.actions
    assert first.diagnostics == second.diagnostics
    assert agents == original
    assert first.diagnostics['future_day_rollouts'] == 0
    assert first.diagnostics['learned_model'] is False
    validated = simulate_day(board, agents, {}, first.actions, 24)
    assert validated == first.result
    base = greedy_day(board, agents, {}, 24)
    assert (len(first.result.brands), first.result.servings) >= (len(base.result.brands), base.result.servings)


def test_unreachable_brand_does_not_drop_valid_fallback():
    # Left and right components are separated by an impassable column.
    cells = [0, 3, 0, 0, 3, 0]
    board = Board(3, 2, cells, {0: Spot(0, 0, 1), 2: Spot(2, 1, 1)},
                  [0, 3], 10, [8], 3, 5)
    agents = board.initial_agents([1, 0])
    result = plan_day(board, agents, {}, 8, seed=1, search=SEARCH)
    assert result.result.brands == {0}
    assert simulate_day(board, agents, {}, result.actions, 8) == result.result


def test_joint_exchange_reassigns_badly_allocated_visits():
    board = Board(8, 1, [0] * 8, {1: Spot(1, 0, 1), 6: Spot(6, 1, 1)},
                  [3, 0, 7], 30, [20], 3, 5)
    decoder = Decoder(board, board.initial_agents([1, 0, 0]), {}, 20, set(), .25)
    candidates = exchange_neighborhood(decoder, ((), (6,), (1,)), 8)
    assert ((), (1,), (6,)) in candidates
    assert exchange_neighborhood(decoder, ((), (6,), (1,)), 0) == []


@pytest.mark.parametrize('search', [{'alns_iterations': -1}, {'coverage_seeds': True},
                                    {'destroy_fraction': 0}])
def test_invalid_search_budget_is_rejected(search):
    board = Board(2, 1, [0, 0], {}, [0, 1], 10, [4], 3, 5)
    with pytest.raises(ValueError):
        plan_day(board, board.initial_agents([1, 0]), {}, 4, search=search)


def test_separate_config_resolves_token_and_output_to_project_root():
    root = Path(__file__).resolve().parents[1]
    settings = Settings.load(str(root / 'configs/coordinated-v2.json'))
    assert settings.solver == 'coordinated'
    assert settings.seed == 20261108
    assert settings.token_file.resolve() == root / 'secrets/token.txt'
    assert settings.output_dir.resolve() == root / 'runs'


def test_dispatch_uses_day_seed_and_records_the_new_version():
    board = Board(4, 2, [0] * 8, {2: Spot(2, 0, 1), 5: Spot(5, 1, 1)},
                  [0, 7], 10, [10], 3, 5)
    settings = SimpleNamespace(solver='coordinated', seed=20261108, game_id='unit',
                               planner={'refuel_threshold': .25, 'search': SEARCH})
    result = plan(settings, board, board.initial_agents([1, 0]), {}, 10,
                  day=0, collected_brands=set())
    assert result.diagnostics['seed'] == day_seed(20261108, board, 0)
    store = SimpleNamespace(data={}, board=board)
    configure_record(store, settings)
    assert store.data['solver'] == 'coordinated-v2'

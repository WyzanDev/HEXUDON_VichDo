"""Exercise structural gating through the normal portfolio plan_day entry."""
import json
from pathlib import Path

import pytest

from hexudon import independent_columns, research_v3
from hexudon.api import Settings
from hexudon.hybrid import HybridPlan
from hexudon.models import Agent, Board, Kind, Spot
from hexudon.simulator import simulate_day


@pytest.mark.parametrize('players,stocks,scope,iterations,combinations,enabled', [
    (1, (2, 2), 'single-team-multisource', 90, 8, True),
    (1, (2, 0), 'single-team-multisource', 90, 8, False),
    (1, (0, 0), 'single-team-multisource', 90, 8, False),
    (2, (2, 2), 'single-team-multisource', 90, 8, False),
    (2, (2, 0), 'single-team-multisource', 90, 8, False),
    (1, (2, 2), 'single-team-multisource', 0, 8, False),
    (1, (2, 2), 'single-team-multisource', 90, 0, False),
    (2, (2, 0), None, 90, 8, True),  # Omitted scope retains legacy callers.
    (2, (2, 0), 'all', 90, 8, True),
    (1, (2, 2), None, 0, 8, False),
])
def test_normal_entry_scopes_candidates(monkeypatch, players, stocks, scope,
                                        iterations, combinations, enabled):
    board = Board(4, 1, [0] * 4,
                  {1: Spot(1, 7, stocks[0]), 3: Spot(3, 7, stocks[1])},
                  [0], 20, [6], 10, 20, players=players)
    agents = [Agent(Kind.PATROL, 0, 20)]
    base = HybridPlan([[]], simulate_day(board, agents, {}, [[]], 6), [])
    candidate = HybridPlan([[2]], simulate_day(board, agents, {}, [[2]], 6), [])
    monkeypatch.setattr(research_v3, 'coordinated_day', lambda *a, **kw: base)
    calls, published, downstream = [], [], []

    def refine(*args, **kwargs):
        calls.append((args, kwargs))
        return candidate, [candidate], {'status': 'test candidate'}

    def choose(board, agents, roads, steps, best, plans, decoder, **kwargs):
        downstream.extend(plans)
        return best, {'calls': 0, 'status': 'test handoff'}, None

    monkeypatch.setattr(independent_columns, 'refine', refine)
    from hexudon import handoff
    monkeypatch.setattr(handoff, 'choose', choose)
    search = dict(prefix_points=0, polish_rounds=0, route_master=False,
                  handoff_candidates=1, independent_columns_iterations=iterations,
                  independent_columns_combinations=combinations,
                  independent_columns_brand_priority='coverage')
    if scope is not None:
        search['independent_columns_scope'] = scope
    result = research_v3.plan_day(
        board, agents, {}, 6, search=search, day=0, seed=123,
        checkpoint=lambda plan, stage: published.append((plan, stage)))
    diagnostic = result.diagnostics['independent_columns']
    assert bool(calls) == enabled
    assert any(p is candidate for p in downstream) == enabled
    assert any(stage == 'independent_columns' for _, stage in published) == enabled
    assert any(stage == 'before_independent_columns' for _, stage in published) == enabled
    assert result.actions == (candidate.actions if enabled else base.actions)
    if enabled:
        assert calls[0][1] == dict(seed=123, history=None, next_steps=0,
                                  iterations=iterations, combinations=combinations, toll=3,
                                  brand_priority='coverage', fuel_profiles=False)
        assert diagnostic['status'] == 'test candidate'
        assert diagnostic['elapsed_seconds'] >= 0
    elif iterations and combinations:
        assert diagnostic == {
            'status': 'skipped by structural scope', 'scope': scope, 'players': players,
            'multisource': all(stock > 0 for stock in stocks),
            'reason': 'requires one team and multiple stocked locations for some brand'}
    else:
        assert diagnostic == {'status': 'disabled'}


@pytest.mark.parametrize('value', ['', 'single-team', 'multisource', None, 1, True, [], {}])
def test_invalid_scope_rejected_before_planning(monkeypatch, value):
    monkeypatch.setattr(research_v3, 'coordinated_day',
                        lambda *a, **kw: pytest.fail('invalid scope reached planner'))
    with pytest.raises(ValueError, match='independent_columns_scope'):
        research_v3.plan_day(None, [], {}, 6, search={'independent_columns_scope': value})


def test_stage5_config_is_stage4_plus_scoped_h():
    configs = Path(__file__).resolve().parents[1] / 'configs'
    base = json.loads((configs / 'portfolio-stage4-single-source.json').read_text())
    variant = json.loads((configs / 'portfolio-stage5-scoped-h.json').read_text())
    search = variant['planner']['search']
    added = {k: search.pop(k) for k in list(search) if k.startswith('independent_columns_')}
    assert added['independent_columns_scope'] == 'single-team-multisource'
    variant.pop('run_name'), base.pop('run_name')
    assert variant == base
    assert research_v3.DEFAULT_SEARCH['independent_columns_scope'] == 'all'
    settings = Settings.load(str(configs / 'portfolio-stage5-scoped-h.json'))
    assert settings.planner['search']['independent_columns_scope'] == 'single-team-multisource'

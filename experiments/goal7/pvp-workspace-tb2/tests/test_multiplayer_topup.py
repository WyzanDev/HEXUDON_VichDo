"""Small fleet replays for the isolated multiplayer tanker handoff."""
from __future__ import annotations

import subprocess

import pytest

from hexudon import multiplayer_topup as topup
from hexudon.hybrid import HybridPlan
from hexudon.models import Agent, Board, Kind, Spot, Terrain
from hexudon.simulator import InvalidPlan, simulate_day


def setup(*, fuel=1, players=2, steps=4):
    board = Board(4, 1, [Terrain.PLAIN] * 4, {2: Spot(2, 7, 2)}, [],
                  10, [steps, 10], 50, 100, players)
    agents = [Agent(Kind.REFUEL, 0), Agent(Kind.PATROL, 1, fuel)]
    actions = [[], [2]]
    incumbent = HybridPlan(actions, simulate_day(board, agents, {}, actions, steps), [])
    return board, agents, incumbent


def test_real_native_preserves_patrol_path_and_score_and_increases_fuel():
    board, agents, incumbent = setup()
    best, diag = topup.refine(board, agents, {}, 4, incumbent, next_steps=5)
    assert best is not incumbent
    assert best.actions[1] == incumbent.actions[1]
    old = simulate_day(board, agents, {}, incumbent.actions, 4, capture=True)
    new = simulate_day(board, agents, {}, best.actions, 4, capture=True)
    assert [f['agents'][1]['cell'] for f in old.frames] == [
        f['agents'][1]['cell'] for f in new.frames]
    assert (new.brands, new.servings) == (old.brands, old.servings) == ({7}, 1)
    assert diag['mode'] == 'multiplayer_tanker_topup'
    assert diag['before'] == 0 and diag['after'] == 6
    assert diag['target_fuel'] == 10 and diag['acceptance_fuel_cap'] == 6
    assert diag['patrol_fuel_delta'] == [10]
    assert diag['tanker_endpoint_before'] == 0
    assert diag['tanker_endpoint_after'] == 2 and diag['tanker_endpoint_changed']
    assert diag['selected'] and not diag['certified']
    assert best.rendezvous and best.result.frames == []
    assert incumbent.actions == [[], [2]] and incumbent.result.agents[1].fuel == 0


def test_one_schedule_uses_full_target_and_only_current_road_penalties(monkeypatch):
    board, agents, incumbent = setup()
    seen = []

    class Scheduler:
        def __init__(self, b, roads, steps, penalties):
            seen.append((b, roads, steps, penalties))

        def plan(self, fleet, actions, **kwargs):
            seen.append(kwargs)
            return [[2, 2], actions[1]]

    monkeypatch.setattr(topup, 'TankerScheduler', Scheduler)
    best, diag = topup.refine(board, agents, {0: 2}, 4, incumbent, next_steps=5)
    assert best is not incumbent and diag['selected']
    assert seen == [(board, {0: 2}, 4, {0: 1}),
                    {'target_fuel': 10, 'fuel_weight': 5, 'validate': False}]


def test_individual_fuel_loss_is_reported_when_fleet_sum_improves(monkeypatch):
    board, _, _ = setup(steps=6)
    agents = [Agent(Kind.REFUEL, 0), Agent(Kind.PATROL, 1, 3), Agent(Kind.PATROL, 3, 0)]
    actions = [[], [5], []]
    incumbent = HybridPlan(actions, simulate_day(board, agents, {}, actions, 6), [])
    monkeypatch.setattr(topup.TankerScheduler, 'plan',
                        lambda *args, **kwargs: [[2, 2, 2], [5], []])
    best, diag = topup.refine(board, agents, {}, 6, incumbent, next_steps=10)
    assert best is not incumbent
    assert diag['patrol_indices'] == [1, 2]
    assert diag['patrol_fuel_before'] == [10, 0]
    assert diag['patrol_fuel_after'] == [2, 10]
    assert diag['patrol_fuel_delta'] == [-8, 10]
    assert (diag['before'], diag['after']) == (10, 12)


def test_clipped_fuel_tie_keeps_incumbent_despite_raw_gain(monkeypatch):
    board, agents, incumbent = setup(fuel=3)
    monkeypatch.setattr(topup.TankerScheduler, 'plan',
                        lambda *args, **kwargs: [[2, 2], [2]])
    best, diag = topup.refine(board, agents, {}, 4, incumbent, next_steps=1)
    assert best is incumbent and not diag['selected']
    assert diag['patrol_fuel_delta'] == [8]
    assert diag['before'] == diag['after'] == 1


@pytest.mark.parametrize('actions,status', [
    (None, 'no alternate schedule'),
    ([[], [2]], 'no alternate schedule'),
    ([[5], [2]], 'alternate failed fleet replay'),
    ([[2, 2], []], 'alternate changed fixed commands'),
    ([[2, 2]], 'alternate changed fixed commands'),
])
def test_bad_or_unchanged_schedule_keeps_same_object(monkeypatch, actions, status):
    board, agents, incumbent = setup()
    monkeypatch.setattr(topup.TankerScheduler, 'plan', lambda *args, **kwargs: actions)
    best, diag = topup.refine(board, agents, {}, 4, incumbent, next_steps=10)
    assert best is incumbent and diag['status'] == status and not diag['selected']


@pytest.mark.parametrize('error', [subprocess.TimeoutExpired('native', 5),
                                   subprocess.CalledProcessError(2, 'native'),
                                   OSError('missing native'), ValueError('bad native output'),
                                   InvalidPlan('invalid timeline')])
def test_schedule_failures_keep_same_object(monkeypatch, error):
    board, agents, incumbent = setup()

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(topup.TankerScheduler, 'plan', fail)
    best, diag = topup.refine(board, agents, {}, 4, incumbent, next_steps=10)
    assert best is incumbent and not diag['selected']
    assert diag['status'] == ('native timeout' if isinstance(error, subprocess.TimeoutExpired)
                              else 'schedule unavailable or invalid')


@pytest.mark.parametrize('case', ['single_player', 'last_day', 'zero_time',
                                 'no_tanker', 'two_tankers', 'no_patrol', 'seven_patrols'])
def test_unsupported_gates_do_not_invoke_scheduler(monkeypatch, case):
    board, agents, incumbent = setup(players=1 if case == 'single_player' else 2)
    next_steps = 0 if case == 'last_day' else 10
    steps = 0 if case == 'zero_time' else 4
    if case == 'no_tanker':
        agents = agents[1:]
    elif case == 'two_tankers':
        agents.append(Agent(Kind.REFUEL, 3))
    elif case == 'no_patrol':
        agents = agents[:1]
    elif case == 'seven_patrols':
        agents += [Agent(Kind.PATROL, 3, 0)] * 6
    monkeypatch.setattr(topup, 'TankerScheduler',
                        lambda *args, **kwargs: pytest.fail('unsupported native call'))
    best, diag = topup.refine(board, agents, {}, steps, incumbent, next_steps=next_steps)
    assert best is incumbent and diag['status'] == 'unsupported'


def test_exact_brand_identity_and_servings_are_protected(monkeypatch):
    board, agents, incumbent = setup()
    monkeypatch.setattr(topup.TankerScheduler, 'plan',
                        lambda *args, **kwargs: [[2, 2], [2]])
    # An inconsistent incumbent score must never be silently replaced, even
    # when its brand count matches the candidate's count.
    incumbent.result.brands = {8}
    best, diag = topup.refine(board, agents, {}, 4, incumbent, next_steps=10)
    assert best is incumbent and diag['status'] == 'alternate changed current score'
    incumbent.result.brands = {7}
    incumbent.result.servings = 2
    best, diag = topup.refine(board, agents, {}, 4, incumbent, next_steps=10)
    assert best is incumbent and diag['status'] == 'alternate changed current score'

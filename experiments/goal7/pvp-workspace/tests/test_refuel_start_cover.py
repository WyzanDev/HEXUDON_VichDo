"""Small real-board checks for the isolated origin-refuel research helper."""
from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from hexudon import refuel_start_cover as cover
from hexudon.hybrid import CachedRouter, Decoder, HybridPlan
from hexudon.models import Agent, Board, Kind, Spot, Terrain
from hexudon.simulator import simulate_day


def board(width=3, spots=None, fuel=4, steps=4, cells=None):
    return Board(width, 1, cells or [Terrain.PLAIN] * width,
                 spots or {2: Spot(2, 7, 2)}, [], fuel, [steps], 50, 100)


def setup(b, agents, steps, actions=None, brands=()):
    actions = actions or [[] for _ in agents]
    incumbent = HybridPlan(actions, simulate_day(b, agents, {}, actions, steps), [])
    return incumbent, Decoder(b, agents, {}, steps, brands, .25)


def native_output(routes, mode=0):
    return '\n'.join(['3 1 3 2 1'] * len(routes) + ['1 4 1', f'{mode} 0 0', *routes]) + '\n'


def stub_native(monkeypatch, output):
    seen = {}

    def run(args, **kwargs):
        seen.update(kwargs)
        return SimpleNamespace(stdout=output)

    monkeypatch.setattr(cover.subprocess, 'run', run)
    monkeypatch.setattr(cover, 'ensure_native', lambda: '/unused/native')
    return seen


def test_real_native_waits_for_refuel_before_first_departure():
    b = board()
    agents = [Agent(Kind.REFUEL, 0), Agent(Kind.PATROL, 1, 0)]
    incumbent, decoder = setup(b, agents, 4)
    best, diag = cover.refine(b, agents, {}, 4, incumbent, decoder)
    assert best is not incumbent
    assert best.actions == [[2], [-2, 2]]
    replay = simulate_day(b, agents, {}, best.actions, 4, capture=True)
    assert replay.brands == {7}
    # The tanker actually arrives at step 2, filling the waiting patrol before
    # it begins its fuel-consuming departure at step 2.
    assert replay.frames[1]['agents'][1]['cell'] == 1
    assert replay.frames[1]['agents'][1]['fuel'] == 0
    assert replay.frames[2]['agents'][0]['cell'] == 1
    assert replay.frames[2]['agents'][1]['fuel'] == b.fuel_limit
    assert diag['modes'] == [[(2, 4, 1)]]
    assert diag['accepted'] == 1 and diag['replayed'] == 1
    assert diag['certified'] is False and diag['estimate_only'] is True


def test_real_native_waiting_reduces_route_time_capacity():
    b = board(steps=3)
    agents = [Agent(Kind.REFUEL, 0), Agent(Kind.PATROL, 1, 0)]
    incumbent, decoder = setup(b, agents, 3)
    best, diag = cover.refine(b, agents, {}, 3, incumbent, decoder)
    assert best is incumbent
    assert diag['fleets'] == 0  # A two-step pickup no longer fits after arrival at 2.
    assert diag['replayed'] == 0


def test_native_mode_id_binds_delays_and_tanker_trajectory(monkeypatch):
    b = board(5, {1: Spot(1, 7, 2), 4: Spot(4, 8, 2)}, steps=8)
    agents = [Agent(Kind.REFUEL, 0), Agent(Kind.PATROL, 1, 0), Agent(Kind.PATROL, 3, 0)]
    incumbent, decoder = setup(b, agents, 8)
    seen = stub_native(monkeypatch, native_output(['0 0 0', '2 1 1 1'], mode=1))
    best, diag = cover.refine(b, agents, {}, 8, incumbent, decoder)
    assert best is not incumbent
    assert diag['chosen_mode'] == 1 and diag['chosen_order'] == [2]
    assert best.actions == [[2, 2, 2], [], [-6, 2]]
    assert best.result.brands == {7, 8}
    assert seen['timeout'] <= 5
    assert '0 0 1 6 4 1' in seen['input'].splitlines()


@pytest.mark.parametrize('route,mode', [('2 1 1 0', 99), ('4 1 1 0', 0),
                                        ('2 1 1 9', 0), ('2 5 1 0', 0)])
def test_rejects_bad_mode_or_resource_output(monkeypatch, route, mode):
    b = board()
    agents = [Agent(Kind.REFUEL, 0), Agent(Kind.PATROL, 1, 0)]
    incumbent, decoder = setup(b, agents, 4)
    stub_native(monkeypatch, native_output([route], mode=mode))
    best, diag = cover.refine(b, agents, {}, 4, incumbent, decoder)
    assert best is incumbent
    assert diag['status'] == 'native unavailable or invalid output'
    assert diag['replayed'] == 0


@pytest.mark.parametrize('prior,accepted', [({10, 20, 30, 40}, True), ({30, 40}, False)])
def test_official_type_counts_allow_identity_swaps_but_protect_tc1(monkeypatch, prior, accepted):
    b = board(9, {2: Spot(2, 10, 2), 4: Spot(4, 20, 2),
                  6: Spot(6, 30, 2), 8: Spot(8, 40, 2)}, fuel=6, steps=10)
    agents = [Agent(Kind.REFUEL, 0), Agent(Kind.PATROL, 1, 0), Agent(Kind.PATROL, 3, 6)]
    incumbent, decoder = setup(b, agents, 10, [[], [], [5, 2, 2]], brands=prior)
    assert incumbent.result.brands == {10, 20}
    stub_native(monkeypatch, native_output(['0 0 0', '10 5 3 1 2 3']))
    best, diag = cover.refine(b, agents, {}, 10, incumbent, decoder)
    candidate_actions = [[2], [-2], [2, 2, 2, 2, 2]]
    candidate = HybridPlan(candidate_actions, simulate_day(b, agents, {}, candidate_actions, 10), [])
    assert candidate.result.brands == {20, 30, 40}
    assert len(candidate.result.brands) > len(incumbent.result.brands)
    assert not incumbent.result.brands <= candidate.result.brands
    assert (decoder.key(candidate) > decoder.key(incumbent)) is accepted
    assert diag['replayed'] == 1
    if accepted:
        # With every type already collected, TC1 ties and the daily count wins.
        assert best is not incumbent and best.result.brands == {20, 30, 40}
        assert diag['accepted'] == 1 and diag['types_gain'] == 1
    else:
        # The same daily gain loses brand 10 from the match-wide union.
        assert len(prior | candidate.result.brands) < len(prior | incumbent.result.brands)
        assert best is incumbent and diag['accepted'] == 0


def test_shared_stock_is_decided_by_replay_not_independence(monkeypatch):
    b = board(3, {1: Spot(1, 7, 1), 2: Spot(2, 8, 1)}, steps=4)
    agents = [Agent(Kind.REFUEL, 0), Agent(Kind.PATROL, 1, 0), Agent(Kind.PATROL, 1, 0)]
    incumbent, decoder = setup(b, agents, 4)
    stub_native(monkeypatch, native_output(['2 1 1 1', '0 0 0']))
    best, diag = cover.refine(b, agents, {}, 4, incumbent, decoder)
    assert best is not incumbent and best.result.brands == {7, 8}
    assert best.result.servings == 2  # Stock 1 is shared by the two patrols.
    assert not diag['certified']


def test_colocated_and_zero_time_arrivals():
    b = board()
    agents = [Agent(Kind.REFUEL, 1), Agent(Kind.PATROL, 1, 0), Agent(Kind.PATROL, 1, 0)]
    modes = cover._modes(b, agents, [1, 2], 0, CachedRouter(b, {}), 4, {1: 0, 2: 0}, 8)
    assert modes[0]['resources'] == ((0, 4, 1), (0, 0, 1))
    assert modes[2]['resources'] == ((0, 4, 1), (0, 4, 1))
    assert all(mode['tanker'] == [] for mode in modes)
    # The public helper sees the real initial refill and needs no extra modes.
    incumbent, decoder = setup(b, agents, 4)
    best, diag = cover.refine(b, agents, {}, 4, incumbent, decoder)
    assert best is incumbent and diag['status'] == 'no fuel deficits'


def test_order_cap_lowest_fuel_and_unreachable_origins():
    b = board(8)
    agents = [Agent(Kind.REFUEL, 0)] + [Agent(Kind.PATROL, i, f)
              for i, f in [(1, 3), (2, 1), (3, 0), (4, 2)]]
    have = {i: agent.fuel for i, agent in enumerate(agents) if i}
    modes = cover._modes(b, agents, [1, 2, 3, 4], 0, CachedRouter(b, {}), 50, have, 8)
    assert len(modes) == 8
    assert [mode['order'] for mode in modes[:3]] == [(3,), (2,), (4,)]
    assert all(1 not in mode['order'] for mode in modes)
    blocked = board(3, cells=[Terrain.PLAIN, Terrain.POND, Terrain.PLAIN])
    assert not cover._modes(blocked, [Agent(Kind.REFUEL, 0), Agent(Kind.PATROL, 2, 0)],
                            [1], 0, CachedRouter(blocked, {}), 20, {1: 0}, 8)


@pytest.mark.parametrize('case', ['no_time', 'no_deficits', 'already_covered', 'too_many_spots'])
def test_early_returns_keep_identical_incumbent(monkeypatch, case):
    b = board(60 if case == 'too_many_spots' else 3)
    if case == 'too_many_spots':
        b.spots = {p: Spot(p, p, 2) for p in range(2, 60)}
    agents = [Agent(Kind.REFUEL, 0), Agent(Kind.PATROL, 1, 4 if case == 'no_deficits' else 0)]
    incumbent, decoder = setup(b, agents, 4)
    if case == 'already_covered':
        incumbent.result.brands = {7}
    monkeypatch.setattr(cover, 'ensure_native', lambda: pytest.fail('must not invoke native'))
    best, _ = cover.refine(b, agents, {}, 0 if case == 'no_time' else 4, incumbent, decoder)
    assert best is incumbent


def test_timeout_keeps_incumbent(monkeypatch):
    b = board()
    agents = [Agent(Kind.REFUEL, 0), Agent(Kind.PATROL, 1, 0)]
    incumbent, decoder = setup(b, agents, 4)
    monkeypatch.setattr(cover, 'ensure_native', lambda: '/unused/native')

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs['timeout'])

    monkeypatch.setattr(cover.subprocess, 'run', timeout)
    best, diag = cover.refine(b, agents, {}, 4, incumbent, decoder)
    assert best is incumbent and diag['status'] == 'native timeout'


def test_current_roads_override_a_stale_decoder_router():
    b = board(4, {3: Spot(3, 7, 2)}, steps=8,
              cells=[Terrain.PLAIN, Terrain.ROAD, Terrain.PLAIN, Terrain.PLAIN])
    agents = [Agent(Kind.REFUEL, 0), Agent(Kind.PATROL, 2, 0)]
    incumbent, decoder = setup(b, agents, 8)
    # decoder.router was constructed on empty roads; this cell is now jammed.
    roads = {1: 2}
    best, diag = cover.refine(b, agents, roads, 8, incumbent, decoder)
    assert best is not incumbent
    assert best.actions == [[2, 2], [-6, 2]]
    assert diag['modes'] == [[(6, 4, 1)]]
    assert simulate_day(b, agents, roads, best.actions, 8).brands == {7}


def test_two_selected_patrols_wait_for_their_own_arrivals(monkeypatch):
    b = board(5, {2: Spot(2, 7, 2), 4: Spot(4, 8, 2)}, steps=8)
    agents = [Agent(Kind.REFUEL, 0), Agent(Kind.PATROL, 1, 0), Agent(Kind.PATROL, 3, 0)]
    incumbent, decoder = setup(b, agents, 8)
    # Two singleton modes precede the ordered pair (patrol 1, patrol 2).
    stub_native(monkeypatch, native_output(['2 1 1 0', '2 1 1 1'], mode=2))
    best, diag = cover.refine(b, agents, {}, 8, incumbent, decoder)
    assert best is not incumbent
    assert diag['chosen_order'] == [1, 2]
    assert best.actions == [[2, 2, 2], [-2, 2], [-6, 2]]
    replay = simulate_day(b, agents, {}, best.actions, 8, capture=True)
    assert replay.frames[2]['agents'][1]['fuel'] == b.fuel_limit
    assert replay.frames[6]['agents'][2]['fuel'] == b.fuel_limit
    assert replay.brands == {7, 8}

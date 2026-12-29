"""Shared loaders and an instrumented day replay for the goal7 live-vs-offline diagnosis.

Nothing here plans anything: it rebuilds day-start states of two saved plans per Practice map
  live     runs/<game>/eval-20261114-default  (Stage 3 Exact config, seed 20261108)
  offline  the best whole-match plan listed in artifacts/goal3/summary.json
and replays them with hexudon.core.simulator.simulate_day, chaining positions, fuel and own-team traffic.
"""
from __future__ import annotations

from collections import Counter
import heapq
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from hexudon.core.models import Agent, Board, Kind, Terrain, road_statuses  # noqa: E402
from hexudon.core.simulator import next_roads, simulate_day  # noqa: E402

OUT = ROOT / 'artifacts/goal7'
MAPS = ['Q01', 'Q03', 'Q04', 'Q06', 'Q07', 'Q08', 'Q09', 'Q10']
GAMES = json.loads((ROOT / 'configs/games.json').read_text())['practice']
LIVE_TOTALS = {'Q01': 624, 'Q03': 685, 'Q04': 655, 'Q06': 778, 'Q07': 852, 'Q08': 706, 'Q09': 732, 'Q10': 727}
LIVE_RUN = 'eval-20261114-default'


def fixture(q):
    return json.loads((ROOT / 'benchmarks/comparison-v1/inputs' / f'{GAMES[q]}.json').read_text())


def load_offline(q):
    """Chain the best saved offline plan from the fixture. Returns (board, days, saved_score)."""
    summary = json.loads((ROOT / 'artifacts/goal3/summary.json').read_text())
    best = summary['rows'][q]['best']
    plan = json.loads(Path(best['path']).read_text())
    board = Board.from_json(fixture(q))
    agents = board.initial_agents(plan['roles'])
    history, days = [], []
    for row in plan['rows']:
        day = row['day']
        roads, steps = next_roads(board, history), board.day_steps[day]
        result = simulate_day(board, agents, roads, row['actions'], steps)
        days.append({'day': day, 'steps': steps, 'agents': [a.copy() for a in agents], 'roads': roads,
                     'actions': row['actions'], 'servings': result.servings, 'brands': sorted(result.brands),
                     'saved_parts': row['daily_parts'], 'saved_brands': row['daily_brands']})
        agents = result.agents
        history.append(result.traffic)
    return board, days, tuple(best['score']), best['path']


def load_live(q):
    """Read the live run day by day; also re-chain it to prove the saved observations are consistent."""
    run = ROOT / 'runs' / GAMES[q] / LIVE_RUN
    data = json.loads((run / 'result.json').read_text())
    board = Board.from_json(data['config'])
    if data['config'] != fixture(q):
        raise SystemExit(f'{q}: live run config differs from the comparison-v1 fixture')
    chained = board.initial_agents(data['agent_types'])
    history, days = [], []
    for row in data['rows']:
        day = row['day']
        folder = run / row['directory']
        observation = json.loads((folder / 'observation.json').read_text())
        actions = json.loads((folder / 'plan.json').read_text())['actions']
        agents = [Agent.from_json(a) for a in observation['agents']]
        roads, steps = road_statuses(observation), board.day_steps[day]
        if [(a.kind, a.pos, a.fuel) for a in agents] != [(a.kind, a.pos, a.fuel) for a in chained]:
            raise SystemExit(f'{q} day {day}: saved observation agents differ from the chained replay')
        if roads != next_roads(board, history):
            raise SystemExit(f'{q} day {day}: saved roads differ from the own-traffic forecast')
        result = simulate_day(board, agents, roads, actions, steps)
        days.append({'day': day, 'steps': steps, 'agents': agents, 'roads': roads, 'actions': actions,
                     'servings': result.servings, 'brands': sorted(result.brands),
                     'saved_parts': row['result']['parts_today'], 'saved_brands': row['result']['daily_brands'],
                     'planning_seconds': row['runtime']['planning_seconds'],
                     'diagnostics': row['plan'].get('diagnostics', {})})
        chained = result.agents
        history.append(result.traffic)
    return board, days, tuple(data['final']), str(run)


def times_from(board, roads, src):
    """Shortest travel time from src to every cell (cost charged on the departure cell)."""
    dist = {src: 0}
    queue = [(0, src)]
    while queue:
        d, p = heapq.heappop(queue)
        if d != dist[p]:
            continue
        dt = board.costs(p, roads)[0]
        for _, q in board.neighbors(p):
            if d + dt < dist.get(q, 1 << 30):
                dist[q] = d + dt
                heapq.heappush(queue, (d + dt, q))
    return dist


def instrument(board, agents, roads, actions, steps):
    """Step-accurate replay with accounting. Mirrors simulate_day and asserts agreement with it."""
    reference = simulate_day(board, agents, roads, actions, steps)
    cars = [a.copy() for a in agents]
    n = len(cars)
    stock = {p: s.stocks for p, s in board.spots.items()}
    visited = [set() for _ in cars]
    index, remaining = [0] * n, [0] * n
    dest, cost = [a.pos for a in cars], [0] * n
    state = ['idle'] * n  # move / wait / idle (commands exhausted)
    m = [{'agent': i, 'kind': int(a.kind), 'start_pos': a.pos, 'start_fuel': a.fuel if a.kind == Kind.PATROL else None,
          'move': 0, 'wait': 0, 'idle_tail': 0, 'road_free': 0, 'road_busy': 0, 'road_jam': 0, 'plain': 0,
          'mountain': 0, 'wait_on_road': 0, 'jam_excess': 0, 'refuel_events': 0, 'refuel_meetings': 0,
          'fuel_received': 0, 'fuel_used': 0, 'servings': 0, 'pickups': [], 'pickup_steps': [],
          'timeline': []} for i, a in enumerate(cars)]
    with_tanker = [False] * n
    servings = 0
    traffic = Counter()

    def refuel():
        cells = {a.pos for a in cars if a.kind == Kind.REFUEL}
        for i, car in enumerate(cars):
            if car.kind != Kind.PATROL:
                continue
            here = car.pos in cells
            if here and car.fuel < board.fuel_limit:
                m[i]['refuel_events'] += 1
                m[i]['fuel_received'] += board.fuel_limit - car.fuel
                if not with_tanker[i]:  # travelling on with the tanker stays one meeting
                    m[i]['refuel_meetings'] += 1
                car.fuel = board.fuel_limit
            with_tanker[i] = here

    for step in range(steps):
        refuel()
        for i, car in enumerate(cars):
            if remaining[i] == 0:
                if index[i] < len(actions[i]):
                    command = actions[i][index[i]]
                    index[i] += 1
                    if command < 0:
                        remaining[i], dest[i], cost[i], state[i] = -command, car.pos, 0, 'wait'
                    else:
                        duration, fuel = board.costs(car.pos, roads)
                        remaining[i], dest[i], state[i] = duration, board.neighbor(car.pos, command), 'move'
                        cost[i] = 0 if car.kind == Kind.REFUEL else fuel
                        if board.cells[car.pos] == Terrain.ROAD:
                            m[i]['jam_excess'] += duration - 1
                else:
                    state[i] = 'idle'
            terrain = board.cells[car.pos]
            if terrain == Terrain.ROAD:
                traffic[car.pos] += 1
                m[i][('road_free', 'road_busy', 'road_jam')[roads.get(car.pos, 0)]] += 1
                if state[i] != 'move':
                    m[i]['wait_on_road'] += 1
            else:
                m[i]['plain' if terrain == Terrain.PLAIN else 'mountain'] += 1
            m[i]['move' if state[i] == 'move' else 'wait'] += 1
            m[i]['timeline'].append(state[i][0])
        for i, car in enumerate(cars):
            if remaining[i]:
                remaining[i] -= 1
                if remaining[i] == 0:
                    car.pos = dest[i]
                    car.fuel -= cost[i]
                    m[i]['fuel_used'] += cost[i]
        refuel()
        for i, car in enumerate(cars):
            if car.kind == Kind.PATROL and car.pos in stock and car.pos not in visited[i]:
                visited[i].add(car.pos)
                if stock[car.pos] > 0:
                    stock[car.pos] -= 1
                    servings += 1
                    m[i]['servings'] += 1
                    m[i]['pickups'].append(car.pos)
                    m[i]['pickup_steps'].append(step + 1)
    assert servings == reference.servings and traffic == reference.traffic
    assert [(a.pos, a.fuel) for a in cars] == [(a.pos, a.fuel) for a in reference.agents]
    for i, car in enumerate(cars):
        row = m[i]
        row['end_pos'] = car.pos
        row['end_fuel'] = car.fuel if car.kind == Kind.PATROL else None
        timeline = row.pop('timeline')
        last = row['pickup_steps'][-1] if row['pickup_steps'] else 0
        # Steps after the last pickup yield nothing today: split them into moving and standing still.
        row['last_pickup_step'] = last
        row['tail_move'] = sum(1 for s in timeline[last:] if s == 'm')
        row['tail_wait'] = sum(1 for s in timeline[last:] if s != 'm')
        row['mid_wait'] = sum(1 for s in timeline[:last] if s != 'm')
    return {'servings': servings, 'brands': sorted(reference.brands), 'agents': m,
            'end_agents': reference.agents, 'traffic': traffic}


def patrol_ids(agents):
    return [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]

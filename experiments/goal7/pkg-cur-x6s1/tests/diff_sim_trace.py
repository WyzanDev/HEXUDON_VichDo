"""x6 S1 differential fuzz: native capture path (simulator._trace_call) vs the Python capture path on random boards and
plans (valid and invalid), via HEXUDON_SIM_VERIFY's deep comparison (types, insertion orders, frames, meetings, errors).
usage: python tests/diff_sim_trace.py RUNTIME [N] [SEED]"""
import os, random, sys
os.environ['HEXUDON_SIM_VERIFY'] = '1'
os.environ.setdefault('HEXUDON_SIM_VERIFY_DIR', '/tmp')
sys.path.insert(0, sys.argv[1])
from hexudon import simulator, route_master
from hexudon.models import Agent, Board, Kind, Spot

N = int(sys.argv[2]) if len(sys.argv) > 2 else 3000
rng = random.Random(int(sys.argv[3]) if len(sys.argv) > 3 else 1)


def make_board():
    w, h = rng.randint(4, 14), rng.randint(4, 12)
    cells = [rng.choices([0, 1, 2, 3], [5, 4, 2, 1])[0] for _ in range(w * h)]
    free = [p for p, t in enumerate(cells) if t != 3]
    spots = {}
    for p in rng.sample(free, min(len(free), rng.randint(1, 12))):
        spots[p] = Spot(p, rng.choice([5, 9, 3, 1000003, 17, 2]), rng.randint(0, 3))
    board = Board(w, h, cells, spots, [], rng.randint(4, 14), [30], 0.5, 1.0, 1)
    return board, free


def walk(board, pos, steps, roads, kind, fuel, wait_bias):
    row, t = [], 0
    while t < steps:
        if rng.random() < wait_bias:
            d = rng.randint(1, 4)
            d = min(d, steps - t)
            row.append(-d); t += d
            continue
        dirs = [(d, board.neighbor(pos, d)) for d in range(6)]
        dirs = [x for x in dirs if x[1] is not None]
        if not dirs:
            break
        d, dest = rng.choice(dirs)
        dur, cost = board.costs(pos, roads)
        if t + dur > steps:
            break
        if kind == Kind.PATROL:
            if fuel < cost:
                break
            fuel -= cost
        row.append(d); t += dur; pos = dest
    return row


def case():
    board, free = make_board()
    roads = {p: rng.choice([0, 1, 2]) for p, t in enumerate(board.cells) if t == 1}
    m = rng.randint(1, 6)
    kinds = [rng.choice([Kind.PATROL, Kind.REFUEL]) for _ in range(m)]
    if rng.random() < 0.15:
        kinds = [Kind.PATROL] * m
    agents = [Agent(k, rng.choice(free), rng.randint(0, board.fuel_limit) if k == Kind.PATROL else rng.choice([0, 3, 99])) for k, a in zip(kinds, range(m))]
    steps = rng.randint(0, 40)
    actions = [walk(board, a.pos, steps, roads, a.kind, a.fuel, rng.choice([0.1, 0.4, 0.8])) for a in agents]
    mode = rng.random()
    if mode < 0.15 and actions:                       # illegal direction / crossing / bad value / extra commands
        i = rng.randrange(len(actions)); r = rng.random()
        if r < 0.25: actions[i] = actions[i] + [rng.randint(0, 5)]
        elif r < 0.5: actions[i] = actions[i] + [-(steps + 1)]
        elif r < 0.6: actions[i] = actions[i] + [6]
        elif r < 0.7: actions[i] = actions[i] + [True]
        elif r < 0.8: actions[i] = tuple(actions[i])
        else: actions[i] = [rng.randint(0, 5) for _ in range(steps + 3)]
    elif mode < 0.2:
        actions = actions[:-1] if actions else actions
    elif mode < 0.25 and roads:
        roads[rng.choice(list(roads))] = rng.choice([3, -1])
    elif mode < 0.28:
        steps = -1
    elif mode < 0.3 and agents:
        agents[0].pos = len(board.cells) + 5
    # tankers camp on patrol cells to force meetings
    if rng.random() < 0.5:
        for i, a in enumerate(agents):
            if a.kind == Kind.REFUEL:
                for j, b in enumerate(agents):
                    if b.kind == Kind.PATROL and rng.random() < 0.5:
                        a.pos = b.pos
                        break
    return board, agents, roads, actions, steps


stats = {'ok': 0, 'err': 0}
for n in range(N):
    board, agents, roads, actions, steps = case()
    try:
        result = simulator.simulate_day(board, agents, roads, actions, steps, capture=True)
        if rng.random() < 0.5:
            route_master.observed_rendezvous(result, agents)
        elif rng.random() < 0.5:
            _ = result.frames
            route_master.observed_rendezvous(result, agents)
        else:
            result.drop_frames()
        stats['ok'] += 1
    except (simulator.InvalidPlan, ValueError):
        stats['err'] += 1
print(simulator.VERIFY_STATS, stats)
assert simulator.VERIFY_STATS['mismatch'] == 0
assert simulator.VERIFY_STATS['native'] > N // 3, 'native path barely exercised'

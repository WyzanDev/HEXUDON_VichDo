"""Replay saved day states and classify why exact-route swaps are rejected."""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from hexudon.cover.exact_routes import patrol_pickups, patrol_routes  # noqa: E402
from hexudon.solvers.hybrid import Decoder, HybridPlan  # noqa: E402
from hexudon.core.models import Agent, Board, road_statuses  # noqa: E402
from hexudon.cover.route_master import observed_rendezvous  # noqa: E402
from hexudon.core.simulator import InvalidPlan, simulate_day  # noqa: E402
from hexudon.tanker.tanker_timeline import TankerScheduler  # noqa: E402


def classify(run_dir, day):
    data = json.loads((run_dir / 'result.json').read_text())
    board = Board.from_json(data['config'])
    row = data['rows'][day]
    obs = row['observation']
    agents = [Agent.from_json(a) for a in obs['agents']]
    roads = road_statuses(obs)
    steps = board.day_steps[day]
    collected = set()
    for r in data['rows'][:day]:
        collected |= set(r['plan'].get('daily_brands', []))
    decoder = Decoder(board, agents, roads, steps, collected, 0.25)
    actions = row['plan']['actions']
    base = simulate_day(board, agents, roads, actions, steps, capture=True)
    incumbent = HybridPlan(actions, base, observed_rendezvous(base, agents))
    patrols = list(decoder.patrols)
    current = patrol_pickups(base, patrols)
    tanker_cells = {agents[i].pos for i in decoder.tankers}
    reasons = Counter()
    target = min(board.fuel_limit, board.day_steps[day + 1] * 6 // 5) if day + 1 < len(board.day_steps) else 0
    scheduler = TankerScheduler(board, roads, steps, {p: 1 for p in roads})
    key0 = decoder.key(incumbent)
    for i in patrols:
        free = patrol_routes(board, decoder.router, agents[i], steps, nodes=1_500_000, slack=1)
        ok = patrol_routes(board, decoder.router, agents[i], steps, nodes=1_500_000, slack=1,
                           fuel_budget=board.fuel_limit if agents[i].pos in tanker_cells else agents[i].fuel)
        for label, options in (('fuel-feasible', ok), ('unconstrained', free)):
            for count, commands in options[:3]:
                if count <= current[i]:
                    continue
                trial = [list(r) for r in actions]
                trial[i] = commands
                planned = scheduler.plan(agents, trial, target_fuel=target, validate=False)
                outcome = None
                for cand, tag in (((planned, 'tanker'),) if planned else ()) + ((trial, 'same-tanker'),):
                    try:
                        res = simulate_day(board, agents, roads, cand, steps)
                    except InvalidPlan:
                        outcome = outcome or f'{tag}: invalid (fuel)'
                        continue
                    k = (len(collected | res.brands), len(res.brands), res.servings)
                    if k[:2] < key0[:2]:
                        outcome = f'{tag}: loses brand coverage'
                    elif k[2] <= key0[2]:
                        outcome = f'{tag}: parts not higher ({res.servings - base.servings:+d})'
                    else:
                        outcome = f'{tag}: ACCEPTABLE'
                        break
                if planned is None:
                    reasons[f'{label}: no tanker schedule'] += 1
                reasons[f'{label}: {outcome}'] += 1
    return {'day': day, 'gap_patrols': {i: (current[i], (free[0][0] if free else None)) for i in patrols},
            'reasons': dict(reasons)}


if __name__ == '__main__':
    games = json.loads((ROOT / 'configs/games.json').read_text())
    total = Counter()
    for group, q, day in [('practice', 'Q01', 5), ('practice', 'Q01', 3), ('practice', 'Q10', 5), ('mock_test', 'Q04', 7),
                          ('practice', 'Q09', 0), ('mock_test', 'Q01', 5)]:
        gid = games[group][q]
        run = next((ROOT / 'runs' / gid).glob('g4eval1-portfolio-stage3-exact-unguarded*'))
        out = classify(run, day)
        print(group, q, json.dumps(out), flush=True)
        total.update(out['reasons'])
    print(json.dumps(dict(total.most_common()), indent=1))

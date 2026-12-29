"""Same-state test: our day planner on the opponent's recorded day-start states (read-only).

Usage: WORKERS=4 python experiments/goal7/pvp_same_state.py [team] [seed]
For every live day of `team` (default vu) on the nine 3-team maps: start positions and fuel from the team's first
frame, the day's served road state, and the team's brands collected on earlier days. Our planner (research
workspace, multiplayer top-up and handoff on, no traffic history, 27 s) plans that one day. Compares day types and
servings with what the team actually got from the same state. Separates in-day planning quality from the
cross-day state each team carries.
"""
from concurrent.futures import ProcessPoolExecutor
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pvp_probe import CODEX, ROOT  # noqa: E402

LIVE = ROOT / 'artifacts/pvp-br-luc-huy-vu-20261116'
OUT = ROOT / 'artifacts/goal7/same-state'


def items(team):
    for folder in sorted(p for p in LIVE.iterdir() if p.is_dir()):
        days = json.loads((folder / 'replay.json').read_text())['data']['replay']['days']
        for index in range(len(days)):
            yield folder.name, team, index


def run(item, seed):
    label, team, index = item
    from hexudon.models import Agent, Board, Kind
    from native_router_eval import use_native_routes
    import pvp_probe
    board = Board.from_json(json.loads((CODEX / 'inputs' / f'{label}.json').read_text())['config'])
    days = json.loads((LIVE / label / 'replay.json').read_text())['data']['replay']['days']
    brand_of = {pos: spot.brand for pos, spot in board.spots.items()}
    brands = set()
    for day in days[:index]:
        t = next(x for x in day['teams'] if x['team_id'] == team)
        brands |= {brand_of[c] for f in t['frames'] for c in f['collected'] if c in brand_of}
    day = days[index]
    t = next(x for x in day['teams'] if x['team_id'] == team)
    full = os.environ.get('FULL') == '1'  # every patrol starts full: separates fuel from positions
    agents = [Agent(Kind.PATROL if a['type'] == 'patrol' else Kind.REFUEL, a['cell'],
                    board.fuel_limit if full and a['type'] == 'patrol' else a['fuel'])
              for a in t['frames'][0]['agents']]
    roads = {int(k): v for k, v in day['road_condition'].items()}
    with use_native_routes():
        plan = pvp_probe.solve(board, agents, roads, day['day'], brands, seed, keep_plan=True)
    types, parts, secs = len(plan.result.brands), plan.result.servings, plan.seconds
    patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
    tanker = next(i for i, a in enumerate(agents) if a.kind == Kind.REFUEL)
    last = t['frames'][-1]['agents']

    def effective(cells, fuels):
        return [board.fuel_limit if cells[i] == cells[tanker] else fuels[i] for i in patrols]
    ours_end = effective([a.pos for a in plan.result.agents], [a.fuel for a in plan.result.agents])
    theirs_end = effective([a['cell'] for a in last], [a['fuel'] for a in last])
    return {'end_ours': ours_end, 'end_theirs': theirs_end, 'limit': board.fuel_limit,'label': label, 'team': team, 'day': day['day'], 'steps': board.day_steps[day['day']],
            'theirs': [int(t['types']), int(t['servings'])], 'ours': [types, parts], 'seconds': secs}


def main(argv):
    team = argv[0] if argv else 'vu'
    seed = int(argv[1]) if len(argv) > 1 else 20261108
    OUT.mkdir(parents=True, exist_ok=True)
    results = []
    with ProcessPoolExecutor(int(os.environ.get('WORKERS', '4'))) as pool:
        for r in pool.map(run, list(items(team)), [seed] * 10_000):
            results.append(r)
            print(r['label'][15:30], r['day'], 'theirs', r['theirs'], 'ours', r['ours'], r['seconds'], flush=True)
    (OUT / f"{team}-{seed}{'-full' if os.environ.get('FULL') == '1' else ''}.json").write_text(json.dumps(results, indent=1))
    by = {}
    for r in results:
        g = by.setdefault(r['label'][15:], [0, 0, 0, 0, 0, 0])
        g[0] += r['theirs'][0]; g[1] += r['ours'][0]; g[2] += r['theirs'][1]; g[3] += r['ours'][1]
        g[4] += r['ours'][0] > r['theirs'][0] or (r['ours'][0] == r['theirs'][0] and r['ours'][1] > r['theirs'][1])
        g[5] += r['ours'][0] < r['theirs'][0] or (r['ours'][0] == r['theirs'][0] and r['ours'][1] < r['theirs'][1])
    total = [sum(g[i] for g in by.values()) for i in range(6)]
    import statistics as st
    for name, sel in (('all', results), ('rw', [r for r in results if '_rw_' in r['label']])):
        lo = [sum(f < r['limit'] * 0.4 for f in r['end_ours']) for r in sel]
        lt = [sum(f < r['limit'] * 0.4 for f in r['end_theirs']) for r in sel]
        print(f"end-of-day effective fuel [{name}]: ours mean {st.mean(st.mean(r['end_ours']) / r['limit'] for r in sel):.0%} "
              f"theirs {st.mean(st.mean(r['end_theirs']) / r['limit'] for r in sel):.0%}; patrols <40%: ours "
              f"{st.mean(lo):.2f} theirs {st.mean(lt):.2f}")
    for name, g in [*by.items(), ('TOTAL', total)]:
        print(f'{name:22} types theirs {g[0]} ours {g[1]} ({g[1] - g[0]:+d})  parts theirs {g[2]} ours {g[3]} '
              f'({g[3] - g[2]:+d}, {100 * (g[3] - g[2]) / max(1, g[2]):+.1f}%)  days better {g[4]} worse {g[5]}')


if __name__ == '__main__':
    main(sys.argv[1:])

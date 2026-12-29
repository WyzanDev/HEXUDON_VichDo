"""Two-day chain test: does our end-of-day state lose value the next day? (read-only)

Usage: WORKERS=4 python experiments/goal7/pvp_chain.py [team] [seed]
For each live day d (not the last) of `team`: plan d from the team's recorded state (as pvp_same_state.py), then
plan d+1 from OUR end state on the live d+1 roads. Compare with planning d+1 from the TEAM's recorded d+1 state
(artifacts/goal7/same-state/<team>-<seed>.json). A clear loss means the handoff state we create is worse than the
team's even when day d itself is equal. Also records, per pair, our and their end-of-day tanker-to-lowest-patrol hops.
"""
from concurrent.futures import ProcessPoolExecutor
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pvp_probe import CODEX, ROOT  # noqa: E402
from pvp_same_state import LIVE, OUT  # noqa: E402


def run(item):
    label, team, index, seed = item
    from hexudon.models import Agent, Board, Kind
    from native_router_eval import use_native_routes
    from pvp_regions import hops
    import pvp_probe
    board = Board.from_json(json.loads((CODEX / 'inputs' / f'{label}.json').read_text())['config'])
    days = json.loads((LIVE / label / 'replay.json').read_text())['data']['replay']['days']
    brand_of = {pos: spot.brand for pos, spot in board.spots.items()}
    brands = set()
    for day in days[:index]:
        t = next(x for x in day['teams'] if x['team_id'] == team)
        brands |= {brand_of[c] for f in t['frames'] for c in f['collected'] if c in brand_of}
    day, nxt = days[index], days[index + 1]
    t = next(x for x in day['teams'] if x['team_id'] == team)
    agents = [Agent(Kind.PATROL if a['type'] == 'patrol' else Kind.REFUEL, a['cell'], a['fuel'])
              for a in t['frames'][0]['agents']]
    with use_native_routes():
        plan = pvp_probe.solve(board, agents, {int(k): v for k, v in day['road_condition'].items()},
                               day['day'], brands, seed, keep_plan=True)
        theirs_brands = brands | {brand_of[c] for f in t['frames'] for c in f['collected'] if c in brand_of}
        ours_next = pvp_probe.solve(board, plan.result.agents,
                                    {int(k): v for k, v in nxt['road_condition'].items()},
                                    nxt['day'], brands | plan.result.brands, seed)
    tanker = next(i for i, a in enumerate(agents) if a.kind == Kind.REFUEL)
    pat = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
    ends = plan.result.agents
    low = min(pat, key=lambda i: ends[i].fuel)
    last = t['frames'][-1]['agents']
    low_t = min(pat, key=lambda i: last[i]['fuel'])
    return {'label': label, 'day': day['day'], 'today_ours': [len(plan.result.brands), plan.result.servings],
            'next_ours': list(ours_next[:2]), 'same_brands': plan.result.brands == theirs_brands - brands or None,
            'hop_ours': hops(board, ends[tanker].pos).get(ends[low].pos, 99),
            'hop_theirs': hops(board, last[tanker]['cell']).get(last[low_t]['cell'], 99)}


def main(argv):
    team = argv[0] if argv else 'vu'
    seed = int(argv[1]) if len(argv) > 1 else 20261108
    same = {(r['label'], r['day']): r for r in json.loads((OUT / f'{team}-{seed}.json').read_text())}
    items = [(label, team, day, seed) for (label, day) in sorted(same) if (label, day + 1) in same]
    with ProcessPoolExecutor(int(os.environ.get('WORKERS', '4'))) as pool:
        results = list(pool.map(run, items))
    (OUT / f'chain-{team}-{seed}.json').write_text(json.dumps(results, indent=1))
    by = {}
    for r in results:
        ref = same[(r['label'], r['day'] + 1)]['ours']  # d+1 planned from the team's own recorded state
        g = by.setdefault(r['label'][15:], [0, 0, 0, 0, 0])
        g[0] += ref[0]; g[1] += r['next_ours'][0]; g[2] += ref[1]; g[3] += r['next_ours'][1]; g[4] += 1
    tot = [sum(g[k] for g in by.values()) for k in range(5)]
    for name, g in [*by.items(), ('TOTAL', tot)]:
        print(f'{name:22} d+1 types from their state {g[0]} from ours {g[1]} ({g[1] - g[0]:+d}) | parts {g[2]} -> '
              f'{g[3]} ({g[3] - g[2]:+d}, {100 * (g[3] - g[2]) / max(1, g[2]):+.1f}%) pairs {g[4]}')
    import statistics as st
    print(f"end-of-day hops tanker->lowest patrol: ours median {st.median(r['hop_ours'] for r in results)} "
          f"theirs {st.median(r['hop_theirs'] for r in results)}")


if __name__ == '__main__':
    main(sys.argv[1:])

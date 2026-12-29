"""Patrol geography vs the tanker, per team (read-only).

Usage: python experiments/goal7/pvp_regions.py [arm+suffix ...]
For live huy/vu/luc and offline harness runs: per patrol-day, hex hop distance to the tanker averaged over the
day's frames; share of patrol steps within 8 hops of the tanker; spread of the day's visited spots (mean hop distance
to their medoid); spots visited per patrol-day; and share of patrol-days ending below 25% fuel.
Printed per map group (rw = Ma Pi Leng + Ha Long, q = q1..q5) and in total.
"""
from collections import defaultdict, deque
import json
from pathlib import Path
import statistics as st
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments/goal7/pvp-workspace'))
from hexudon.models import Agent, Board, Kind  # noqa: E402
from hexudon.simulator import simulate_day  # noqa: E402

CODEX = ROOT / 'artifacts/pvp-research-20261116'
LIVE = ROOT / 'artifacts/pvp-br-luc-huy-vu-20261116'
HOPS = {}


def hops(board, a):
    key = id(board), a
    if key not in HOPS:
        dist = {a: 0}
        queue = deque([a])
        while queue:
            u = queue.popleft()
            for _, v in board.neighbors(u):
                if v not in dist:
                    dist[v] = dist[u] + 1
                    queue.append(v)
        HOPS[key] = dist
    return HOPS[key]


def day_metrics(board, frames, kinds, out):
    tanker = next(i for i, k in enumerate(kinds) if k != 'patrol')
    spots = set(board.spots)
    for i, k in enumerate(kinds):
        if k != 'patrol':
            continue
        d = [hops(board, f['agents'][tanker]['cell']).get(f['agents'][i]['cell'], 99) for f in frames]
        visited = []
        for prev, cur in zip(frames, frames[1:]):
            c = cur['agents'][i]['cell']
            if c != prev['agents'][i]['cell'] and c in spots and c not in visited:
                visited.append(c)
        out['dist'].append(st.mean(d))
        out['near'].append(sum(x <= 8 for x in d) / len(d))
        out['visits'].append(len(visited))
        if len(visited) >= 2:
            medoid = min(visited, key=lambda a: sum(hops(board, a).get(b, 99) for b in visited))
            out['spread'].append(st.mean(hops(board, medoid).get(b, 99) for b in visited))
        out['lowend'].append(frames[-1]['agents'][i]['fuel'] < board.fuel_limit // 4)


def group(label):
    return 'rw' if '_rw_' in label else ('q' if '_q' in label else 'small')


def live(team):
    out = defaultdict(lambda: defaultdict(list))
    for folder in sorted(p for p in LIVE.iterdir() if p.is_dir()):
        board = Board.from_json(json.loads((CODEX / 'inputs' / f'{folder.name}.json').read_text())['config'])
        for day in json.loads((folder / 'replay.json').read_text())['data']['replay']['days']:
            for t in day['teams']:
                if t['team_id'] == team:
                    kinds = [a['type'] for a in t['frames'][0]['agents']]
                    day_metrics(board, t['frames'], kinds, out[group(folder.name)])
    return out


def offline(arm):
    out = defaultdict(lambda: defaultdict(list))
    for case in json.loads((CODEX / 'nine-map-topup-plan.json').read_text())['cases']:
        board = Board.from_json(json.loads(Path(case['path']).read_text())['config'])
        path = ROOT / 'artifacts/goal7/pvp-screen' / f"{case['label']}-{arm}.json"
        if not path.exists():
            path = CODEX / 'fullmatch-topup' / f"{case['label']}-{arm}.json"
        for row in json.loads(path.read_text())['rows']:
            agents = [Agent(Kind(a['kind']), a['pos'], a['fuel']) for a in row['start_agents']]
            roads = {int(k): v for k, v in row['roads'].items()}
            result = simulate_day(board, agents, roads, row['actions'], board.day_steps[row['day']], capture=True)
            kinds = ['patrol' if a.kind == Kind.PATROL else 'refuel' for a in agents]
            day_metrics(board, result.frames, kinds, out[group(case['label'])])
    return out


def show(name, out):
    for g in ('rw', 'q', 'small'):
        m = out.get(g)
        if not m:
            continue
        print(f"{name:24} {g:5} dist_to_tanker={st.mean(m['dist']):5.1f} near<=8={st.mean(m['near']):5.1%} "
              f"spread={st.mean(m['spread']):4.1f} visits/patrol-day={st.mean(m['visits']):5.2f} "
              f"low_end={st.mean(m['lowend']):5.1%} n={len(m['dist'])}")


def main(argv):
    for team in ('vu', 'huy', 'luc'):
        show(f'live {team}', live(team))
    for arm in argv or ['topup-hand-inf']:
        show(arm, offline(arm))


if __name__ == '__main__':
    main(sys.argv[1:])

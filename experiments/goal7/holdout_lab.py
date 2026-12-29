"""Held-out multiplayer lab (Goal H-G1-0): 3-team frozen-opponent cases on 13 unseen single-team maps.

Opponents are W95-H1 (base flags) with seeds 777 then 778, run sequentially on Modal: opponent 778 sees 777's
occupancy, our team sees the sum, frozen. Roles via select_kinds with the competition profile.

  python experiments/goal7/holdout_lab.py init        # write stage-0 cases (no opponents) to artifacts/holdout-lab/cases
  modal run experiments/goal7/holdout_modal.py ...    # run matches (see holdout_modal.py)
  python experiments/goal7/holdout_lab.py add <stage-dir> <seed-tag>   # fold an opponent's traffic into the cases
"""
import copy
import glob
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / 'experiments/goal7/pvp-workspace'
sys.path.insert(0, str(WORK))
from hexudon.greedy import select_kinds  # noqa: E402
from hexudon.models import Board  # noqa: E402
from hexudon.simulator import next_roads  # noqa: E402
from solve import settings  # noqa: E402

LAB = ROOT / 'artifacts/holdout-lab'
PLAYERS = 3


def map_key(config):
    return hashlib.sha256(json.dumps(config['map'], sort_keys=True).encode()).hexdigest()[:10]


def held_out_maps():
    dev = set()
    for f in glob.glob(str(ROOT / 'artifacts/br12-20261116/inputs/*.json')):
        dev.add(map_key(json.loads(Path(f).read_text())['config']))
    plan = json.loads((ROOT / 'artifacts/pvp-research-20261116/nine-map-topup-plan.json').read_text())
    for c in plan['cases']:
        dev.add(map_key(json.loads(Path(c['path']).read_text())['config']))
    chosen = {}
    for f in sorted(glob.glob(str(ROOT / 'benchmarks/comparison-v1/inputs/*.json'))) + \
            sorted(glob.glob(str(ROOT / 'benchmarks/takamatsu-2026/inputs/*.json'))):
        config = json.loads(Path(f).read_text())
        config = config.get('config', config)
        if 'map' not in config:
            continue
        key = map_key(config)
        if key not in dev and key not in chosen:
            chosen[key] = (Path(f), config)
    return chosen


def init():
    out = LAB / 'cases'
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for key, (path, config) in held_out_maps().items():
        config = dict(config, players=PLAYERS)
        board = Board.from_json(config)
        sel = settings(20261108)
        roles = select_kinds(board, sel.planner['refuelers'], sel.planner['role_policy'])
        label = f'ho_{key}_{path.stem[:8]}'
        days = [dict(day=d, own_traffic={}, opponents={}, roads={}) for d in range(len(board.day_steps))]
        days[0]['roads'] = {int(p): s for p, s in next_roads(board, []).items()}
        case = dict(label=label, config=config, roles=roles, rows=days, live_score=None,
                    source=str(path.relative_to(ROOT)), opponent_model='stage0: no opponents yet')
        (out / f'{label}.json').write_text(json.dumps(case))
        rows.append((label, path.name, board.fuel_limit, max(board.day_steps), len(board.day_steps),
                     len(board.spots), sum(1 for r in roles if r == 0)))
    for r in rows:
        print(*r)
    print(len(rows), 'cases in', out)


def add(stage_dir, tag):
    """Add the traffic of opponent runs (<label>-<tag>.json in stage_dir) to every case's opponents."""
    out = LAB / 'cases'
    for f in sorted(out.glob('ho_*.json')):
        case = json.loads(f.read_text())
        res = json.loads((Path(stage_dir) / f'{case["label"]}-{tag}.json').read_text())
        assert res['complete_match'], case['label']
        for row, r in zip(case['rows'], res['rows']):
            merged = {int(p): c for p, c in row['opponents'].items()}
            for p, c in r['traffic'].items():
                merged[int(p)] = merged.get(int(p), 0) + c
            row['opponents'] = {str(p): c for p, c in merged.items()}
        board = Board.from_json(case['config'])
        case['rows'][0]['roads'] = {int(p): s for p, s in next_roads(board, []).items()}
        case['opponent_model'] = (case['opponent_model'] + f' + W95-H1 {tag}').replace('stage0: no opponents yet + ', '')
        f.write_text(json.dumps(case))
        print(case['label'], case['opponent_model'], sum(sum(r['opponents'].values()) for r in case['rows']))


if __name__ == '__main__':
    {'init': lambda: init(), 'add': lambda: add(sys.argv[2], sys.argv[3])}[sys.argv[1]]()

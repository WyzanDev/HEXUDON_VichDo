"""Paired full matches and read-only replay verification for the VN 2026 experiment."""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
import time
import traceback
import zipfile

from roles import BASE, MAPS, OLD, ROOT, RUN, environment, sha

HERE = Path(__file__).resolve().parent
HOST = BASE.parent / 'host/hexudon_host_20261207/src'
sys.path[:0] = [str(HOST), str(BASE/'HEXA_4U')]
from core.simulator import DayState, GameConfig, simulate_day
from hexa.game import Game, ROAD_STEPS
from hexa.traffic import others_scenario

ARMS = dict(old=OLD, new=HERE/'candidate.py')
REAL_DAY = 7
WORKERS = 4


def read(path):
    return json.loads(path.read_bytes())


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + '\n')


def append(path, obj):
    with path.open('a') as stream:
        print(json.dumps(obj, separators=(',', ':')), file=stream)


def require(test, reason):
    if not test:
        raise ValueError(reason)


def source_record(names):
    paths = sorted(MAPS.glob('*.json')) + [OLD, OLD.with_name('tt_core.py'), BASE/'solution/bin/hexudon_m2',
             BASE/'solution/bin/m2_solve', BASE/'HEXA_4U/hexa4u/bin/hexa4u',
             BASE/'HEXA_4U/hexa4u/host_solver.py', HOST/'core/simulator.py', HOST/'core/hex_grid.py',
             BASE/'HEXA_4U/src/hexudon_cli/core/day.py']
    paths += list((BASE/'HEXA_4U/hexa').glob('*.py'))
    paths += [HERE/f for f in ('candidate.py', 'beam.py', 'forecast.py', 'roles.py', 'ghosts.py', 'bench.py')]
    paths += list((BASE/'solution').rglob('*.py'))
    if True:  # maps-vn-2026.zip was removed on 18/12; the extracted folder is the source of truth
        require(len(list(MAPS.glob('*.json'))) == 15, 'unexpected map list')
        for name in names:
            p = MAPS/(name+'.json')
            require(p.exists(), name)
            selection = RUN/'roles'/name/'selection.json'
            role = read(selection)
            require(role['map_sha256'] == sha(p) and role['src'] == 'alns' and not role['err'], name)
            require(all(sha(BASE/k) == v for k, v in role['source'].items()), 'selection source mismatch')
            paths += [p, selection, RUN/'ghosts'/p.name, RUN/'ghosts/reference'/p.name]
    return {str(p.relative_to(ROOT)): sha(p) for p in sorted(paths)}


def load_case(name):
    cfg = read(MAPS/(name+'.json'))
    game = Game.from_config(cfg)
    sim = GameConfig.from_snapshot({'responses': {'config': {'data': cfg}}})
    roles = read(RUN/'roles'/name/'selection.json')['types']
    ghosts = read(RUN/'ghosts'/(name+'.json'))['days']
    require(len(ghosts) == game.days and len(roles) == len(game.agents), name)
    for row in ghosts:
        require(len(row['others']) == (game.players-1)*len(roles), 'opponent count')
        require(all(set(a) == {'kind', 'pos'} for a in row['others']), 'unexpected opponent data')
    return cfg, game, sim, roles, ghosts


def solve(path, arm, name, cfg, day_data, past):
    day = day_data['day']
    state = path/'state'
    env = dict(environment(state), TT_REAL_DAY=str(REAL_DAY))
    payload = dict(game_id=name, phase='day', x_history=past,
                   responses=dict(config=dict(status=200, data=cfg), day=dict(status=200, data=day_data)))
    result = subprocess.run([sys.executable, '-B', str(ARMS[arm])], text=True, env=env, capture_output=True,
                            input=json.dumps(payload), timeout=25)
    append(path/'output.jsonl', dict(day=day, code=result.returncode, stdout=result.stdout, stderr=result.stderr))
    result.check_returncode()
    info = json.loads((state/'arbiter.jsonl').read_text().splitlines()[-1])
    issues = [k for k in info if k.startswith(('bad_', 'err_')) or k == 'alns_state']
    require(info['day'] == day and info['pick'] and not issues, (day, issues))
    # Save both raw proposals before the packaged adapters overwrite warm-state files.
    hexa_file, = (state/'hexa_local/hexa').glob('*.json')
    proposals = dict(hexa=read(hexa_file)['days'][str(day)]['actions'],
                     alns=read(state/'alns'/name/f'sent-{day}.json')['actions'])
    require(all(any(a >= 0 for r in plan for a in r) for plan in proposals.values()), 'wait fallback')
    if day+1 < len(cfg['daySteps']):
        finalists = [k for k, v in info.items() if isinstance(v, dict) and 'b0' in v]
        require(len(finalists) == 2 and all(info[k]['by'] for k in finalists), 'missing continuation')
        for k in finalists:
            folder = f'alns_{k}' if arm == 'old' else f'd{day}_{k}'
            alns_result = state/'cont'/folder/f'{name}-cont-{k}'/f'sent-{day+1}.json'
            hexa_result, = (state/'hexa_local/cont'/f'd{day}_{k}').glob('*.json')
            extra = dict(alns=read(alns_result)['actions'],
                         hexa=read(hexa_result)['days'][str(day+1)]['actions'])
            info.setdefault('raw_next', {})[k] = extra
    info['originals'] = proposals
    return json.loads(result.stdout)['actions'], info


def evaluate(path, arm, name, verify=False):
    cfg, g, sim, roles, ghosts = load_case(name)
    available = {s['brand'] for s in g.spots if s['stocks'] > 0}
    pos, fuel = g.agents, [0 if k else g.fuel_limit for k in roles]
    past, rows, seen = [], [], set()
    own, total = {}, {}
    if verify:
        saved = [json.loads(s) for s in (path/'replay.jsonl').read_text().splitlines()]
        outputs = [json.loads(s) for s in (path/'output.jsonl').read_text().splitlines()]
        diags = [json.loads(s) for s in (path/'diagnostics.jsonl').read_text().splitlines()]
        require(len(saved) == len(outputs) == len(diags) == g.days, 'incomplete match')
    else:
        path.mkdir(parents=True, exist_ok=False)
    for d, steps in enumerate(g.day_steps):
        road = g.statuses_from_stays(total.get(d-1), total.get(d-2))
        dawn = dict(day=d, agents=[dict(pos=p, kind=k, fuel=f) for p, f, k in zip(pos, fuel, roles, strict=True)],
                    others=ghosts[d]['others'], traffics=[dict(pos=c, status=s) for c, s in road.items() if s])
        start = time.monotonic()
        if verify:
            acts, info = json.loads(outputs[d]['stdout'])['actions'], diags[d]
            require(outputs[d]['code'] == 0 and outputs[d]['day'] == d == info['day'], 'wrong day')
        else:
            acts, info = solve(path, arm, name, cfg, dawn, past)
            append(path/'diagnostics.jsonl', info)
        st = DayState(d, steps, tuple(pos), tuple(fuel), tuple(roles), road)
        result = simulate_day(sim, st, acts, mode='server', record_frames=True)
        own[d] = Counter(g.server_stays(pos, acts, road, steps))
        frames = Counter(a['cell'] for frame in result['frames'][2:] for a in frame['agents']
                         if g.cells[a['cell']] == 1)
        require(own[d] == frames, (d, 'road stays differ from frames'))
        elapsed = round(time.monotonic() - start, 4)
        pick = info['pick']
        picked = info[pick]
        require(picked.get('actions', info['originals'].get(pick)) == acts, (d, 'pick'))
        require((picked['b0'], picked['s0']) == (len(result['brands']), result['servings']), (d, 'day score'))
        total[d] = own[d] + Counter({int(c): load for c, load in ghosts[d]['stays'].items()})
        row = dict(day=d, steps=steps, dawn=dawn, actions=acts, own_stays={str(k): v for k,v in own[d].items()},
                   positions=result['positions'], fuels=result['fuels'], brands=sorted(result['brands']),
                   missing=sorted(available - set(result['brands'])), servings=result['servings'], pick=pick)
        if d+1 < g.days:
            actual = g.statuses_from_stays(total[d], total.get(d-1))
            oy, ot = others_scenario(g, d, road, own.get(d-1, {}), own.get(d-2, {}), 2, 1000+d)
            generic = g.statuses_from_stays(own[d] + Counter(ot), own.get(d-1, Counter()) + Counter(oy))
            def errors(prediction):
                return [sum(prediction.get(c, 0) != actual[c] for c in g.roads),
                        sum(abs(ROAD_STEPS[prediction.get(c, 0)]-ROAD_STEPS[actual[c]]) for c in g.roads)]
            row['generic_errors'] = errors(generic)
            if arm == 'new':
                row['forecast_errors'] = errors({int(c): s for c, s in picked['predicted'].items()})
            row['road_cells'] = len(g.roads)
        if verify:
            row['seconds'] = saved[d]['seconds']
            require(row == saved[d], (d, 'replay mismatch'))
        else:
            row['seconds'] = elapsed
            append(path/'replay.jsonl', row)
            print(name, arm, d+1, '/', g.days, pick, len(row['brands']), row['servings'],
                  'missing', row['missing'], elapsed, flush=True)
        seen.update(row['brands'])
        rows.append(row)
        past.append(dict(day=d, day_data=dawn, actions=acts))
        pos, fuel = result['positions'], result['fuels']
    score = [len(seen), sum(len(r['brands']) for r in rows), sum(r['servings'] for r in rows)]
    cap = [len(available), len(available)*g.days]
    summary = dict(name=name, arm=arm, days=g.days, roles=roles, score=score, cap=cap,
                   gap=[cap[i]-score[i] for i in range(2)],
                   misses={str(r['day']+1): r['missing'] for r in rows if r['missing']},
                   seconds=round(sum(r['seconds'] for r in rows), 3), picks=dict(Counter(r['pick'] for r in rows)))
    if verify:
        require(summary == read(path/'score.json'), 'score mismatch')
    else:
        save(path/'score.json', summary)
    return summary


def pair(out, name, index, verify, stop):
    result = {}
    for arm in (('old', 'new') if index%2 == 0 else ('new', 'old')):
        path = out/name/arm
        if not verify:
            require(time.monotonic() < stop, 'run budget exhausted')
            evaluate(path, arm, name)
        result[arm] = evaluate(path, arm, name, verify=True)
    a, b = result['old']['score'], result['new']['score']
    result.update(delta=[z-y for y,z in zip(a,b)], outcome='win' if b>a else 'loss' if b<a else 'tie')
    if not verify:
        save(out/name/'pair.json', result)
    else:
        require(result == read(out/name/'pair.json'), name)
    print('VERIFIED', name, a, b, result['delta'], flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--maps', nargs='+')
    parser.add_argument('--verify', action='store_true')
    args = parser.parse_args()
    out = args.out.resolve()
    start = time.monotonic()
    if args.verify:
        manifest = read(out/'manifest.json')
        names = manifest['names']
    else:
        out.mkdir(parents=True, exist_ok=False)
        names = args.maps or sorted((p.stem for p in MAPS.glob('*.json')),
                                    key=lambda n: -len(read(MAPS/(n+'.json'))['daySteps']))
        require(len(set(names)) == len(names) and set(names) <= {p.stem for p in MAPS.glob('*.json')}, 'maps')
        manifest = dict(names=names, sources=source_record(names), start=datetime.now().astimezone().isoformat(),
                        python=sys.version, cmd=sys.argv, env={k:v for k,v in environment(out).items()
                        if k.startswith('TT_') or k=='PYTHONHASHSEED'}, TT_REAL_DAY=REAL_DAY, workers=WORKERS,
                        opponent_seed=20261214, solver_seed='packaged defaults, HEXA 1 + day, ALNS unmodified')
        save(out/'manifest.json', manifest)
    require(manifest['sources'] == source_record(names), 'source/fixture drift')
    failed, done = {}, {}
    with ThreadPoolExecutor(WORKERS) as pool:
        jobs = {pool.submit(pair, out, name, i, args.verify, start+1100): name for i,name in enumerate(names)}
        for item in as_completed(jobs):
            try:
                done[jobs[item]] = item.result()
            except Exception:
                failed[jobs[item]] = traceback.format_exc()
                print('FAILED', jobs[item], failed[jobs[item]], flush=True)
    require(manifest['sources'] == source_record(names), 'source/fixture drift during run')
    summary = dict(results={n: done[n] for n in sorted(done)}, errors=failed,
                   outcomes=dict(Counter(p['outcome'] for p in done.values())))
    if args.verify:
        require(summary == read(out/'summary.json'), 'summary mismatch')
    else:
        save(out/'summary.json', summary)
        save(out/'duration.json', dict(elapsed=time.monotonic()-start, end=datetime.now().astimezone().isoformat()))
    print('COMPLETE', len(done), 'maps', summary['outcomes'], 'failed', list(failed))
    require(not failed, 'see errors in summary')


if __name__ == '__main__':
    main()

"""Run the full-day position variant against an independently rerun 09/12 arbiter."""
import json
from pathlib import Path
import subprocess
import sys

from run_traffic import HERE, bench, compatible, configure
from bench import append, environment, read, require

solve_two = bench.solve


def solve(path, arm, name, cfg, day_data, past):
    d = day_data['day']
    if arm == 'old' or d + 1 == len(cfg['daySteps']):
        return solve_two(path, arm, name, cfg, day_data, past)
    # The original harness hard-codes exactly two finalists. Here retain the
    # same evidence for the optional third, without modifying the old harness.
    state = path / 'state'
    env = dict(environment(state), TT_REAL_DAY=str(bench.REAL_DAY))
    payload = dict(game_id=name, phase='day', x_history=past, responses=dict(
        config=dict(status=200, data=cfg), day=dict(status=200, data=day_data)))
    process = subprocess.run([sys.executable, '-B', str(bench.ARMS[arm])],
                             input=json.dumps(payload), text=True, capture_output=True, env=env, timeout=25)
    append(path/'output.jsonl', dict(day=d, code=process.returncode, stdout=process.stdout, stderr=process.stderr))
    process.check_returncode()
    info = json.loads((state/'arbiter.jsonl').read_text().splitlines()[-1])
    actions = json.loads(process.stdout)['actions']
    issues = [k for k in info if k.startswith(('bad_', 'err_')) or k == 'alns_state']
    require(info['day'] == d and info['pick'] and not issues, (d, issues))
    keys = {k for k, v in info.items() if isinstance(v, dict) and 'b0' in v}
    require(keys in ({'hexa', 'alns'}, {'hexa','alns','beam_hexa'}, {'hexa','alns','beam_alns'})
            and len(keys) == info['finalist_count'] and info['pick'] in keys, (d, keys))
    require(abs(info['continuation_seconds'] * len(keys) - 3.2) < 1e-8, 'continuation budget')
    hexa_file, = (state/'hexa_local/hexa').glob('*.json')
    proposals = dict(hexa=read(hexa_file)['days'][str(d)]['actions'],
                     alns=read(state/'alns'/name/f'sent-{d}.json')['actions'])
    for key, plan in proposals.items():
        require(plan == info[key]['actions'] == info['proposals'][key]['actions'], (d, key, 'proposal changed'))
        require(any(cmd >= 0 for route in plan for cmd in route), 'wait fallback')
    info['originals'] = proposals
    info['raw_next'] = {}
    for k in sorted(keys):
        require(info[k]['by'] and all('error' not in info['continuations'][k][engine]
                                      for engine in ('hexa','alns')), (d, k, 'missing continuation'))
        folder = f'd{d}_{k}'
        alns = state/'cont'/folder/f'{name}-cont-{k}'/f'sent-{d+1}.json'
        hexa, = (state/'hexa_local/cont'/folder).glob('*.json')
        plans = dict(alns=read(alns)['actions'], hexa=read(hexa)['days'][str(d+1)]['actions'])
        for engine, plan in plans.items():
            require(plan == info['continuations'][k][engine]['actions'] and
                    any(cmd >= 0 for route in plan for cmd in route), (d, k, engine, 'invalid continuation'))
        info['raw_next'][k] = plans
    return actions, info


def main():
    configure(HERE / 'position.py', [Path(__file__).resolve(), HERE/'position.py', HERE/'fullbeam.py'])
    bench.solve = solve
    compatible.run()


if __name__ == '__main__':
    main()

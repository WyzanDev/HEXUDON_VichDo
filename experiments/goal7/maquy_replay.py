"""(maquy variant) Serve the config with the recorded served `players` (env SERVED, default on); OTHERS=1 adds
opponent day-start cars as `others`; EXTRA adds solver flags. Prints per-day players the solver used.

Drive a packaged PvP solver through recorded 3-team matches, exactly as the online client calls it.

Usage: python experiments/goal7/pvp_package_replay.py <package bin> <case label>[,<label>...] [--time 27]
Each day: build the client payload (config, day observation with road_condition, x_history, solver_state), run the
package binary with JSON on stdin, check the actions, simulate the day, and form tomorrow's roads from our traffic
plus the recorded opponents' occupancy (frozen-opponent rule, as in pvp_eval.py). Prints the score and the solver's
own per-day seconds and wall seconds per call.
"""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments/goal7/pvp-workspace'))
from hexudon.models import Agent, Board  # noqa: E402
from hexudon.simulator import next_roads, simulate_day  # noqa: E402
from collections import Counter  # noqa: E402

CODEX = ROOT / 'artifacts/pvp-research-20261116'


def play(binary, label, seconds, *, log_dir=None):
    tag = label
    label, _, forced = label.partition('@')  # label@00011 forces the fleet roles (1 = tanker)
    if '/' in label:  # a case path relative to the project root, without .json
        case = json.loads((ROOT / f'{label}.json').read_text())
        label = Path(label).name
    else:
        case = json.loads((Path(os.environ.get('CASE_DIR', ROOT / 'artifacts/live-maquy-20261117/inputs')) / f'{label}.json').read_text())
    if forced:
        case['roles'] = [int(ch) for ch in forced]
    board = Board.from_json(case['config'])
    agents = board.initial_agents(case['roles'])
    history, x_history, state, brands, tc2, parts, timing, dump = [], [], None, set(), 0, 0, [], []
    for day, row in enumerate(case['rows']):
        roads = next_roads(board, history)
        observation = {'day': day, 'agents': [{'kind': int(a.kind), 'pos': a.pos, 'fuel': a.fuel} for a in agents],
                       'road_condition': {str(p): s for p, s in roads.items()}}
        served = dict(case['config'])
        if os.environ.get('SERVED', '1') == '1' and case.get('served_players') is not None:
            served['players'] = case['served_players']
        if os.environ.get('OTHERS'):
            observation['others'] = row['others']
        payload = {'game_id': label, 'responses': {'config': {'status': 200, 'data': served},
                                                   'day': {'status': 200, 'data': observation}},
                   'x_history': x_history, 'solver_state': None if os.environ.get('NO_STATE') else state}
        start = time.monotonic()
        timeout = seconds + 15 if log_dir is None else float(case['config']['daySeconds'][day])
        try:
            done = subprocess.run([str(binary), '--time', str(seconds), *os.environ.get('EXTRA', '').split()],
                                  input=json.dumps(payload), text=True, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired as error:
            if log_dir is not None:
                (log_dir / f'day{day}.stdout').write_bytes(error.stdout or b'')
                (log_dir / f'day{day}.stderr').write_bytes(error.stderr or b'')
            raise RuntimeError(f'{label} day {day}: solver timed out after {timeout}s') from error
        wall = time.monotonic() - start
        if log_dir is not None:
            (log_dir / f'day{day}.stdout').write_text(done.stdout)
            (log_dir / f'day{day}.stderr').write_text(done.stderr)
        if done.returncode != 0:
            raise RuntimeError(f'{label} day {day}: exit {done.returncode}: {done.stderr[-800:]}')
        # live streaming solvers print an early line first: the last stdout line holding "actions" is the final plan
        _lines = [l for l in done.stdout.splitlines() if l.strip() and '"actions"' in l]
        data = json.loads(_lines[-1] if _lines else done.stdout)
        actions = data['actions']
        result = simulate_day(board, agents, roads, actions, board.day_steps[day])
        validated_wall = time.monotonic() - start
        if os.environ.get('DUMP'):
            stalls = 0
            from hexudon.simulator import simulate_day as _sd
            frames = getattr(result, 'frames', None)
            dump.append({'day': day, 'start': [dict(kind=int(a.kind), pos=a.pos, fuel=a.fuel) for a in agents],
                         'end': [dict(kind=int(a.kind), pos=a.pos, fuel=a.fuel) for a in result.agents],
                         'actions': actions, 'roads': {str(k): v for k, v in roads.items()},
                         'types': len(result.brands), 'servings': result.servings})
        timing.append((round(data['diagnostics']['seconds'], 1), round(wall, 1), data['diagnostics'].get('players')))
        if os.environ.get('DIAG'):  # research: append per-day solver diagnostics (e.g. mc2) as JSON lines
            with open(os.environ['DIAG'], 'a') as fh:
                diagnostics = data['diagnostics']
                fields = ('mc2', 'mc', 'mla', 'hf', 'handoff', 'defer', 'live_budget', 'park')
                continuation = (data.get('solver_state') or {}).get('continuation')
                continuation_id = (sha256(json.dumps(continuation, sort_keys=True).encode()).hexdigest()
                                   if continuation is not None else None)
                fh.write(json.dumps({
                    'label': tag, 'day': day, 'seconds': diagnostics['seconds'], 'wall': wall,
                    'validated_wall': validated_wall,
                    'continuation': continuation is not None, 'continuation_sha256': continuation_id,
                    **{name: diagnostics.get(name) for name in fields},
                }, default=str) + '\n')
        x_history.append({'day': day, 'actions': actions, 'day_data': observation})
        state = data.get('solver_state')
        own_traffic = result.traffic
        mode = os.environ.get('OWN_TRAFFIC')  # research oracle (19/11): 'none' drops our traffic, 'notanker' drops our tankers'
        if mode == 'none':
            own_traffic = Counter()
        elif mode == 'notanker':
            fr = simulate_day(board, agents, roads, actions, board.day_steps[day], capture=True).frames
            tk = Counter()
            for k in range(len(fr) - 1):
                for a in fr[k]['agents']:
                    if a['type'] == 'refuel' and board.cells[a['cell']] == 1:
                        tk[a['cell']] += 1
            own_traffic = result.traffic - tk
        elif mode == 'nowait':  # drop only explicit wait commands spent on road cells
            wt = Counter()
            for car, cmds in zip(agents, actions):
                pos = car.pos
                for cmd in cmds:
                    if cmd < 0:
                        if board.cells[pos] == 1:
                            wt[pos] += -cmd
                    else:
                        pos = board.neighbor(pos, cmd)
            own_traffic = result.traffic - wt
        history.append(own_traffic + Counter({int(k): v for k, v in row['opponents'].items()}))
        agents = result.agents
        brands |= result.brands
        tc2 += len(result.brands)
        parts += result.servings
    if os.environ.get('DUMP'):
        Path(os.environ['DUMP']).mkdir(parents=True, exist_ok=True)
        (Path(os.environ['DUMP']) / f"{Path(tag).name.replace('@', '_')}.json").write_text(json.dumps({'label': label, 'config': case['config'], 'days': dump}))
    return tag, [len(brands), tc2, parts], timing, data.get('solver')


def main(argv):
    binary = Path(argv[0]).resolve()
    labels = argv[1].split(',')
    seconds = float(argv[argv.index('--time') + 1]) if '--time' in argv else 27.
    with ThreadPoolExecutor(int(__import__('os').environ.get('WORKERS', '3'))) as pool:
        for label, score, timing, solver in pool.map(lambda l: play(binary, l, seconds), labels):
            print(f'{label} {solver} SCORE {score} solver-seconds max {max(t[0] for t in timing)} '
                  f'wall max {max(t[1] for t in timing)} per-day {timing}', flush=True)


if __name__ == '__main__':
    main(sys.argv[1:])

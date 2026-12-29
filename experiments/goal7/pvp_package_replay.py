"""Drive a packaged PvP solver through recorded 3-team matches, exactly as the online client calls it.

Usage: python experiments/goal7/pvp_package_replay.py <package bin> <case label>[,<label>...] [--time 27]
Each day: build the client payload (config, day observation with road_condition, x_history, solver_state), run the
package binary with JSON on stdin, check the actions, simulate the day, and form tomorrow's roads from our traffic
plus the recorded opponents' occupancy (frozen-opponent rule, as in pvp_eval.py). Prints the score and the solver's
own per-day seconds and wall seconds per call.
"""
from concurrent.futures import ThreadPoolExecutor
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


def play(binary, label, seconds):
    case = json.loads((Path(os.environ.get('CASE_DIR', CODEX / 'inputs')) / f'{label}.json').read_text())
    board = Board.from_json(case['config'])
    agents = board.initial_agents(case['roles'])
    history, x_history, state, brands, tc2, parts, timing = [], [], None, set(), 0, 0, []
    for day, row in enumerate(case['rows']):
        roads = next_roads(board, history)
        observation = {'day': day, 'agents': [{'kind': int(a.kind), 'pos': a.pos, 'fuel': a.fuel} for a in agents],
                       'road_condition': {str(p): s for p, s in roads.items()}}
        payload = {'game_id': label, 'responses': {'config': {'status': 200, 'data': case['config']},
                                                   'day': {'status': 200, 'data': observation}},
                   'x_history': x_history, 'solver_state': None if os.environ.get('NO_STATE') else state}
        start = time.monotonic()
        done = subprocess.run([str(binary), '--time', str(seconds)], input=json.dumps(payload), text=True,
                              capture_output=True, timeout=seconds + 15)
        wall = time.monotonic() - start
        if done.returncode != 0:
            raise RuntimeError(f'{label} day {day}: exit {done.returncode}: {done.stderr[-800:]}')
        data = json.loads(done.stdout)
        actions = data['actions']
        result = simulate_day(board, agents, roads, actions, board.day_steps[day])
        timing.append((round(data['diagnostics']['seconds'], 1), round(wall, 1)))
        x_history.append({'day': day, 'actions': actions, 'day_data': observation})
        state = data.get('solver_state')
        history.append(result.traffic + Counter({int(k): v for k, v in row['opponents'].items()}))
        agents = result.agents
        brands |= result.brands
        tc2 += len(result.brands)
        parts += result.servings
    return label, [len(brands), tc2, parts], timing, data.get('solver')


def main(argv):
    binary = Path(argv[0]).resolve()
    labels = argv[1].split(',')
    seconds = float(argv[argv.index('--time') + 1]) if '--time' in argv else 27.
    with ThreadPoolExecutor(int(__import__('os').environ.get('WORKERS', '3'))) as pool:
        for label, score, timing, solver in pool.map(lambda l: play(binary, l, seconds), labels):
            print(f'{label} {solver} SCORE {score} solver-seconds max {max(t for t, _ in timing)} '
                  f'wall max {max(w for _, w in timing)} per-day {timing}', flush=True)


if __name__ == '__main__':
    main(sys.argv[1:])

"""Count patrol steps spent standing at zero fuel in harness reports (read-only).

Usage: python experiments/goal7/pvp_waits.py <arm>[,<arm>...] [suffix]
Reads artifacts/goal7/pvp-screen/<case>-<arm><suffix>.json (or Codex's fullmatch-topup for arm 'topup')
and re-simulates each day with the workspace simulator to get frames.
  wait   = steps a patrol stays on the same cell with 0 fuel and gets fuel back later that day
  strand = steps at 0 fuel with no refuel before the day ends
"""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'experiments/goal7/pvp-workspace'))
from hexudon.models import Agent, Board, Kind  # noqa: E402
from hexudon.simulator import simulate_day  # noqa: E402

CODEX = ROOT / 'artifacts/pvp-research-20261116'


def waits(case_path, report_path):
    case = json.loads(Path(case_path).read_text())
    board = Board.from_json(case['config'])
    report = json.loads(report_path.read_text())
    wait = strand = 0
    per_day = []
    for row in report['rows']:
        agents = [Agent(Kind(a['kind']), a['pos'], a['fuel']) for a in row['start_agents']]
        roads = {int(k): v for k, v in row['roads'].items()}
        result = simulate_day(board, agents, roads, row['actions'], board.day_steps[row['day']], capture=True)
        frames = result.frames
        day_wait = 0
        for i, a in enumerate(agents):
            if a.kind != Kind.PATROL:
                continue
            k = 1
            while k < len(frames):
                cur, prev = frames[k]['agents'][i], frames[k - 1]['agents'][i]
                if cur['fuel'] == 0 and cur['cell'] == prev['cell']:
                    start = k
                    while k < len(frames) and frames[k]['agents'][i]['fuel'] == 0:
                        k += 1
                    if k < len(frames):
                        wait += k - start; day_wait += k - start
                    else:
                        strand += k - start
                k += 1
        per_day.append(day_wait)
    return wait, strand, per_day


def main(argv):
    arms, suffix = argv[0].split(','), (argv[1] if len(argv) > 1 else '')
    cases = json.loads((CODEX / 'nine-map-topup-plan.json').read_text())['cases']
    for arm in arms:
        tw = ts = 0
        for case in cases:
            if arm == 'topup' and not suffix:
                path = CODEX / 'fullmatch-topup' / f"{case['label']}-native-topup.json"
            else:
                path = ROOT / 'artifacts/goal7/pvp-screen' / f"{case['label']}-{arm}{suffix}.json"
            w, s, days = waits(case['path'], path)
            tw += w; ts += s
            print(f"{arm}{suffix:4} {case['label'].split('_m', 1)[1][2:20]:18} wait {w:4d} strand {s:4d} days {days}")
        print(f'{arm}{suffix} TOTAL wait {tw} strand {ts}')


if __name__ == '__main__':
    main(sys.argv[1:])

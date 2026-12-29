"""Classify patrol steps spent standing without fuel in fetched multi-team replays (read-only).

Usage: python experiments/goal7/pvp_nofuel.py artifacts/pvp-br-luc-huy-vu-20261116 [team ...]

An episode is a run of consecutive steps where a patrol stays put with zero fuel. Classes:
  rescued   the team's tanker reaches the patrol later the same day (time lost waiting for a late tanker)
  stranded  no tanker reaches it before the day ends (no meeting; the patrol carries 0 fuel into tomorrow)
Also reported: episodes that start at step 0 (patrol began the day empty, i.e. a handoff failure).
"""
from collections import defaultdict
import json
from pathlib import Path
import sys


def main(argv):
    root, teams = Path(argv[0]), argv[1:] or ['huy', 'vu', 'luc']
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        days = json.loads((folder / 'replay.json').read_text())['data']['replay']['days']
        out = {}
        for team in teams:
            s = defaultdict(int)
            for day in days:
                fr = next(t for t in day['teams'] if t['team_id'] == team)['frames']
                tankers = [i for i, a in enumerate(fr[0]['agents']) if a['type'] == 'refuel']
                for i, a in enumerate(fr[0]['agents']):
                    if a['type'] != 'patrol':
                        continue
                    if a['fuel'] == 0:
                        s['empty_at_start'] += 1
                    k = 1
                    while k < len(fr):
                        cur = fr[k]['agents'][i]
                        if cur['fuel'] == 0 and cur['cell'] == fr[k - 1]['agents'][i]['cell']:
                            start = k
                            while k < len(fr) and fr[k]['agents'][i]['fuel'] == 0:
                                k += 1
                            length = k - start
                            rescued = k < len(fr)  # fuel came back, i.e. a tanker met it
                            s['rescued_steps' if rescued else 'stranded_steps'] += length
                            s['episodes'] += 1
                            if start == 1:
                                s['from_day_start_steps'] += length
                        k += 1
            out[team] = dict(s)
        print(folder.name.split('_m', 1)[1][2:24].ljust(22),
              '  '.join(f"{t}: rescued {v.get('rescued_steps', 0):3d} stranded {v.get('stranded_steps', 0):3d} "
                        f"dayStartEmpty {v.get('empty_at_start', 0):2d}" for t, v in out.items()))


if __name__ == '__main__':
    main(sys.argv[1:])

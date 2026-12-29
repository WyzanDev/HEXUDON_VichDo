"""Accuracy of next-day road-state forecasts on fetched multi-team matches (read-only).

Usage: python experiments/goal7/pvp_forecast.py artifacts/pvp-br-luc-huy-vu-20261116 [team] [players]

Uses only information available to `team` at the start of day d+1's planning... except the oracle row.
  own/N     current offline rule: own stopped steps of days d, d-1 divided by N (opponents ignored)
  persist   tomorrow's state = today's state (served by the server)
  own+inf   today's state implies opponents' 2-day total lies in an interval; assume opponents repeat
            the inferred per-day average, add own counts of days d, d-1, divide by N
  oracle    true totals of all teams (upper reference)
Reports cell-day accuracy and the share of truly busy/jammed cells forecast as clear (missed jams).
With `players` > 3 the opponent counts are scaled to mimic more teams (crude stress test).
"""
from collections import Counter
import json
from pathlib import Path
import sys


def state(total, n, busy, jam):
    v = total / n
    return 2 if v >= jam else 1 if v >= busy else 0


def counts(team, cells):
    c = Counter()
    fr = team['frames']
    for a, b in zip(fr, fr[1:]):
        for x, y in zip(a['agents'], b['agents']):
            if cells[x['cell']] == 1:  # simulator rule: occupancy at the start of every step
                c[x['cell']] += 1
    return c


def main(argv):
    root, me = Path(argv[0]), (argv[1] if len(argv) > 1 else 'huy')
    stats = {k: [0, 0, 0, 0] for k in ('own/N', 'persist', 'own+inf', 'oracle')}  # right, total, missed, congested
    for f in sorted(p for p in root.iterdir() if p.is_dir()):
        c = json.loads((f / 'config.json').read_text())
        cells = [x for r in c['map']['cells'] for x in r]
        n, busy, jam = c['players'], c['busyThreshold'], c['jammedThreshold']
        days = json.loads((f / 'replay.json').read_text())['data']['replay']['days']
        own = [counts(next(t for t in d['teams'] if t['team_id'] == me), cells) for d in days]
        allc = [sum((counts(t, cells) for t in d['teams']), Counter()) for d in days]
        served = [{int(k): v for k, v in d['road_condition'].items()} for d in days]
        roads = [p for p, t in enumerate(cells) if t == 1]
        for d in range(1, len(days) - 1):  # forecast day d+1 at the end of day d
            truth = served[d + 1]
            for p in roads:
                true = truth.get(p, 0)
                o2 = own[d][p] + own[d - 1][p]
                # opponents' total over days d-1, d-2 from today's served state: [lo, hi) of avg band
                s = served[d].get(p, 0)
                lo = (0, busy, jam)[s] * n
                own_prev = own[d - 1][p] + (own[d - 2][p] if d >= 2 else 0)
                opp_two = max(0, lo - own_prev)  # lower edge: conservative but not zero
                if s:  # inside the band, take the band's lower edge plus a half unit
                    opp_two += n / 2
                opp_day = opp_two / (2 if d >= 2 else 1)
                guesses = {'own/N': state(o2, n, busy, jam), 'persist': s,
                           'own+inf': state(o2 + 2 * opp_day, n, busy, jam),
                           'oracle': state(allc[d][p] + allc[d - 1][p], n, busy, jam)}
                for k, g in guesses.items():
                    st = stats[k]
                    st[0] += g == true; st[1] += 1
                    if true:
                        st[3] += 1; st[2] += g == 0
    for k, (right, total, missed, congested) in stats.items():
        print(f'{k:8} accuracy {right / total:.1%}  congested cells forecast clear {missed}/{congested} '
              f'({missed / max(congested, 1):.0%})')


if __name__ == '__main__':
    main(sys.argv[1:])

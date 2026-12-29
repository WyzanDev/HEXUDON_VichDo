"""Collect the headline numbers of the goal7 diagnosis from the files the other scripts wrote.

Usage: .venv/bin/python experiments/goal7/summary.py  > artifacts/goal7/headline.txt
"""
from __future__ import annotations

import glob
import json

from common import LIVE_TOTALS, MAPS, OUT

OFFLINE = {'Q01': 665, 'Q03': 741, 'Q04': 683, 'Q06': 822, 'Q07': 896, 'Q08': 750, 'Q09': 772, 'Q10': 760}


def table(title, pattern, key=lambda d: d['score']):
    rows = {}
    for path in sorted(glob.glob(str(OUT / pattern))):
        name = path.split('/')[-1][:-5]
        variant, q = name.rsplit('-', 1)
        rows.setdefault(variant, {})[q] = key(json.loads(open(path).read()))
    print('\n' + title)
    print('variant  | ' + ' '.join(f'{q:>9s}' for q in MAPS) + ' | servings on maps run (live on the same maps) | type-days lost')
    for variant, scores in rows.items():
        cells = ' '.join(f"{scores[q][2]:4d}({scores[q][2] - LIVE_TOTALS[q]:+3d})" if q in scores else '        -' for q in MAPS)
        total = sum(s[2] for s in scores.values())
        live = sum(LIVE_TOTALS[q] for q in scores)
        lost = sum((200 if q in ('Q01', 'Q03', 'Q04') else 150) - s[1] for q, s in scores.items())
        print(f'{variant:8s} | {cells} | {total} ({live}) {total - live:+d} | {lost}')


def main():
    print('live     | ' + ' '.join(f'{LIVE_TOTALS[q]:9d}' for q in MAPS) + f' | {sum(LIVE_TOTALS.values())}')
    print('offline  | ' + ' '.join(f'{OFFLINE[q]:9d}' for q in MAPS) + f' | {sum(OFFLINE.values())}')
    g = json.loads((OUT / 'decomposition.json').read_text())['groups']
    a = g['all']['all']
    print('\nDECOMPOSITION (servings, 80 days): gap', a['gap'], '= live same-day shortfall', a['live_short'],
          '- offline same-day shortfall', a['off_short'], '+ day-start state', a['state'],
          '(roads', a['roads'], '+ positions', a['positions'], ')')
    print('  days with every patrol solved exactly: live', a['exact_L'], 'offline', a['exact_O'], 'of', a['days'])
    print('  clear-road room (T on clear roads - T): live', a['clear_L'], 'offline', a['clear_O'])
    print('  live shortfall: closable by one patrol on held fuel', a['short_no_tanker_L'], '/ needs the tanker',
          a['short_needs_tanker_L'], '; offline', a['short_no_tanker_O'], '/', a['short_needs_tanker_O'])
    print('  simulator-checked same-day gains on the saved plans: tanker-free single-patrol swap live',
          a['swap_L'], 'offline', a['swap_O'], '; exact_routes.refine on every day live', a['refine_L'],
          'offline', a['refine_O'])
    for name in ('by_bucket', 'by_day', 'by_map'):
        print('  ' + name + ': ' + '; '.join(
            f"{k}: gap {v['gap']:+d} = {v['live_short']} - {v['off_short']} + {v['state']:+d} "
            f"(roads {v['roads']:+.1f}, pos {v['positions']:+.1f})" for k, v in g[name].items()))
    joint = {}
    for path in sorted(glob.glob(str(OUT / 'joint/*.json'))):
        d = json.loads(open(path).read())
        joint[d['map']] = d['days']
    if joint:
        print('\nJOINT COLUMNS (same-day, fixed tanker, simulator-checked): gain per map',
              {q: sum(r['gain'] for r in rows) for q, rows in joint.items()},
              'total', sum(r['gain'] for rows in joint.values() for r in rows),
              '| days <= 140 steps', sum(r['gain'] for rows in joint.values() for r in rows if r['steps'] <= 140),
              '| days > 140', sum(r['gain'] for rows in joint.values() for r in rows if r['steps'] > 140),
              '| max seconds per day', max(r['seconds'] for rows in joint.values() for r in rows))
    table('RANK PROBE: live planner, end-of-day choice by forecast congestion (whole matches)', 'rank_probe/*.json')
    table('TOLL PROBE: live planner, router toll on busy/jammed cells (whole matches)', 'toll_probe/*.json')
    table('BEAM ABLATION: cold cross-day beam, width x congestion term (whole matches)', 'beam_ablation/*.json')
    table('RECEDING BEAM: width 4, lookahead horizon 0/1/2 days (whole matches)', 'receding_beam/*.json')
    worst = {}
    for path in sorted(glob.glob(str(OUT / 'receding_beam/*.json'))):
        d = json.loads(open(path).read())
        key = f"w{d['width']}h{d['horizon']}"
        worst[key] = max(worst.get(key, 0), d['max_day_seconds'])
    print('  slowest day, seconds (one pinned core, other jobs running):', worst)


if __name__ == '__main__':
    main()

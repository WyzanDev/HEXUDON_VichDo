"""Same-state effect of F's step and candidate acceptance guards, from the saved stage traces.

Input: artifacts/goal7/f_stage_trace/*.json (written by f_stage_trace.py on F's own day-start states).
For each day, `pre` is the plan entering independent_columns.refine and `post` the plan it returned,
both on the same day-start state; a guard that rejects F's fleet on that day would keep `pre`.
Only same-day quantities are counted. The match-level difference between W95 and F also contains the
effect of the changed end states on later days, which these traces cannot split by day.

Output: artifacts/goal7/f_guards.json and stdout.
"""
import json
from collections import defaultdict

from f_common import LABELS, ROOT

TRACE = ROOT / 'artifacts/goal7/f_stage_trace'
KEY_FIELDS = ('cum_types', 'day_types', 'servings', 'access', 'patrol_fuel')


def worse(post, pre):
    """Cover values are (missed without refuel, missed with one refuel, exact); lower is better."""
    return (post[1], post[0]) > (pre[1], pre[0])


def patrol_fuel(entry):
    return [a[2] for a in entry['agents'] if a[0] == 0]


GUARDS = {
    'G0 strict servings gain': lambda r: r['gain'] <= 0,
    'G1 cover not worse (next<=95)': lambda r: (r['next'] and r['next'] <= 95 and r['cover'][0] and r['cover'][1]
                                                and worse(r['cover'][1], r['cover'][0])),
    'G1b cover not worse (next<=140)': lambda r: (r['next'] and r['cover'][0] and r['cover'][1]
                                                  and worse(r['cover'][1], r['cover'][0])),
    'G2 min patrol fuel not lower (next<=105)': lambda r: (r['next'] and r['next'] <= 105
                                                          and min(r['fuel'][1]) < min(r['fuel'][0])),
    'G3 skip F when next<=105': lambda r: bool(r['next']) and r['next'] <= 105,
    'G3b skip F when next<=95': lambda r: bool(r['next']) and r['next'] <= 95,
}


def main():
    rows = []
    for label in LABELS:
        trace = json.loads((TRACE / f'{label}.json').read_text())
        for day in sorted(trace, key=int):
            t = trace[day]
            pre, post = t['pre'], t['post']
            reason = next((KEY_FIELDS[k] for k, (a, b) in enumerate(zip(pre['key'], post['key'])) if a != b), None)
            rows.append({
                'map': label, 'day': t['day'], 'steps': t['steps'], 'next': t['next_steps'],
                'reproduced': t['reproduced'], 'changed': t['changed'], 'reason': reason,
                'gain': post['servings'] - pre['servings'],
                'types': [len(pre['brands']), len(post['brands'])],
                'fuel': [patrol_fuel(pre), patrol_fuel(post)],
                'fuel_limit': t['fuel_limit'],
                'cover': [pre.get('cover'), post.get('cover')],
                'final_servings': t['final']['servings'], 'post_equals_final': t['post_equals_final'],
                'stage_seconds': round(t['stage_seconds'], 3), 'cover_seconds': round(t['cover_seconds'], 3),
                'cover_states': t['cover_states'],
            })
    changed = [r for r in rows if r['changed']]
    print('days traced', len(rows), 'reproduced', sum(r['reproduced'] for r in rows), 'changed', len(changed))
    print('reason for acceptance', dict(sorted(defaultdict(int, {k: sum(r['reason'] == k for r in changed)
                                                                for k in KEY_FIELDS}).items())))
    hist = defaultdict(int)
    for r in changed:
        hist[r['gain']] += 1
    print('direct gain histogram over changed days', dict(sorted(hist.items())))
    per_map = {}
    for label in LABELS:
        mine = [r for r in rows if r['map'] == label]
        ch = [r for r in mine if r['changed']]
        per_map[label] = {
            'changed_days': [r['day'] for r in ch], 'direct_gain': sum(r['gain'] for r in ch),
            'gain_days': {r['day']: r['gain'] for r in ch if r['gain']},
            'patrol_fuel_delta_sum': sum(sum(r['fuel'][1]) - sum(r['fuel'][0]) for r in ch),
            'stage_seconds_max': max(r['stage_seconds'] for r in mine),
            'stage_seconds_mean': round(sum(r['stage_seconds'] for r in mine) / len(mine), 3),
        }
        print(label, per_map[label])
    buckets = defaultdict(lambda: [0, 0, 0])
    for r in changed:
        b = ('day<=105' if r['steps'] <= 105 else 'day106-160' if r['steps'] <= 160 else 'day>160',
             'next<=105' if r['next'] and r['next'] <= 105 else 'next>105' if r['next'] else 'last day')
        buckets[b][0] += 1
        buckets[b][1] += r['gain']
        buckets[b][2] += sum(r['fuel'][1]) - sum(r['fuel'][0])
    print('bucket (day length, next length): [changed days, direct gain, patrol fuel delta]')
    for b, v in sorted(buckets.items()):
        print(' ', b, v)
    total_old = sum(r['gain'] for r in changed if r['map'].startswith('old'))
    total_new = sum(r['gain'] for r in changed if r['map'].startswith('new'))
    print('direct gain old', total_old, 'new', total_new)
    guards = {}
    for name, rejects in GUARDS.items():
        hit = [r for r in changed if rejects(r)]
        guards[name] = {
            'rejected': [(r['map'], r['day'], r['gain']) for r in hit],
            'direct_gain_lost_old': sum(r['gain'] for r in hit if r['map'].startswith('old')),
            'direct_gain_lost_new': sum(r['gain'] for r in hit if r['map'].startswith('new')),
            'changes_rejected': len(hit),
        }
        print(f"\n{name}: rejects {len(hit)}/{len(changed)} changes; direct gain lost old "
              f"{guards[name]['direct_gain_lost_old']}/{total_old} new {guards[name]['direct_gain_lost_new']}/{total_new}")
        print('  ', [(r['map'], r['day']) for r in hit if r['map'] in ('old-Q01', 'new-Q01', 'new-Q04')])
    cover_days = [r for r in rows if r['cover'][0] is not None]
    print('\ncover evaluation, seconds per state: mean',
          round(sum(r['cover_seconds'] for r in cover_days) / sum(r['cover_states'] for r in cover_days), 3),
          'max day', max(r['cover_seconds'] for r in cover_days))
    (ROOT / 'artifacts/goal7/f_guards.json').write_text(json.dumps(
        {'rows': rows, 'per_map': per_map, 'buckets': {str(k): v for k, v in buckets.items()},
         'direct_gain': {'old': total_old, 'new': total_new}, 'guards': guards}, indent=1))


if __name__ == '__main__':
    main()

"""Start-of-day state on each lost type-day, W95 versus F, from saved rows. Output: artifacts/goal7/f_lost_days.json."""
import json

from f_common import ROOT, baseline_path, f_path, load

LOST = {'old-Q01': [5], 'new-Q01': [7], 'new-Q04': [5]}
out = {}
for label, days in LOST.items():
    a, f = load(baseline_path(label)), load(f_path(label))
    for day in days:
        for back in (2, 1, 0):
            d = day - back
            ra, rf = a['rows'][d], f['rows'][d]
            roads_a, roads_f = ra['roads'], rf['roads']
            diff = {p: [roads_a[p], roads_f[p]] for p in roads_a if roads_a[p] != roads_f[p]}
            item = {
                'steps': ra['steps'],
                'start': {'W95': [[x['kind'], x['pos'], x['fuel']] for x in ra['start_agents']],
                          'F': [[x['kind'], x['pos'], x['fuel']] for x in rf['start_agents']]},
                'road_levels': {'W95': [sum(v == k for v in roads_a.values()) for k in (0, 1, 2)],
                                'F': [sum(v == k for v in roads_f.values()) for k in (0, 1, 2)]},
                'roads_differing': len(diff), 'roads_worse_in_F': sum(y > x for x, y in diff.values()),
                'roads_better_in_F': sum(y < x for x, y in diff.values()),
                'types': [len(ra['brands']), len(rf['brands'])], 'parts': [ra['parts'], rf['parts']],
                'missing': [ra['missing_brands'], rf['missing_brands']],
                'team_cover': [ra['diagnostics']['team_cover'], rf['diagnostics']['team_cover']],
                'cover_handoff': [{k: v for k, v in r['diagnostics']['cover_handoff'].items() if k != 'marks'}
                                  for r in (ra, rf)],
                'handoff': [ra['diagnostics']['handoff'], rf['diagnostics']['handoff']],
                'independent': {k: rf['diagnostics']['independent_columns'].get(k)
                                for k in ('accepted', 'raw_count', 'highest_actual_score', 'pool_sizes')},
            }
            out[f'{label} day{d}'] = item
            print(f"\n== {label} day {d} (steps {ra['steps']}) types {item['types']} parts {item['parts']} missing {item['missing']}")
            print('  start W95', item['start']['W95'])
            print('  start F  ', item['start']['F'])
            print('  road levels free/busy/jam W95', item['road_levels']['W95'], 'F', item['road_levels']['F'],
                  'differ', item['roads_differing'], 'worse in F', item['roads_worse_in_F'], 'better', item['roads_better_in_F'])
            for name in ('team_cover', 'cover_handoff', 'handoff'):
                for arm, value in zip(('W95', 'F'), item[name]):
                    text = json.dumps(value)
                    print(f'  {name} {arm}:', text[:420])
            print('  independent', item['independent'])
(ROOT / 'artifacts/goal7/f_lost_days.json').write_text(json.dumps(out, indent=1))

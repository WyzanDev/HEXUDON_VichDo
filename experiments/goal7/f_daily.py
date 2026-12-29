"""Per-day W95 versus F table from saved rows. Output: artifacts/goal7/f_daily.json and stdout."""
import json
import sys

from f_common import LABELS, ROOT, baseline_path, f_path, load, patrol_fuel, positions

out = {}
for label in LABELS:
    a, f = load(baseline_path(label)), load(f_path(label))
    assert a['manifest']['fixture_sha256'] == f['manifest']['fixture_sha256'], label
    assert a['manifest']['seed'] == f['manifest']['seed'], label
    rows = []
    diverged = None
    for ra, rf in zip(a['rows'], f['rows']):
        same_start = ra['start_agents'] == rf['start_agents'] and ra['roads'] == rf['roads']
        same_actions = ra['actions'] == rf['actions']
        if diverged is None and not same_actions:
            diverged = ra['day']
        ic = rf['diagnostics']['independent_columns']
        da, df = ra['diagnostics'], rf['diagnostics']
        rows.append({
            'day': ra['day'], 'steps': ra['steps'], 'same_start': same_start, 'same_actions': same_actions,
            'types': [len(ra['brands']), len(rf['brands'])], 'parts': [ra['parts'], rf['parts']],
            'missing': [ra['missing_brands'], rf['missing_brands']],
            'start_fuel': [patrol_fuel(ra['start_agents']), patrol_fuel(rf['start_agents'])],
            'end_fuel': [patrol_fuel(ra['agents']), patrol_fuel(rf['agents'])],
            'end_pos': [positions(ra['agents']), positions(rf['agents'])],
            'seconds': [round(ra['planning_seconds'] + ra['validation_seconds'], 2),
                        round(rf['planning_seconds'] + rf['validation_seconds'], 2)],
            'budget': rf['budget'],
            'ic': {k: ic.get(k) for k in ('status', 'accepted', 'raw_count', 'scheduler_calls', 'rejected_replay',
                                           'highest_actual_score', 'pool_sizes', 'elapsed_seconds', 'timeouts')},
            'base_score': [da['base_score'], df['base_score']],
            'selected_score': [da['selected_score'], df['selected_score']],
            'handoff': [da['handoff'].get('status'), df['handoff'].get('status')],
            'handoff_chosen': [da['handoff'].get('chosen'), df['handoff'].get('chosen')],
            'cover_handoff': [da['cover_handoff'].get('status'), df['cover_handoff'].get('status')],
            'cover_changed': [da['cover_handoff'].get('changed'), df['cover_handoff'].get('changed')],
            'exact': [da['exact_routes'].get('status'), df['exact_routes'].get('status')],
        })
    out[label] = {'final': [a['final'], f['final']], 'first_divergence': diverged, 'rows': rows,
                  'fuel_limit': None}
(ROOT / 'artifacts/goal7').mkdir(parents=True, exist_ok=True)
(ROOT / 'artifacts/goal7/f_daily.json').write_text(json.dumps(out, indent=1))

for label, item in out.items():
    print(f"\n== {label} W95 {item['final'][0]} F {item['final'][1]} first divergence day {item['first_divergence']}")
    print('day steps start act  types  parts  dP  fuelsumEnd(W/F)  ic_acc ic_s  sec(W/F)  handoff/cover(F)')
    for r in item['rows']:
        print(f"{r['day']:>2} {r['steps']:>4} {'=' if r['same_start'] else 'x':>3} {'=' if r['same_actions'] else 'x':>3} "
              f"{r['types'][0]:>3}/{r['types'][1]:<3} {r['parts'][0]:>3}/{r['parts'][1]:<3} {r['parts'][1]-r['parts'][0]:>+3} "
              f"{sum(r['end_fuel'][0]):>5}/{sum(r['end_fuel'][1]):<5} {r['ic']['accepted']!s:>3} "
              f"{(r['ic']['elapsed_seconds'] or 0):>5.2f} {r['seconds'][0]:>6}/{r['seconds'][1]:<6} "
              f"{r['handoff'][1]} | {r['cover_handoff'][1]} ch={r['cover_changed'][1]} "
              f"miss={r['missing'][0]}/{r['missing'][1]}")

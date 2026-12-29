"""Brands missed per day vs the best team (live replays, 19/11): for each day, brands vu took that we did not,
with each brand's number of shops (rarity) and its nearest-shop distance from our nearest patrol at day start."""
import json, sys
from collections import Counter, defaultdict
d = json.load(open(sys.argv[1])); ref, ours = sys.argv[2], sys.argv[3]
c = d['map_config']; W = c['map']['width']
brand = {s['pos']: s['brand'] for s in c['spots'] if s['stocks'] > 0}
count = Counter(brand.values())
def cube(p):
    r, q = divmod(p, W); x = q - (r - (r & 1)) // 2; return x, r, -x - r
def dist(a, b):
    (x1, y1, z1), (x2, y2, z2) = cube(a), cube(b); return max(abs(x1 - x2), abs(y1 - y2), abs(z1 - z2))
def taken(tm):
    return {brand[e['pos']] for fr in tm['frames'] for e in fr['collection_events'] if e['pos'] in brand}
summary = defaultdict(int)
for di, day in enumerate(d['replay']['days']):
    t = {tm['team_id']: tm for tm in day['teams']}
    miss = taken(t[ref]) - taken(t[ours])
    if not miss:
        continue
    pats = [a['cell'] for a in t[ours]['frames'][0]['agents'] if a['type'] == 'patrol']
    info = []
    for b in sorted(miss):
        near = min(dist(p, s) for p in pats for s, bb in brand.items() if bb == b)
        info.append(f"b{b}(shops {count[b]}, {near} hex)")
        summary['rare' if count[b] == 1 else 'common'] += 1
    print(f"  day {di}: missing {len(miss)}: " + ', '.join(info))
print('  totals:', dict(summary), '| brands with 1 shop on map:', sum(1 for v in count.values() if v == 1), 'of', len(count))

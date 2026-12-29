"""Which part of the day-start state explains each lost type-day: patrol cells, fuel, or roads.

For each lost day L, the saved W95 and F day-start states are mixed (patrol cells and fuel on hand from
one arm, road statuses from the other; F cells with W95 fuel) and scored with team_cover.evaluate as in
choose_handoff. For each brand F missed, the fastest time from every patrol to a stocked spot of that
brand is reported under both arms. Saved rows only; no planner is run.

Usage: F_SNAPSHOT=<copy of snapshots/independent-F> python f_lost_swap.py
Output: artifacts/goal7/f_lost_swap.json
"""
import json
import os
from pathlib import Path
import sys

from f_common import ROOT, baseline_path, f_path, load

SNAPSHOT = Path(os.environ['F_SNAPSHOT']).resolve()
sys.path.insert(0, str(SNAPSHOT))
sys.dont_write_bytecode = True

from hexudon.hybrid import CachedRouter  # noqa: E402
from hexudon.models import Agent, Board, Kind  # noqa: E402
from hexudon.research_v3 import DEFAULT_SEARCH  # noqa: E402
from hexudon.team_cover import evaluate, fuel_on_hand  # noqa: E402

from f_stage_trace import fixtures  # noqa: E402

LOST = {'old-Q01': 5, 'new-Q01': 7, 'new-Q04': 5}


def parts(board, row):
    agents = [Agent(Kind(a['kind']), a['pos'], a['fuel']) for a in row['start_agents']]
    patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
    tankers = [i for i, a in enumerate(agents) if a.kind == Kind.REFUEL]
    have = fuel_on_hand(board, agents, patrols, tankers)
    roads = {int(p): v for p, v in row['roads'].items()}
    return agents, patrols, tankers, [agents[i].pos for i in patrols], [have[i] for i in patrols], roads


def score(board, steps, cells, fuel, roads):
    values = evaluate(board, CachedRouter(board, roads), steps, [list(zip(cells, fuel))],
                      states=DEFAULT_SEARCH['team_cover_states'],
                      nodes=min(DEFAULT_SEARCH['team_cover_nodes'], 1500), max_drop=12)
    return list(values[0]) if values else None


def main():
    table = fixtures()
    out = {}
    for label, day in LOST.items():
        board = Board.from_json(json.loads(Path(table[label]).read_text()))
        steps = board.day_steps[day]
        a_row, f_row = load(baseline_path(label))['rows'][day], load(f_path(label))['rows'][day]
        aa, ap, at, ac, af, ar = parts(board, a_row)
        fa, fp, ft, fc, ff, fr = parts(board, f_row)
        mixes = {
            'W95 cells+fuel, W95 roads': score(board, steps, ac, af, ar),
            'F cells+fuel, F roads': score(board, steps, fc, ff, fr),
            'F cells+fuel, W95 roads': score(board, steps, fc, ff, ar),
            'W95 cells+fuel, F roads': score(board, steps, ac, af, fr),
            'F cells, W95 fuel, F roads': score(board, steps, fc, af, fr),
            'F cells, full fuel, F roads': score(board, steps, fc, [board.fuel_limit] * len(fc), fr),
            'W95 cells, F fuel, W95 roads': score(board, steps, ac, ff, ar),
        }
        missed = sorted(set(f_row['missing_brands']) | set(a_row['missing_brands']))
        reach = {}
        for arm, cells, roads in (('W95', ac, ar), ('F', fc, fr)):
            router = CachedRouter(board, roads)
            reach[arm] = {}
            for brand in missed:
                spots = [p for p, s in board.spots.items() if s.brand == brand and s.stocks > 0]
                times = []
                for cell in cells:
                    best = None
                    for p in spots:
                        r = router.route(cell, p) if p != cell else None
                        t = 0 if p == cell else (r.time if r else None)
                        if t is not None and (best is None or t < best[0]):
                            best = (t, r.fuel if r else 0)
                    times.append(best)
                reach[arm][brand] = times
        prev = day - 1
        a_prev, f_prev = load(baseline_path(label))['rows'][prev], load(f_path(label))['rows'][prev]
        out[label] = {
            'lost_day': day, 'steps': steps, 'fuel_limit': board.fuel_limit,
            'types': [len(a_row['brands']), len(f_row['brands'])],
            'missing': {'W95': a_row['missing_brands'], 'F': f_row['missing_brands']},
            'cells': {'W95': ac, 'F': fc}, 'fuel_on_hand': {'W95': af, 'F': ff},
            'raw_patrol_fuel': {'W95': [aa[i].fuel for i in ap], 'F': [fa[i].fuel for i in fp]},
            'tanker': {'W95': [aa[i].pos for i in at], 'F': [fa[i].pos for i in ft]},
            'roads_busy_jammed': {'W95': [sum(v == 1 for v in ar.values()), sum(v == 2 for v in ar.values())],
                                  'F': [sum(v == 1 for v in fr.values()), sum(v == 2 for v in fr.values())]},
            'roads_differ': sum(ar[p] != fr[p] for p in ar), 'roads_worse_in_F': sum(fr[p] > ar[p] for p in ar),
            'cover_mixes': mixes,
            'time_fuel_to_missed_brand': reach,
            'previous_day': {'day': prev, 'steps': board.day_steps[prev],
                             'parts': [a_prev['parts'], f_prev['parts']],
                             'types': [len(a_prev['brands']), len(f_prev['brands'])]},
        }
        print(json.dumps({label: out[label]}, indent=None)[:3000], '\n')
    (ROOT / 'artifacts/goal7/f_lost_swap.json').write_text(json.dumps(out, indent=1))


if __name__ == '__main__':
    main()

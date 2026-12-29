"""Day-start state quality of W95 and F, from saved rows only.

For every map and every day d+1 of at most COVER_LIMIT steps, the saved day-start state of each arm
(patrol cells, fuel on hand, tanker cell, actual road statuses) is scored with the existing next-day
cover evaluation (team_cover.evaluate: brands missed without refuel, with one refuel, exact flag), using
the same parameters as team_cover.choose_handoff. The arm's actual brand count on day d+1 is reported
next to it. No planner is run.

Usage: F_SNAPSHOT=<copy of snapshots/independent-F> python f_endstate.py
Output: artifacts/goal7/f_endstate.json
"""
import json
import os
from pathlib import Path
import sys

from f_common import LABELS, ROOT, baseline_path, f_path, load

SNAPSHOT = Path(os.environ['F_SNAPSHOT']).resolve()
sys.path.insert(0, str(SNAPSHOT))
sys.dont_write_bytecode = True

from hexudon.hybrid import CachedRouter  # noqa: E402
from hexudon.models import Agent, Board, Kind  # noqa: E402
from hexudon.research_v3 import DEFAULT_SEARCH  # noqa: E402
from hexudon.team_cover import evaluate, fuel_on_hand  # noqa: E402

from f_stage_trace import fixtures  # noqa: E402  (imports the same snapshot)

COVER_LIMIT = 140


def state(board, row):
    agents = [Agent(Kind(a['kind']), a['pos'], a['fuel']) for a in row['start_agents']]
    patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
    tankers = [i for i, a in enumerate(agents) if a.kind == Kind.REFUEL]
    have = fuel_on_hand(board, agents, patrols, tankers)
    return agents, patrols, tankers, [(agents[i].pos, have[i]) for i in patrols]


def main():
    options = DEFAULT_SEARCH
    table = fixtures()
    out = {}
    for label in LABELS:
        board = Board.from_json(json.loads(Path(table[label]).read_text()))
        arms = {'W95': load(baseline_path(label))['rows'], 'F': load(f_path(label))['rows']}
        rows = []
        for d in range(1, len(board.day_steps)):
            steps = board.day_steps[d]
            item = {'day': d, 'steps': steps, 'prev_steps': board.day_steps[d - 1]}
            for arm, saved in arms.items():
                row = saved[d]
                agents, patrols, tankers, fleet = state(board, row)
                roads = {int(p): v for p, v in row['roads'].items()}
                value = None
                if steps <= COVER_LIMIT:
                    values = evaluate(board, CachedRouter(board, roads), steps, [fleet],
                                      states=options['team_cover_states'],
                                      nodes=min(options['team_cover_nodes'], 1500), max_drop=12)
                    value = list(values[0]) if values else None
                item[arm] = {
                    'cover': value, 'types': len(row['brands']), 'missing': row['missing_brands'],
                    'parts': row['parts'],
                    'patrol_fuel': [agents[i].fuel for i in patrols],
                    'fuel_on_hand': [f for _, f in fleet],
                    'patrol_pos': [agents[i].pos for i in patrols],
                    'tanker_pos': [agents[i].pos for i in tankers],
                    'roads_busy_jammed': [sum(v == 1 for v in roads.values()), sum(v == 2 for v in roads.values())],
                }
            ra, rf = arms['W95'][d]['roads'], arms['F'][d]['roads']
            item['roads_differ'] = sum(ra[p] != rf[p] for p in ra)
            item['roads_worse_in_F'] = sum(rf[p] > ra[p] for p in ra)
            rows.append(item)
            print(label, d, steps, 'W95', item['W95']['cover'], item['W95']['types'], sum(item['W95']['fuel_on_hand']),
                  '| F', item['F']['cover'], item['F']['types'], sum(item['F']['fuel_on_hand']),
                  'roads differ', item['roads_differ'], 'worse in F', item['roads_worse_in_F'], flush=True)
        out[label] = {'fuel_limit': board.fuel_limit, 'rows': rows}
    (ROOT / 'artifacts/goal7/f_endstate.json').write_text(json.dumps(out, indent=1))


if __name__ == '__main__':
    main()

"""Paired-day probe: can the day before a collapse day hand over more fuel to the lowest patrol? (read-only)

Usage: python experiments/goal7/pvp_floor_probe.py <case-label> <arm+suffix> <day-before> [seed]
Keeps every patrol command of the recorded day and reschedules only the tanker with the native DP, using a concave
fuel value (each unit below a floor counts extra). A schedule counts only if the full fleet replays with today's
brands and servings unchanged. Then the following day is solved from the recorded and from the new end state on the
recorded next-day roads (approximation: the tanker's road traffic changes a little), 27 s deadline each.
"""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pvp_probe import CODEX, ROOT, solve  # noqa: E402
from hexudon.models import Agent, Board, Kind  # noqa: E402
from hexudon.simulator import InvalidPlan, simulate_day  # noqa: E402
from hexudon.tanker_timeline import TankerScheduler  # noqa: E402
from native_router_eval import use_native_routes  # noqa: E402


def main(label, arm, day, seed=20261108):
    board = Board.from_json(json.loads((CODEX / 'inputs' / f'{label}.json').read_text())['config'])
    rows = json.loads((ROOT / 'artifacts/goal7/pvp-screen' / f'{label}-{arm}.json').read_text())['rows']
    row, nxt = rows[day], rows[day + 1]
    agents = [Agent(Kind(a['kind']), a['pos'], a['fuel']) for a in row['start_agents']]
    roads = {int(k): v for k, v in row['roads'].items()}
    steps, next_steps = board.day_steps[day], board.day_steps[day + 1]
    base = simulate_day(board, agents, roads, row['actions'], steps)
    patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
    target = min(board.fuel_limit, next_steps * 6 // 5)
    print(f'{label} {arm} day {day}->{day + 1} (next {next_steps} steps): recorded end fuel '
          f'{[base.agents[i].fuel for i in patrols]}, next day types {len(nxt["brands"])}')
    brands_before = set().union(*(set(r['brands']) for r in rows[:day + 1]))
    next_roads = {int(k): v for k, v in nxt['roads'].items()}
    found = {}
    for floor, weight in ((0, 0), (target // 2, 4), (target // 2, 16), (target, 4)):
        scheduler = TankerScheduler(board, roads, steps, {p: 1 for p in roads})
        try:
            actions = scheduler.plan(agents, [list(r) for r in row['actions']], target_fuel=board.fuel_limit,
                                     fuel_weight=5, validate=False, floor=floor, floor_weight=weight)
            result = simulate_day(board, agents, roads, actions, steps) if actions else None
        except (InvalidPlan, ValueError) as error:
            print(f'  floor={floor:3} w={weight:2}: invalid ({type(error).__name__})')
            continue
        if result is None:
            print(f'  floor={floor:3} w={weight:2}: no schedule')
            continue
        same = (result.brands, result.servings) == (base.brands, base.servings)
        fuels = tuple(result.agents[i].fuel for i in patrols)
        print(f'  floor={floor:3} w={weight:2}: end fuel {list(fuels)} today same={same}')
        if same:
            found.setdefault(fuels, result)
    with use_native_routes():
        print('  next day from recorded end state:', solve(board, base.agents, next_roads, day + 1, brands_before, seed))
        for fuels, result in found.items():
            if fuels != tuple(base.agents[i].fuel for i in patrols):
                print(f'  next day from end fuel {list(fuels)}:',
                      solve(board, result.agents, next_roads, day + 1, brands_before, seed))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]), *(int(x) for x in sys.argv[4:]))

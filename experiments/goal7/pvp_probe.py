"""Re-solve one recorded harness day with one limit removed at a time (read-only probe).

Usage: python experiments/goal7/pvp_probe.py <case-label> <arm+suffix> <day> [seed]
Variants (same start state and collected brands as the recorded row):
  base      recorded roads, 27 s deadline
  clear     every road cell clear
  fullfuel  patrols start the day at full fuel
  nofuel    fuel limit 10**6 (fuel never binds)
  x4        recorded roads, search budgets x4, 110 s deadline
Prints types / servings per variant.
"""
import dataclasses
import json
from pathlib import Path
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / 'experiments/goal7/pvp-workspace'
sys.path[:0] = [str(WORK), str(WORK / 'experiments')]
from hexudon.deadline import plan_before  # noqa: E402
from hexudon.greedy import Plan  # noqa: E402
from hexudon.models import Agent, Board, Kind  # noqa: E402
from hexudon.planning import plan, prepare_solver  # noqa: E402
from hexudon.simulator import simulate_day  # noqa: E402
from native_router_eval import use_native_routes  # noqa: E402
from solve import settings  # noqa: E402

CODEX = ROOT / 'artifacts/pvp-research-20261116'
EXTRA = {}  # extra search options set by callers (goal7 screens)


def solve(board, agents, roads, day, brands, seed, *, scale=1, seconds=27, keep_plan=False):
    selected = settings(seed)
    search = selected.planner['search']
    search['multiplayer_topup'] = True
    search['handoff_single_player'] = False
    search.update(EXTRA)
    if scale != 1:
        for key, value in list(search.items()):
            if isinstance(value, int) and not isinstance(value, bool) and value > 4 and (
                    'iter' in key or 'work' in key or 'nodes' in key or 'width' in key or 'columns' in key):
                search[key] = int(value * scale)
    prepare_solver(selected)
    steps = board.day_steps[day]
    fallback = Plan([[] for _ in agents], simulate_day(board, agents, roads, [[] for _ in agents], steps), [])
    start = monotonic()
    result = plan_before(plan, start + seconds - .35, fallback, selected, board, agents, roads, steps,
                         day=day, collected_brands=set(brands), traffic_history=None, continuation=None)
    if keep_plan:
        result.seconds = round(monotonic() - start, 1)
        return result
    return len(result.result.brands), result.result.servings, round(monotonic() - start, 1)


def main(label, arm, day, seed=20261108):
    case = json.loads((CODEX / 'inputs' / f'{label}.json').read_text())
    board = Board.from_json(case['config'])
    rows = json.loads((ROOT / 'artifacts/goal7/pvp-screen' / f'{label}-{arm}.json').read_text())['rows']
    row = rows[day]
    brands = set().union(*(set(r['brands']) for r in rows[:day]))
    agents = [Agent(Kind(a['kind']), a['pos'], a['fuel']) for a in row['start_agents']]
    roads = {int(k): v for k, v in row['roads'].items()}
    print(f'{label} {arm} day {day}: steps={board.day_steps[day]} recorded types={len(row["brands"])} '
          f'parts={row["portions"]} start fuel={[a.fuel for a in agents if a.kind == Kind.PATROL]} '
          f'road states={sorted(roads.values()).count(1)} busy / {sorted(roads.values()).count(2)} jam of {len(roads)}')
    full = [Agent(a.kind, a.pos, board.fuel_limit if a.kind == Kind.PATROL else a.fuel) for a in agents]
    big = dataclasses.replace(board, fuel_limit=10**6)
    infinite = [Agent(a.kind, a.pos, 10**6 if a.kind == Kind.PATROL else a.fuel) for a in agents]
    low = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL and a.fuel < board.fuel_limit // 4]

    def raised(share):
        return [Agent(a.kind, a.pos, max(a.fuel, board.fuel_limit * share // 100) if i in low else a.fuel)
                for i, a in enumerate(agents)]
    if '--dose' in sys.argv:
        with use_native_routes():
            print(f'  low patrols {low}; base', solve(board, agents, roads, day, brands, seed), flush=True)
            for share in (25, 50, 100):
                print(f'  low->{share:3}%', solve(board, raised(share), roads, day, brands, seed), flush=True)
        return
    with use_native_routes():
        variants = [('base', lambda: solve(board, agents, roads, day, brands, seed)),
                    ('clear', lambda: solve(board, agents, {p: 0 for p in roads}, day, brands, seed)),
                    ('fullfuel', lambda: solve(board, full, roads, day, brands, seed)),
                    ('nofuel', lambda: solve(big, infinite, roads, day, brands, seed)),
                    ('x4', lambda: solve(board, agents, roads, day, brands, seed, scale=4, seconds=110))]
        for name, run in variants:
            try:
                print(f'  {name:9} types/parts/sec = {run()}', flush=True)
            except Exception as error:  # report and continue with other variants
                print(f'  {name:9} failed: {type(error).__name__}: {error}', flush=True)


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if a != '--dose']
    main(args[0], args[1], int(args[2]), *(int(x) for x in args[3:]))

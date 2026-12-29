"""Reserve probe: plan the day before a collapse with each patrol's fuel lowered by a reserve R (read-only).

Usage: python experiments/goal7/pvp_reserve_probe.py <reserve shares, e.g. 0.25,0.5> [solver seed]
The planner sees patrol fuel max(0, fuel - R); the plan is then replayed with the real fuel (valid: real fuel is
higher, and refuels fill to the limit either way). Ending fuel is then >= R unless the patrol refuelled, in which
case it was filled. Reports today's types/parts and the next day solved from the real end state on the recorded
next-day roads, next to the unreserved control. 27 s deadline per solve, traffic history None for all arms.
"""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pvp_probe import CODEX, ROOT, solve  # noqa: E402
from pvp_repair_screen import COLLAPSE, SUFFIX  # noqa: E402
from hexudon.models import Agent, Board, Kind  # noqa: E402
from hexudon.simulator import InvalidPlan, simulate_day  # noqa: E402
from native_router_eval import use_native_routes  # noqa: E402


def main(shares, solver_seed=20261108, items=COLLAPSE):
    totals = {}
    for label, seed, d in items:
        board = Board.from_json(json.loads((CODEX / 'inputs' / f'{label}.json').read_text())['config'])
        rows = json.loads((ROOT / 'artifacts/goal7/pvp-screen' / f'{label}-topup-hand-inf{SUFFIX[seed]}.json')
                          .read_text())['rows']
        row, nxt = rows[d], rows[d + 1]
        agents = [Agent(Kind(a['kind']), a['pos'], a['fuel']) for a in row['start_agents']]
        roads = {int(k): v for k, v in row['roads'].items()}
        next_roads = {int(k): v for k, v in nxt['roads'].items()}
        brands = set().union(*(set(r['brands']) for r in rows[:d]))
        steps = board.day_steps[d]
        line = [f'{label[15:30]} s{seed % 100} d{d}:']
        with use_native_routes():
            for share in [0.0, *shares]:
                reserve = int(board.fuel_limit * share)
                seen = [Agent(a.kind, a.pos, max(0, a.fuel - reserve)) if a.kind == Kind.PATROL else a
                        for a in agents]
                plan = solve(board, seen, roads, d, brands, solver_seed, keep_plan=True)
                try:
                    real = simulate_day(board, agents, roads, plan.actions, steps)
                except InvalidPlan as error:
                    line.append(f'R={share}: invalid {error}')
                    continue
                nt, np_, _ = solve(board, real.agents, next_roads, d + 1, brands | real.brands, solver_seed)
                fuels = [a.fuel for a in real.agents if a.kind == Kind.PATROL]
                two = len(real.brands) + nt
                totals.setdefault(share, []).append((two, real.servings + np_, len(real.brands)))
                line.append(f'R={share}: today {len(real.brands)}/{real.servings} end {fuels} next {nt}/{np_} '
                            f'2day {two}')
        print('\n   '.join(line), flush=True)
    base = totals.get(0.0, [])
    for share, rows in totals.items():
        if share and len(rows) == len(base):
            d_types = sum(r[0] - b[0] for r, b in zip(rows, base))
            d_parts = sum(r[1] - b[1] for r, b in zip(rows, base))
            lost = sum(r[2] < b[2] for r, b in zip(rows, base))
            print(f'R={share}: two-day types {d_types:+d} (mean {d_types / len(rows):+.2f}), parts {d_parts:+d}, '
                  f'days losing a type today {lost}/{len(rows)}')


if __name__ == '__main__':
    main([float(x) for x in sys.argv[1].split(',')], *(int(x) for x in sys.argv[2:]))

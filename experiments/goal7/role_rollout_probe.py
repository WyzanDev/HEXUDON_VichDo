"""Does a short reduced rollout of the first days predict which fleet (1 vs 2 refuelers) wins the full match?

Runs the W95-H2 package planner (H2 package runtime) on the first K days with a reduced search, roads from own traffic
only (what is known at role-selection time). Prints per case and role: cumulative (types, servings) after each day
and seconds. Usage: role_rollout_probe.py <scale> <K> <case.json>...
"""
import json, sys, time
from pathlib import Path
RT = Path(__file__).resolve().parents[2] / 'deliverables/hexudon-pvp-20261117-tb2h/claudesolution/runtime'
sys.path.insert(0, str(RT))
from solve import settings  # noqa: E402
from hexudon.models import Board  # noqa: E402
from hexudon.greedy import select_kinds  # noqa: E402
from hexudon.planning import plan, prepare_solver  # noqa: E402
from hexudon.simulator import next_roads  # noqa: E402
from hexudon.tie_rollout import reduced  # noqa: E402
from hexudon.native_routes import use_native_routes  # noqa: E402

greedy = sys.argv[1] == 'greedy'
scale, K = (1.0 if greedy else float(sys.argv[1])), int(sys.argv[2])
sel = settings(20261108)
search = sel.planner['search']
search.update(multiplayer_topup=True, topup_floor=0.5, handoff_single_player=False, coverage_repair_rounds=0,
              refuel_start_cover_steps=0, tie_rollout=False)
sel.planner['search'] = reduced(search, scale)
if greedy:
    sel.solver = 'baseline'
prepare_solver(sel)
for path in sys.argv[3:]:
    case = json.loads(Path(path).read_text())
    board = Board.from_json(case['config'])
    out = {}
    for n, pol in ((1, 'first'), (2, 'central')):
        kinds = select_kinds(board, n, pol)
        agents, hist, brands, tc2, sv, t0, cum = board.initial_agents(kinds), [], set(), 0, 0, time.monotonic(), []
        with use_native_routes():
            for day in range(min(K, len(board.day_steps))):
                roads = next_roads(board, hist)
                cand = plan(sel, board, agents, roads, board.day_steps[day], day=day, collected_brands=brands,
                            traffic_history=hist)
                r = cand.result
                hist.append(r.traffic); agents = r.agents; brands |= r.brands
                tc2 += len(r.brands); sv += r.servings
                cum.append((tc2, sv, round(time.monotonic() - t0, 1)))
        out[''.join(map(str, kinds))] = cum
    print(json.dumps({'case': case['label'], 'rollout': out}), flush=True)

"""Actual-state screens and whole-match tests with frozen external traffic."""
import argparse
from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hexudon.deadline import plan_before
from hexudon.greedy import Plan
from hexudon.models import Agent, Board
from hexudon.planning import plan, prepare_solver, seed_fingerprint
from hexudon.simulator import next_roads, pad_day_actions, simulate_day
from solve import settings
from native_router_eval import use_native_routes


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def counters(raw):
    return Counter({int(p): count for p, count in raw.items()})


def save(path, data):
    temporary = path.with_suffix('.writing')
    temporary.write_text(json.dumps(data, indent=2) + '\n')
    temporary.replace(path)


def multi_choose(args, selected, board, agents, roads, day, brands, planner_history, continuation, fallback,
                 history, rows):
    """H-MC: several full candidate plans, each scored by next-day rollouts from its own end state (no deadline).

    Candidates: (seed, station weight, top-up floor). Rollouts use common seeds across candidates, forecast roads
    from the observed history plus the candidate's own traffic and the previous day's opponent counts (persistence),
    a reduced-work planner and no traffic history. Choice: mean of (match types, today+next types, today+next
    servings); the first candidate is kept on ties. Every candidate is logged with its rollout outcomes.
    """
    import copy
    from hexudon.hybrid import Decoder
    steps = board.day_steps[day]
    last = day + 1 >= len(board.day_steps)
    specs = [(args.seed, 0.0, 0.5), (args.seed, 1.0, 0.5), (args.seed + 1, 0.0, 0.5), (args.seed, 0.0, 0.8)][:args.multi]
    reduced = copy.deepcopy(selected)
    for key in ('alns_iterations', 'coverage_seeds', 'master_work', 'master_nodes', 'patrol_beam_work',
                'patrol_ils_iterations', 'patrol_ils_final_iterations', 'exact_route_nodes', 'team_cover_states',
                'team_cover_nodes', 'short_route_work', 'patrol_dp_work', 'cover_handoff_rollout', 'handoff_work',
                'master_columns'):
        if key in reduced.planner['search']:
            reduced.planner['search'][key] = int(reduced.planner['search'][key] * args.multi_scale)
    opp_est = counters(rows[day - 1]['opponents']) if day > 0 else Counter()
    saved = Decoder.station_weight
    scored = []
    for k, (seed, lam, floor) in enumerate(specs):
        sel = copy.deepcopy(selected)
        sel.seed = seed
        sel.planner['search']['topup_floor'] = floor
        Decoder.station_weight = lam
        try:
            cand = plan_before(plan, monotonic() + 600, fallback, sel, board, agents, roads, steps, day=day,
                               collected_brands=brands, traffic_history=planner_history, continuation=continuation)
        finally:
            Decoder.station_weight = saved
        res = cand.result
        today = (len(brands | res.brands), len(res.brands), res.servings)
        nexts = []
        if not last:
            hist = [*history, res.traffic + opp_est]
            nroads = next_roads(board, hist)
            nsteps = board.day_steps[day + 1]
            nfallback = Plan([[] for _ in res.agents],
                             simulate_day(board, res.agents, nroads, [[] for _ in res.agents], nsteps), [])
            for r in range(args.multi_rollouts):
                sr = copy.deepcopy(reduced)
                sr.seed = args.seed + 1000 + r
                nxt = plan_before(plan, monotonic() + 300, nfallback, sr, board, res.agents, nroads, nsteps,
                                  day=day + 1, collected_brands=brands | res.brands, traffic_history=None,
                                  continuation=None)
                nexts.append((len(brands | res.brands | nxt.result.brands), len(nxt.result.brands),
                              nxt.result.servings))
        if nexts:
            m = [sum(x[i] for x in nexts) / len(nexts) for i in range(3)]
            score = (m[0], today[1] + m[1], today[2] + m[2])
        else:
            score = today
        scored.append((score, k, cand, today, nexts))
    best = scored[0]
    for row in scored[1:]:
        if row[0] > best[0]:
            best = row
    if args.multi_log:
        with args.multi_log.open('a') as log:
            for score, k, cand, today, nexts in scored:
                log.write(json.dumps(dict(
                    day=day, k=k, spec=specs[k], chosen=k == best[1], today=today, rollouts=nexts, score=score,
                    start_agents=[asdict(a) for a in agents], end_agents=[asdict(a) for a in cand.result.agents],
                    roads=roads, brands_before=sorted(brands), today_brands=sorted(cand.result.brands),
                    traffic=dict(cand.result.traffic), opp_est=dict(opp_est))) + '\n')
    best[2].diagnostics = {**getattr(best[2], 'diagnostics', {}), 'multi': dict(
        chosen=best[1], scores=[list(s[0]) for s in scored], today=[list(s[3]) for s in scored])}
    return best[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--native-router', action='store_true')
    parser.add_argument('--coverage-rounds', type=int, default=0)
    parser.add_argument('--refuel-start-steps', type=int, default=0)
    parser.add_argument('--multiplayer-topup', action='store_true')
    parser.add_argument('--state-day', type=int)
    parser.add_argument('--seed', type=int, default=20261108)
    parser.add_argument('--seconds', type=float, default=27.)
    # Claude goal7 additions (16/11/2026): over-budget and multiplayer cross-day screens.
    parser.add_argument('--unbounded', action='store_true', help='do not cap --seconds at daySeconds-3')
    parser.add_argument('--scale', type=float, default=1., help='multiply search work budgets')
    parser.add_argument('--refuel-threshold', type=float, help='planner refuel threshold (default from profile)')
    parser.add_argument('--refuel-points', type=int, help='extra meeting-point candidates per refuel')
    parser.add_argument('--set', action='append', default=[], metavar='KEY=JSON',
                        help='override one search option, e.g. --set handoff_steps=160')
    parser.add_argument('--fuel-price', type=float, default=0.,
                        help='steps charged per fuel unit in the native fastest-route metric (needs --native-router)')
    parser.add_argument('--opportunistic', type=float, default=0.,
                        help='fuel share below which a patrol meets an idle tanker at its next stop (0 = off)')
    parser.add_argument('--station-weight', type=float, default=0.0, help='goal7: weight of tanker travel in meeting rank')
    parser.add_argument('--station-slack', type=int, default=-1, help='goal7: least tanker travel within this many steps of earliest meeting')
    parser.add_argument('--reach', type=float, default=0.0,
                        help='BR12 H-A: refuel first when the next leg leaves less than reach x fuel-to-tanker')
    parser.add_argument('--multi', type=int, default=0,
                        help='H-MC: plan this many candidate handoffs per day and choose by next-day rollout (over time)')
    parser.add_argument('--multi-rollouts', type=int, default=2, help='H-MC: rollout seeds per candidate')
    parser.add_argument('--multi-scale', type=float, default=0.25, help='H-MC: work scale of the rollout planner')
    parser.add_argument('--multi-log', type=Path, help='H-MC: JSONL file receiving every candidate and its rollouts')
    parser.add_argument('--lambda-rollout', action='store_true',
                        help='Goal H-E1: choose lambda=0 vs station re-decode by a next-day rollout (players > 1)')
    parser.add_argument('--mp-handoff', action='store_true', help='enable handoff steps when players > 1')
    parser.add_argument('--history', choices=('none', 'inferred', 'oracle'), default='none',
                        help='traffic history given to the planner; oracle leaks true opponent counts (bound only)')
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Output already exists')
    case = json.loads(args.case.read_bytes())
    board = Board.from_json(case['config'])
    rows = case['rows']
    assert board.players > 1
    selected = settings(args.seed)
    selected.planner['search']['coverage_repair_rounds'] = args.coverage_rounds
    selected.planner['search']['refuel_start_cover_steps'] = args.refuel_start_steps
    selected.planner['search']['multiplayer_topup'] = args.multiplayer_topup
    search = selected.planner['search']
    for key in ('alns_iterations', 'coverage_seeds', 'master_work', 'master_nodes', 'patrol_beam_work',
                'patrol_ils_iterations', 'patrol_ils_final_iterations', 'exact_route_nodes', 'team_cover_states',
                'team_cover_nodes', 'short_route_work', 'patrol_dp_work', 'cover_handoff_rollout', 'handoff_work',
                'master_columns'):
        if key in search and args.scale != 1:
            search[key] = int(search[key] * args.scale)
    for item in args.set:
        key, value = item.split('=', 1)
        search[key] = json.loads(value)
    if args.fuel_price:
        import native_router_eval
        native_router_eval.FUEL_PRICE = args.fuel_price
    if args.station_slack >= 0:
        from hexudon.hybrid import Decoder
        Decoder.station_slack = args.station_slack
    if args.station_weight:
        from hexudon.hybrid import Decoder
        Decoder.station_weight = args.station_weight
    if args.reach:
        from hexudon.hybrid import Decoder
        Decoder.reach = args.reach
    if args.opportunistic:
        from hexudon.hybrid import Decoder
        Decoder.opportunistic = args.opportunistic
    if args.refuel_threshold is not None:
        selected.planner['refuel_threshold'] = args.refuel_threshold
    if args.refuel_points is not None:
        search['refuel_points'] = args.refuel_points
    if args.mp_handoff:
        search['handoff_single_player'] = False
    if args.lambda_rollout:
        search['lambda_rollout'] = True
    binaries = prepare_solver(selected)
    if args.native_router:
        from hexudon.native_metric import ensure_native, kernel
        binary = ensure_native()
        kernel()
        binaries['native_router'] = dict(binary=binary.name, sha256=sha(binary))
    from contextlib import nullcontext
    sources = [*ROOT.glob('hexudon/*.py'), *ROOT.glob('experiments/native/*.cpp'), ROOT/'solve.py',
               Path(__file__), Path(__file__).with_name('native_router_eval.py')]
    manifest = dict(at=datetime.now(timezone.utc).isoformat(), case_sha256=sha(args.case),
                    source_sha256={str(p.relative_to(ROOT)): sha(p) for p in sources}, kernels=binaries,
                    seed=args.seed, board_seed=seed_fingerprint(board), profile=selected.planner,
                    native_router=args.native_router, state_day=args.state_day,
                    mode='observed-day-start' if args.state_day is not None else 'frozen-opponent-occupancy',
                    note='Future opponent counters affect evaluation only. They never enter planning.')
    agents = board.initial_agents(case['roles'])
    history, brands, output, tc2, portions = [], set(), [], 0, 0
    continuation = None
    begin, end = (0, len(rows)) if args.state_day is None else (args.state_day, args.state_day+1)
    if not 0 <= begin < end <= len(rows):
        parser.error('State day outside match')
    if args.state_day is not None:
        agents = [Agent.from_json(a) for a in rows[begin]['agents']]
        history = [counters(r['own_traffic']) + counters(r['opponents']) for r in rows[:begin]]
        brands = set(rows[begin]['collected_before'])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with use_native_routes() if args.native_router else nullcontext():
        for day in range(begin, end):
            start = monotonic()
            roads = next_roads(board, history)
            if args.state_day is not None or day == 0:
                assert roads == {int(p): s for p, s in rows[day]['roads'].items()}
            seconds = args.seconds if args.unbounded else min(args.seconds, case['config']['daySeconds'][day]-3)
            planner_history = None
            if args.history != 'none' and day > 0:
                own_hist = ([counters(r['own_traffic']) for r in rows[:begin]] +
                            [counters(r['traffic']) for r in output])
                if args.history == 'oracle':
                    opp_today = counters(rows[day]['opponents'])
                    planner_history = [*history[:-1], history[-1] + opp_today]
                else:
                    n, cuts = board.players, (0, board.busy_threshold, board.jammed_threshold)
                    est = Counter()
                    for p, s in roads.items():
                        two_own = own_hist[-1][p] + (own_hist[-2][p] if len(own_hist) > 1 else 0)
                        opp_two = max(0., cuts[s] * n + (n / 2 if s else 0) - two_own)
                        est[p] = opp_two / (2 if len(own_hist) > 1 else 1)
                    # last entry carries own(d-1) + opponents(d-1) + opponents(d), assuming persistence
                    planner_history = [*own_hist[:-1], own_hist[-1] + Counter({p: round(2 * v) for p, v in est.items()})]
            fallback = Plan([[] for _ in agents], simulate_day(board, agents, roads, [[] for _ in agents], board.day_steps[day]), [])
            if args.multi:
                candidate = multi_choose(args, selected, board, agents, roads, day, brands, planner_history,
                                         continuation if args.mp_handoff else None, fallback, history, rows)
            else:
                candidate = plan_before(plan, start+max(0, seconds-.35), fallback,
                                        selected, board, agents, roads, board.day_steps[day],
                                        day=day, collected_brands=brands,
                                        traffic_history=planner_history, continuation=continuation if args.mp_handoff else None)
            continuation = getattr(candidate, 'continuation', None)
            actions = pad_day_actions(board, agents, roads, candidate.actions, board.day_steps[day])
            actual = simulate_day(board, agents, roads, actions, board.day_steps[day])
            assert (actual.brands, actual.servings, actual.agents, actual.traffic, actual.stock) == (
                candidate.result.brands, candidate.result.servings, candidate.result.agents,
                candidate.result.traffic, candidate.result.stock)
            labels = {s.brand for s in board.spots.values() if s.stocks > 0}
            output.append(dict(day=day, start_agents=[asdict(a) for a in agents], roads=roads, actions=actions,
                               agents=[asdict(a) for a in actual.agents], brands=sorted(actual.brands),
                               portions=actual.servings, missing=sorted(labels-actual.brands), traffic=dict(actual.traffic),
                               diagnostics=getattr(candidate, 'diagnostics', {}), budget=seconds))
            agents = actual.agents
            brands.update(actual.brands)
            tc2 += len(actual.brands)
            portions += actual.servings
            # Available only after our decision, used to construct next day's environment.
            history.append(actual.traffic + counters(rows[day]['opponents']))
            report = dict(complete=day+1 == end, complete_match=begin == 0 and end == len(rows) and day+1 == end,
                          manifest=manifest, rows=output, score=[len(brands), tc2, portions],
                          live_score=case['live_score'])
            json.dumps(report)
            output[-1]['seconds'] = monotonic()-start
            output[-1]['exceeded'] = output[-1]['seconds'] > seconds
            save(args.output, report)
            output[-1]['seconds'] = monotonic()-start
            output[-1]['exceeded'] = output[-1]['seconds'] > seconds
            print(json.dumps(dict(day=day, types=len(actual.brands), parts=actual.servings,
                                  seconds=round(output[-1]['seconds'], 3),
                                  cutoff=output[-1]['diagnostics'].get('live_budget'))), flush=True)
        assert all(sha(ROOT/name) == digest for name, digest in manifest['source_sha256'].items())
        save(args.output, report)
    print('SCORE', report['score'], flush=True)


if __name__ == '__main__':
    main()

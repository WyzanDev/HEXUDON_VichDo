"""Try bounded final-day improvements from complete saved benchmark matches."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from compare_current_best import replay
from hexudon.app.api import Settings
from hexudon.solvers.hybrid import HybridPlan
from hexudon.core.models import Agent, Board, road_statuses
from hexudon.patrol.patrol_ils import ensure_native as prepare_ils, refine as refine_ils
from hexudon.solvers.planning import plan, prepare_solver
from hexudon.solvers.research_v3 import guard_early_polish
from hexudon.cover.short_routes import ensure_native as prepare_short, refine as refine_short
from hexudon.core.simulator import simulate_day
from hexudon.cover.terminal_access import AccessDecoder


def probe(match, iterations, settings=None):
    board = Board.from_json(match['config'])
    day = match['rows'][-1]
    agents = [Agent.from_json(a) for a in day['observation']['agents']]
    roads = road_statuses(day['observation'])
    steps = day['observation']['steps_today']
    brands = set().union(*(set(row['result']['daily_brands']) for row in match['rows'][:-1]))
    decoder = AccessDecoder(board, agents, roads, steps, brands, .25)
    actions = day['plan']['actions']
    current = HybridPlan(actions, simulate_day(board, agents, roads, actions, steps), [])
    start = time.perf_counter()
    best, short = current, {}
    ils = {}
    if settings is None:
        if steps <= 105:
            best, short = refine_short(board, agents, roads, steps, best, decoder, work_limit=4_000_000)
        best, _, ils = refine_ils(board, agents, roads, steps, best, decoder, iterations=iterations,
                                  seed=day['plan']['day_seed'], relocate=True)
    else:
        best = plan(settings, board, agents, roads, steps, day=day['day'], collected_brands=brands)
        short = best.diagnostics.get('short_routes', {})
        ils = best.diagnostics.get('patrol_ils', {})
    seconds = time.perf_counter() - start
    prior = match['rows'][-2]['result']['score'] if len(match['rows']) > 1 else [0, 0, 0]
    final = [len(brands | best.result.brands), prior[1] + len(best.result.brands),
             prior[2] + best.result.servings]
    if settings is None:
        assert final >= match['final']
    trace = [{'day': row['day'], 'actions': row['plan']['actions'], 'score': row['result']['score']}
             for row in match['rows'][:-1]]
    trace.append({'day': day['day'], 'actions': best.actions, 'score': final})
    proof = replay(match['config'], trace, match['agent_types'], final=final, full_record=False,
                   opponent_traffic=match.get('opponent_traffic'))
    return {'baseline': match['final'], 'score': final, 'last_day': day['day'],
            'actions': best.actions, 'replay': proof,
            ('extra_seconds' if settings is None else 'planning_seconds'): seconds,
            'final_restarts': getattr(best, 'diagnostics', {}).get('final_restarts', []),
            'short_gain': short.get('gain', 0), 'ils_gain': ils.get('gain', 0)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--summary', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--iterations', type=int, default=480)
    parser.add_argument('--config', type=Path, help='Run the whole final-day planner from saved prefix')
    parser.add_argument('--cases', nargs='+', help='group/question, e.g. practice/Q03')
    parser.add_argument('--final-restarts', type=int, help='Override final restarts for the whole planner')
    parser.add_argument('--advanced-prefix', type=Path,
                        help='Use this matched policy prefix on boards where early polish is enabled')
    args = parser.parse_args()
    if args.iterations < 1:
        parser.error('--iterations must be positive')
    if args.advanced_prefix and not args.config:
        parser.error('--advanced-prefix requires --config')
    if args.final_restarts is not None and (not args.config or args.final_restarts < 0):
        parser.error('--final-restarts requires --config and a non-negative count')
    settings = Settings.load(args.config) if args.config else None
    if settings is None:
        prepare_ils()
        prepare_short()
    else:
        if args.final_restarts is not None:
            settings.planner['search']['final_restarts'] = args.final_restarts
        prepare_solver(settings)
    rows = []
    advanced = {}
    if args.advanced_prefix:
        advanced = {row['game_id']: row for row in json.loads(args.advanced_prefix.read_text())['rows']}
    for item in json.loads(args.summary.read_text())['rows']:
        if args.cases and f"{item['group']}/{item['question']}" not in args.cases:
            continue
        match = json.loads((ROOT / item['run'] / 'result.json').read_text())
        prefix = item['run']
        if advanced and not guard_early_polish(Board.from_json(match['config']),
                                                settings.planner['search'], 0):
            prefix = advanced[item['game_id']]['run']
            other = json.loads((ROOT / prefix / 'result.json').read_text())
            assert other['complete_match']
            assert (other['config'], other['seed'], other['agent_types']) == (
                match['config'], match['seed'], match['agent_types'])
            match = other
        result = probe(match, args.iterations, settings)
        rows.append({'group': item['group'], 'question': item['question'], 'run': prefix,
                     'control_score': item['score'], **result})
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps({'control': str(args.summary), 'iterations': args.iterations,
                                           'config': str(args.config) if settings is not None else None,
                                           'advanced_prefix': str(args.advanced_prefix) if args.advanced_prefix else None,
                                           'final_restarts': args.final_restarts, 'rows': rows}, indent=2) + '\n')
        print(item['group'], item['question'], result['baseline'], result['score'],
              round(result.get('extra_seconds', result.get('planning_seconds', 0)), 2), flush=True)


if __name__ == '__main__':
    main()

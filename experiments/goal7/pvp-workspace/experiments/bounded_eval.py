"""Run the offline evaluator with the competition planner's process cutoff."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
from time import monotonic

import balance_eval
from hexudon.deadline import plan_before
from hexudon.greedy import Plan
from hexudon.simulator import simulate_day

DAY_MARGIN = 3
REPLAY_MARGIN = .35


def read_budgets(board_path):
    fixture = json.loads(board_path.read_text())
    values = fixture.get('daySeconds')
    if not isinstance(values, list) or len(values) != len(fixture['daySteps']):
        raise ValueError('daySeconds must contain one budget per day')
    if any(type(v) not in (int, float) or not math.isfinite(v)
           or v <= DAY_MARGIN + REPLAY_MARGIN for v in values):
        raise ValueError('daySeconds must leave time for planning after margins')
    return values


def timed_planner(planner, budgets):
    def plan(settings, board, agents, roads, steps, **kwargs):
        cutoff = monotonic() + budgets[kwargs['day']] - DAY_MARGIN - REPLAY_MARGIN
        actions = [[] for _ in agents]
        fallback = Plan(actions, simulate_day(board, agents, roads, actions, steps), [])
        return plan_before(planner, cutoff, fallback, settings, board, agents, roads,
                           steps, **kwargs)
    return plan


def main():
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument('--board', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--prepare-only', action='store_true')
    args, _ = parser.parse_known_args()
    if args.board is None or args.output is None:
        return balance_eval.main()  # Keep the original usage and argument errors.
    try:
        budgets = read_budgets(args.board)
    except (OSError, KeyError, ValueError, TypeError) as exc:
        parser.error(str(exc))

    original_plan = balance_eval.plan
    original_hashes = balance_eval.source_hashes
    script = Path(__file__).resolve()

    def hashes():
        return {**original_hashes(),
                str(script.relative_to(balance_eval.ROOT)): hashlib.sha256(script.read_bytes()).hexdigest()}

    balance_eval.plan = timed_planner(original_plan, budgets)
    balance_eval.source_hashes = hashes
    try:
        result = balance_eval.main()
    finally:
        balance_eval.plan = original_plan
        balance_eval.source_hashes = original_hashes
    if result == 0 and not args.prepare_only:
        report = json.loads(args.output.read_text())
        stops = Counter()
        for row in report['rows']:
            cutoff = row['diagnostics'].get('live_budget')
            if cutoff:
                stops[cutoff['checkpoint']] += 1
        report['evaluation_policy'] = {
            'planner': 'process cutoff with simulator-checked checkpoints',
            'day_margin_seconds': DAY_MARGIN,
            'replay_margin_seconds': REPLAY_MARGIN,
            'checkpoints_at_cutoff': dict(stops),
        }
        temporary = args.output.with_suffix('.writing')
        temporary.write_text(json.dumps(report, indent=2) + '\n')
        temporary.replace(args.output)
    return result


if __name__ == '__main__':
    raise SystemExit(main())

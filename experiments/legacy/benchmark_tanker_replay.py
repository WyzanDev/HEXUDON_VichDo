"""Measure equivalent route-master replay implementations on saved daily states."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from hexudon.cover import route_master
from hexudon.app.api import Settings
from hexudon.core.models import Agent, Board, road_statuses
from hexudon.solvers.planning import plan, prepare_solver


def compare(control, cases, repetitions):
    spec = importlib.util.spec_from_file_location('hexudon.control_route_master', control)
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    old.ensure_native()
    settings = Settings.load(ROOT / 'configs/portfolio-stage2.json')
    prepare_solver(settings)
    current = route_master.recombine
    implementations = {'step': old.recombine, 'cached': current}
    summary = json.loads((ROOT / 'artifacts/research-next/r12-sa-forecast-all/summary.json').read_text())
    reports = []
    for group, question, day in cases:
        entry = next(e for e in summary['rows'] if (e['group'], e['question']) == (group, question))
        run = json.loads((ROOT / entry['run'] / 'result.json').read_text())
        board = Board.from_json(run['config'])
        row = run['rows'][day]
        agents = [Agent.from_json(a) for a in row['observation']['agents']]
        roads = road_statuses(row['observation'])
        brands = set().union(*(set(r['result']['daily_brands']) for r in run['rows'][:day]))
        recorded = row['plan']['actions']
        measurements = {key: [] for key in implementations}
        for repetition in range(repetitions):
            order = tuple(implementations)
            if repetition % 2:
                order = tuple(reversed(order))
            for key in order:
                master = []
                impl = implementations[key]

                def measured(*args, **kwargs):
                    start = time.perf_counter()
                    result = impl(*args, **kwargs)
                    master.append(time.perf_counter() - start)
                    return result

                route_master.recombine = measured
                try:
                    start = time.perf_counter()
                    result = plan(settings, board, agents, roads, board.day_steps[day],
                                  day=day, collected_brands=brands)
                    total = time.perf_counter() - start
                finally:
                    route_master.recombine = current
                assert result.actions == recorded
                measurements[key].append({'planning': total, 'master': sum(master)})
        medians = {key: {name: statistics.median(sample[name] for sample in rows)
                         for name in ('planning', 'master')} for key, rows in measurements.items()}
        report = {'group': group, 'question': question, 'day': day, 'measurements': measurements,
                  'medians': medians, 'actions_sha256': hashlib.sha256(json.dumps(recorded).encode()).hexdigest()}
        reports.append(report)
        print(group, question, day, medians, flush=True)
    return reports


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--control', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--repeat', type=int, default=2)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error('--repeat must be positive')
    cases = [('practice', 'Q03', 3), ('mock_test', 'Q06', 6)]
    results = compare(args.control.resolve(), cases, args.repeat)
    args.output.write_text(json.dumps({'control': str(args.control), 'rows': results}, indent=2) + '\n')


if __name__ == '__main__':
    main()

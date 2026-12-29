"""Stage trace of the independent-columns step (variant F) on saved F day-start states.

For one F match (seed 20261108) and each requested day, the saved row gives the exact day-start state
(agents, roads, traffic history, collected brands). The frozen F source is re-run up to and including the
independent-columns step, which is intercepted to record the plan entering the step, the plan leaving it,
and every proposal it handed on. Planning stops there; nothing after the step is executed.

Each recorded plan is also scored by the existing next-day cover evaluation (team_cover.evaluate) on its own
forecast roads. The saved final actions of the day are replayed and scored the same way.

This is a per-day diagnostic on saved states. It produces no match score and writes only under
artifacts/goal7/. The frozen source is imported from a scratch copy given by F_SNAPSHOT, so no file under
artifacts/goal6-balance/ is touched.

Usage: F_SNAPSHOT=<copy of snapshots/independent-F> python f_stage_trace.py LABEL [DAY ...]
"""
from collections import Counter
import json
import os
from pathlib import Path
import sys
from time import perf_counter

from f_common import G6, ROOT, f_path, load

SNAPSHOT = Path(os.environ['F_SNAPSHOT']).resolve()
sys.path.insert(0, str(SNAPSHOT))
sys.dont_write_bytecode = True

from hexudon import independent_columns  # noqa: E402
from hexudon.hybrid import CachedRouter  # noqa: E402
from hexudon.models import Agent, Board, Kind  # noqa: E402
from hexudon.planning import day_seed  # noqa: E402
from hexudon.research_v3 import DEFAULT_SEARCH, plan_day  # noqa: E402
from hexudon.simulator import next_roads, simulate_day  # noqa: E402
from hexudon.team_cover import evaluate, fuel_on_hand  # noqa: E402

COVER_LIMIT = 140  # next-day length up to which the cover evaluation is attempted
CHECK = ('nodes', 'calls', 'native_calls', 'scheduler_calls', 'raw_count', 'accepted', 'rejected_replay',
         'highest_actual_score', 'pool_sizes', 'timeouts')


class Stop(Exception):
    pass


def fixtures():
    table = {}
    for name in ('independent-F-plan.json', 'independent-F-expansion-plan.json'):
        for job in load(G6 / name)['jobs']:
            if job.get('seed', 20261108) == 20261108:
                table[job['label']] = job['fixture']
    return table


def cover(board, history, next_steps, entries, options):
    """Attach (missed without refuel, missed with one refuel, exact) to each entry; return seconds."""
    if not next_steps or next_steps > COVER_LIMIT:
        return 0.0
    started = perf_counter()
    groups = {}
    for entry in entries:
        roads = next_roads(board, [*history, entry['_traffic']])
        entry['next_roads_busy'] = sum(v == 1 for v in roads.values())
        entry['next_roads_jammed'] = sum(v == 2 for v in roads.values())
        entry['_roads'] = roads
        groups.setdefault(tuple(sorted(roads.items())), []).append(entry)
    for key, members in groups.items():
        values = evaluate(board, CachedRouter(board, dict(key)), next_steps,
                          [list(e['_state']) for e in members], states=options['team_cover_states'],
                          nodes=min(options['team_cover_nodes'], 1500), max_drop=12)
        for k, entry in enumerate(members):
            entry['cover'] = list(values[k]) if values is not None and len(values) == len(members) else None
    return perf_counter() - started


def summary(board, patrols, tankers, result, key=None, actions=None):
    have = fuel_on_hand(board, result.agents, patrols, tankers)
    return {'servings': result.servings, 'brands': sorted(result.brands),
            'agents': [[int(a.kind), a.pos, a.fuel] for a in result.agents],
            'key': list(key) if key is not None else None, 'actions': actions,
            '_traffic': Counter(result.traffic), '_state': tuple((result.agents[i].pos, have[i]) for i in patrols)}


def public(entry):
    return {k: v for k, v in entry.items() if not k.startswith('_')}


def road_diff(a, b):
    return sum(a['_roads'][p] != b['_roads'][p] for p in a['_roads']) if '_roads' in a and '_roads' in b else None


def trace(label, days):
    report = load(f_path(label))
    config = report['manifest']['planner']
    options = {**DEFAULT_SEARCH, **config['search']}
    board = Board.from_json(json.loads(Path(fixtures()[label]).read_text()))
    rows = report['rows']
    output = ROOT / 'artifacts/goal7/f_stage_trace' / f'{label}.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    done = json.loads(output.read_text()) if output.exists() else {}
    for day in days or range(len(rows)):
        row = rows[day]
        agents = [Agent(Kind(a['kind']), a['pos'], a['fuel']) for a in row['start_agents']]
        roads = {int(p): v for p, v in row['roads'].items()}
        history = [Counter({int(p): v for p, v in r['traffic'].items()}) for r in rows[:day]]
        brands = set().union(*(set(r['brands']) for r in rows[:day])) if day else set()
        steps = row['steps']
        assert steps == board.day_steps[day]
        patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
        tankers = [i for i, a in enumerate(agents) if a.kind == Kind.REFUEL]
        next_steps = board.day_steps[day + 1] if day + 1 < len(board.day_steps) else 0
        captured = {}
        original = independent_columns.refine

        def wrapper(board_, agents_, roads_, steps_, incumbent, decoder, **kwargs):
            started = perf_counter()
            best, proposals, diag = original(board_, agents_, roads_, steps_, incumbent, decoder, **kwargs)
            captured.update(seconds=perf_counter() - started, diag=diag, changed=best is not incumbent,
                            pre=summary(board, patrols, tankers, incumbent.result, decoder.key(incumbent),
                                        incumbent.actions),
                            post=summary(board, patrols, tankers, best.result, decoder.key(best), best.actions),
                            proposals=[summary(board, patrols, tankers, p.result, decoder.key(p))
                                       for p in proposals])
            raise Stop

        independent_columns.refine = wrapper
        started = perf_counter()
        try:
            plan_day(board, agents, roads, steps, collected_brands=set(brands),
                     refuel_threshold=config.get('refuel_threshold', .25), seed=day_seed(report['manifest']['seed'], board, day),
                     search=config['search'], day=day, traffic_history=history, continuation=None)
        except Stop:
            pass
        finally:
            independent_columns.refine = original
        prefix_seconds = perf_counter() - started
        final_result = simulate_day(board, agents, roads, row['actions'], steps)
        final = summary(board, patrols, tankers, final_result)
        entries = [captured['pre'], captured['post'], final, *captured['proposals']]
        cover_seconds = cover(board, history, next_steps, entries, options)
        saved = row['diagnostics']['independent_columns']
        item = {
            'day': day, 'steps': steps, 'next_steps': next_steps, 'fuel_limit': board.fuel_limit,
            'reproduced': all(captured['diag'].get(k) == saved.get(k) for k in CHECK),
            'changed': captured['changed'], 'stage_seconds': captured['seconds'],
            'prefix_seconds': prefix_seconds, 'cover_seconds': cover_seconds,
            'cover_states': len(entries),
            'pre': public(captured['pre']), 'post': public(captured['post']), 'final': public(final),
            'proposals': [public(p) for p in captured['proposals']],
            'post_equals_final': captured['post']['actions'] == row['actions'],
            'pre_equals_final': captured['pre']['actions'] == row['actions'],
            'road_diff_pre_post': road_diff(captured['pre'], captured['post']),
            'road_diff_pre_final': road_diff(captured['pre'], final),
            'diag': captured['diag'],
        }
        done[str(day)] = item
        output.write_text(json.dumps(done, indent=1))
        print(label, day, steps, next_steps, 'repro', item['reproduced'], 'changed', item['changed'],
              'serv', item['pre']['servings'], item['post']['servings'], item['final']['servings'],
              'cover', item['pre'].get('cover'), item['post'].get('cover'), item['final'].get('cover'),
              f"t={prefix_seconds:.1f}s cover={cover_seconds:.2f}s", flush=True)


if __name__ == '__main__':
    trace(sys.argv[1], [int(d) for d in sys.argv[2:]])

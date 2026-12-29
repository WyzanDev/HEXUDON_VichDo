"""Verify archived paired arbiter decisions with the host simulator, without running a solver."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tt_vn26'))
from audit import departures, rows
from bench import DayState, ROAD_STEPS, load_case, others_scenario, read, require, simulate_day
from forecast import TODAY_WEIGHT, _fit_previous, _read_prediction

ORIGINALS = ('alns', 'hexa')
ENGINES = ('hexa', 'alns')  # First engine wins a continuation tie.
BEAMS = tuple(f'beam_{name}' for name in ORIGINALS)
PROJECTION_COUNTS = ('sampled', 'projected', 'failed', 'cut', 'skipped')
BEAM_COMPARISONS = ('today', 'through_today', 'forecast_coverage', 'arbiter_key')
STATS = ('days', 'originals', 'finalists', 'transitions', 'continuations',
         *(f'pick_{name}' for name in (*ORIGINALS, *BEAMS)),
         'beam_offered', 'beam_selected', 'beam_cars_edited_offered', 'beam_cars_edited_selected',
         'beam_repositioned_offered', 'beam_repositioned_selected', 'beam_multi_position_selected',
         'beam_positions_changed_selected', 'beam_forecast_gain_selected',
         *(f'beam_{label}_{outcome}' for label in BEAM_COMPARISONS for outcome in ('win', 'loss', 'tie')),
         'forecast_days', 'forecast_hexa_days', 'forecast_original_days', 'forecast_none_days',
         *(f'forecast_{key}' for key in PROJECTION_COUNTS),
         'next_departures', 'departures_generic_wrong', 'departures_forecast_wrong',
         'departures_generic_absolute_step_error', 'departures_forecast_absolute_step_error')


def nonzero(statuses):
    return {str(cell): status for cell, status in statuses.items() if status}


def estimate_opponents(game, state, prev1, prev2, cache, meta):
    day, road = state.day, state.road_state
    generic = others_scenario(game, day, road, prev1, prev2, 2, 1000 + day)
    if meta is None or meta['source'] == 'original':
        return generic, generic
    if meta['source'] == 'none':
        require(game.players <= 1 or not game.roads, 'unexpected no-opponent forecast')
        return generic, ({}, {})
    require(meta['source'] == 'hexa', 'unknown forecast source')
    raw = _read_prediction(cache, day)
    require(meta['saved'] is True and raw is not None and raw.keys() <= set(game.roads),
            'missing or invalid stored projection')
    history = [_read_prediction(cache, day - offset) for offset in (1, 2)]
    require(meta['prior_days'] == sum(value is not None for value in history), 'projection history')
    if any(value is None and day >= offset for offset, value in enumerate(history, 1)):
        fallback = others_scenario(game, day, road, prev1, prev2, 1, 1000 + day)[0]
        history = [fallback if value is None and day >= offset else value
                   for offset, value in enumerate(history, 1)]
    yesterday, older = history
    previous = _fit_previous(game, day, road, prev1, prev2, yesterday or {}, older or {})
    return generic, (previous, {cell: stays * TODAY_WEIGHT for cell, stays in raw.items()})


def tally_projection(stats, meta, game):
    stats['forecast_days'] += 1
    source = meta['source']
    stats[f'forecast_{source}_days'] += 1
    require(meta['opponents'] == game.players - 1, 'forecast opponent count')
    counts = {key: meta.get(key, 0) for key in PROJECTION_COUNTS}
    require(all(type(value) is int and value >= 0 for value in counts.values()), 'forecast counters')
    require(counts['sampled'] == counts['projected'] + counts['failed'] + counts['skipped']
            and counts['cut'] <= counts['projected'], 'inconsistent forecast counters')
    require((counts['projected'] > 0) == (source == 'hexa'), 'forecast source and projections disagree')
    stats.update({f'forecast_{key}': value for key, value in counts.items()})


def forecast_roads(game, own, prev1, estimate):
    previous, today = estimate
    return game.statuses_from_stays(own + Counter(today), prev1 + Counter(previous))


def traffic_errors(cells, predicted, actual):
    return [sum(predicted[cell] != actual[cell] for cell in cells),
            sum(abs(ROAD_STEPS[predicted[cell]] - ROAD_STEPS[actual[cell]]) for cell in cells)]


def score_actions(out, actions):
    return dict(actions=actions, brands=sorted(out['brands']), servings=out['servings'])


def play_proposal(sim, state, actions):
    require(any(command >= 0 for route in actions for command in route), 'wait-only proposal')
    return simulate_day(sim, state, actions, mode='server')


def judge_finalist(sim, state, game, out, seen, tomorrow_roads, raw, recorded):
    today = sorted(out['brands'])
    union = seen | set(today)
    future = (len(union), 0, 0)
    engine = ''
    if state.day + 1 < game.days:
        day = state.day + 1
        tomorrow = DayState(day, game.day_steps[day], tuple(out['positions']), tuple(out['fuels']),
                            state.types, tomorrow_roads)
        require(set(raw) == set(ENGINES), 'expected both continuation engines')
        if recorded is not None:
            require(set(recorded) == set(ENGINES), 'expected both continuation diagnostics')
        for name in ENGINES:
            acts = raw[name]
            result = play_proposal(sim, tomorrow, acts)
            if recorded is not None:
                require(recorded[name] == score_actions(result, acts), (name, 'continuation diagnostic'))
            value = len(union | set(result['brands'])), len(result['brands']), result['servings']
            if not engine or value > future:
                future, engine = value, name
    value = (future[0], len(today) + future[1], out['servings'] + future[2], len(today), out['servings'])
    return value, dict(b0=len(today), s0=out['servings'], b1=future[1], s1=future[2], by=engine,
                       v=list(value[:3]))


def tally_beam(stats, key, actions, originals, results, values, seen, pick, beam):
    source = key.removeprefix('beam_')
    edited_agents = [index for index, (edited, old) in
                     enumerate(zip(actions[key], originals[source], strict=True)) if edited != old]
    changed = len(edited_agents)
    if 'beam_changed_agents' in beam:
        require(beam['beam_changed_agents'] == edited_agents, 'beam edit diagnostic')
    if 'beam_edits' in beam:
        require(beam['beam_edits'] == changed, 'beam edit count')
    require(changed and actions[key] not in originals.values(), 'beam offered an original plan')
    stats['beam_offered'] += 1
    stats['beam_cars_edited_offered'] += changed
    moved = sum(a != b for a, b in zip(results[source]['positions'], results[key]['positions'], strict=True))
    stats['beam_repositioned_offered'] += bool(moved)
    if pick == key:
        stats['beam_selected'] += 1
        stats['beam_cars_edited_selected'] += changed
        stats['beam_repositioned_selected'] += bool(moved)
        stats['beam_multi_position_selected'] += moved > 1
        stats['beam_positions_changed_selected'] += moved
        best_plain = max(values[name] for name in ORIGINALS)
        stats['beam_forecast_gain_selected'] += values[key][1] - best_plain[1]
    today, base_today = len(results[key]['brands']), max(len(results[name]['brands']) for name in ORIGINALS)
    covered = {name: len(seen | set(results[name]['brands'])) for name in (*ORIGINALS, key)}
    require(today >= base_today and covered[key] >= max(covered[name] for name in ORIGINALS),
            'beam lost current coverage')
    for label, value, baseline in (
        ('today', today, base_today),
        ('through_today', covered[key], max(covered[name] for name in ORIGINALS)),
        ('forecast_coverage', values[key][:2], max(values[name][:2] for name in ORIGINALS)),
        ('arbiter_key', values[key], max(values[name] for name in ORIGINALS)),
    ):
        outcome = 'win' if value > baseline else 'loss' if value < baseline else 'tie'
        stats[f'beam_{label}_{outcome}'] += 1


def finalist_names(log, may_offer_beam):
    names = tuple(name for name, item in log.items() if isinstance(item, dict) and 'b0' in item)
    allowed = (ORIGINALS, *(ORIGINALS + (beam,) for beam in BEAMS)) if may_offer_beam else (ORIGINALS,)
    require(names in allowed, ('invalid finalist list', names))
    return names


def audit_day(sim, game, state, row, log, seen, prev1, prev2, opponents, cache, next_row, stats, arm):
    day = state.day
    positions, road, steps = state.positions, state.road_state, state.step_limit
    tomorrow = next_row is not None
    projected = arm == 'new' and tomorrow
    require(row['day'] == log['day'] == day and row['steps'] == steps, 'day or steps disagree')
    require(row['pick'] == log['pick'], 'replay pick disagrees with diagnostics')
    require(not any(key.startswith(('bad_', 'err_')) or key == 'alns_state' for key in log),
            'arbiter recorded errors')
    names = finalist_names(log, projected)
    beam = log.get('beam', {})
    if 'beam_kept' in beam:
        require(beam['beam_kept'] == len(names) - len(ORIGINALS), 'beam acceptance diagnostic')
    if 'finalist_count' in log:
        require(log['finalist_count'] == len(names), 'finalist count diagnostic')
    originals = log['originals']
    require(set(originals) == set(ORIGINALS), 'expected both original proposals')
    require(set(log.get('raw_next', {})) == (set(names) if tomorrow else set()), 'raw continuation finalists')
    meta = log.get('forecast')
    require((meta is not None) == projected, 'forecast-stage diagnostics')
    require(set(log.get('continuations', {})) == (set(names) if projected else set()), 'continuation finalists')
    require(set(log.get('proposals', {})) == (set(ORIGINALS) if projected else set()), 'proposal diagnostics')
    if projected:
        tally_projection(stats, meta, game)
    if tomorrow:
        generic, estimate = estimate_opponents(game, state, prev1, prev2, cache, meta)
        stats['transitions'] += 1

    results, actions, values, loads, predictions = {}, {}, {}, {}, {}
    for name in names:
        diag = log[name]
        acts = diag['actions'] if projected else originals[name]
        result = play_proposal(sim, state, acts)
        if name in ORIGINALS:
            require(acts == originals[name], (name, 'original was replaced'))
            stats['originals'] += 1
            if projected:
                require(log['proposals'][name] == score_actions(result, acts), (name, 'proposal diagnostic'))
        actions[name], results[name] = acts, result
        own = Counter(game.server_stays(positions, acts, road, steps))
        loads[name] = own
        predicted = None
        if tomorrow:
            predicted = forecast_roads(game, own, prev1, estimate)
            predictions[name] = predicted
            if projected:
                require(diag['predicted'] == nonzero(predicted), (name, 'forecast reconstruction'))
            stats['continuations'] += len(ENGINES)
        values[name], expected = judge_finalist(sim, state, game, result, seen, predicted,
                                                log.get('raw_next', {}).get(name),
                                                log.get('continuations', {}).get(name))
        require(all(diag[key] == value for key, value in expected.items()), (name, 'arbiter ranking'))
        stats['finalists'] += 1

    pick = max(values, key=lambda name: (values[name], name == 'alns'))
    require(log['pick'] == pick and row['actions'] == actions[pick], 'selected actions or tie-break')
    if len(names) == 3:
        tally_beam(stats, names[2], actions, originals, results, values, seen, pick, beam)
    stats['days'] += 1
    stats[f'pick_{pick}'] += 1
    own = loads[pick]
    actual_out = simulate_day(sim, state, actions[pick], mode='server', record_frames=True)
    frames = Counter(agent['cell'] for frame in actual_out['frames'][2:] for agent in frame['agents']
                     if game.cells[agent['cell']] == 1)
    require(frames == own == Counter({int(cell): load for cell, load in row['own_stays'].items()}),
            'road stays disagree with host frames')
    for field in ('positions', 'fuels', 'brands', 'servings'):
        require(actual_out[field] == row[field], (field, 'selected day host replay'))
    if tomorrow:
        actual = game.statuses_from_stays(own + opponents[day], prev1 + opponents[day - 1] if day else {})
        baseline = forecast_roads(game, own, prev1, generic)
        require(row['generic_errors'] == traffic_errors(game.roads, baseline, actual), 'generic error diagnostic')
        require(row['road_cells'] == len(game.roads), 'road count')
        if projected:
            forecast = predictions[pick]
            require(row['forecast_errors'] == traffic_errors(game.roads, forecast, actual),
                    'forecast error diagnostic')
            cells = list(departures(game, next_row))
            stats['next_departures'] += len(cells)
            for label, pred in (('generic', baseline), ('forecast', forecast)):
                wrong, steps = traffic_errors(cells, pred, actual)
                stats[f'departures_{label}_wrong'] += wrong
                stats[f'departures_{label}_absolute_step_error'] += steps
    return actual_out, own


def inspect_arm(path, name, arm, case):
    _, game, sim, roles, ghosts = case
    replay, logs = (rows(path / f'{filename}.jsonl') for filename in ('replay', 'diagnostics'))
    require(len(replay) == len(logs) == game.days, (name, arm, 'incomplete match'))
    cache = path / 'state/forecast-v1' / sha256(name.encode()).hexdigest()
    opponents = [Counter({int(cell): load for cell, load in row['stays'].items()}) for row in ghosts]
    available = {spot['brand'] for spot in game.spots if spot['stocks'] > 0}
    seen, stats, own = set(), Counter(dict.fromkeys(STATS, 0)), []
    positions, fuels = game.agents, [0 if kind else game.fuel_limit for kind in roles]
    for day, (row, log) in enumerate(zip(replay, logs, strict=True)):
        try:
            prev1, prev2 = (own[day - offset] if day >= offset else Counter() for offset in (1, 2))
            road = game.statuses_from_stays(prev1 + opponents[day - 1] if day else None,
                                            prev2 + opponents[day - 2] if day >= 2 else None)
            dawn = dict(day=day, agents=[dict(pos=p, fuel=f, kind=k)
                                        for p, f, k in zip(positions, fuels, roles, strict=True)],
                        others=ghosts[day]['others'],
                        traffics=[dict(pos=c, status=s) for c, s in road.items() if s])
            require(dawn == row['dawn'], 'dawn does not follow previous host replay and traffic')
            state = DayState(day, game.day_steps[day], tuple(positions), tuple(fuels), tuple(roles), road)
            next_row = replay[day + 1] if day + 1 < game.days else None
            result, stays = audit_day(sim, game, state, row, log, seen, prev1, prev2, opponents,
                                      cache, next_row, stats, arm)
            require(row['missing'] == sorted(available - set(result['brands'])), 'daily coverage gap')
        except (KeyError, ValueError, TypeError, IndexError, RuntimeError) as exc:
            raise ValueError(f'{name} {arm} day {day + 1}: {exc}') from exc
        positions, fuels = result['positions'], result['fuels']
        seen.update(result['brands'])
        own.append(stays)
    stats.update(tc1=len(seen), tc2=sum(len(row['brands']) for row in replay),
                 tc3=sum(row['servings'] for row in replay))
    return stats


def audit(run, maps=None):
    names = read(run / 'manifest.json')['names']
    partial = maps is not None
    if partial:
        require(len(set(maps)) == len(maps) and set(maps) <= set(names), 'unknown or duplicate maps')
        names = maps
    else:
        summary = read(run / 'summary.json')
        require(not summary['errors'] and set(summary['results']) == set(names), 'incomplete paired benchmark')
    totals, per_map = {'old': Counter(), 'new': Counter()}, {}
    for name in names:
        case = load_case(name)
        per_map[name] = {}
        for arm in totals:
            stats = inspect_arm(run / name / arm, name, arm, case)
            if not partial:
                require([stats[key] for key in ('tc1', 'tc2', 'tc3')] == summary['results'][name][arm]['score'],
                        (name, arm, 'summary score mismatch'))
            per_map[name][arm] = stats
            totals[arm].update(stats)
    return dict(maps=names, partial=partial, arms=totals, by_map=per_map)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('--maps', nargs='+', help='verify these completed pairs from a partial run')
    args = parser.parse_args()
    print(json.dumps(audit(args.run, args.maps), indent=2, sort_keys=True))

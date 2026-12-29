"""Offline only: compare time-only ceilings after a missed day and its alternative starts.

Each counterfactual changes one decision, then recomputes actual road load, dawn
positions and fuel. No simulated opponent actions are ever given to the planner.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tt_vn26'))
from bench import DayState, load_case, read, require, simulate_day
from audit import adjust_waits
from bounds import diagnose


def lines(path):
    return [json.loads(s) for s in path.read_text().splitlines()]


def traffic(row):
    return {r['pos']: r['status'] for r in row['dawn']['traffics']}


def loads(raw):
    return Counter({int(k): v for k,v in raw.items()})


def certify(sim, stocks, row, known=True):
    # The DP only uses observed missing-count as the allowed skip limit.
    # For an unplayed start let it search all counts, remove dummy observations.
    if not known:
        row = dict(row, brands=[], missing=sorted(set(stocks.values())))
    bound = diagnose(sim, row, stocks, 3.0, 300_000)
    if bound.get('reason', '').startswith('CPU limit'):
        first_limit = bound['reason']
        bound = diagnose(sim, row, stocks, 15.0, 300_000)
        bound['retried_after'] = first_limit
    if not known:
        del bound['observed'], bound['missing']
    else:
        require(bound.get('upper_bound', len(set(stocks.values()))) >= len(row['brands']), 'bound below score')
    return bound


def inspect(folder, name, arm, alternatives, *, after_beam=False):
    _, game, sim, roles, ghosts = load_case(name)
    stocks = {p:b for p,b,n in sim.spots if n > 0}
    run = folder / name / arm
    rows = lines(run/'replay.jsonl')
    logs = lines(run/'diagnostics.jsonl')
    require(len(rows) == len(logs) == game.days, name)
    for d,row in enumerate(rows):
        if after_beam:
            if not d or not logs[d-1]['pick'].startswith('beam_'):
                continue
        elif not row['missing']:
            continue
        record = dict(map=name, arm=arm, day=d+1, actual=certify(sim, stocks, row),
                      lost=len(row['missing']), alternatives={})
        if d and alternatives:
            past, diag = rows[d-1], logs[d-1]
            record['pick'] = diag['pick']
            prev = loads(rows[d-2]['own_stays']) + loads(ghosts[d-2]['stays']) if d>=2 else Counter()
            saved = traffic(past)
            current = {c: saved.get(c, 0) for c in game.roads}
            agents = past['dawn']['agents']
            st = DayState(d-1, past['steps'], tuple(a['pos'] for a in agents), tuple(a['fuel'] for a in agents),
                          tuple(roles), current)
            for key in diag['raw_next']:
                acts = diag[key].get('actions') or diag['originals'][key]
                res = simulate_day(sim, st, acts, mode='server')
                own = Counter(game.server_stays(st.positions, acts, current, st.step_limit))
                roads = game.statuses_from_stays(own + loads(ghosts[d-1]['stays']), prev)
                dawn = dict(day=d, agents=[dict(kind=k, pos=p, fuel=f) for k,p,f in
                                          zip(roles, res['positions'], res['fuels'], strict=True)],
                            traffics=[dict(pos=c, status=s) for c,s in roads.items() if s])
                if key == diag['pick']:
                    require(dawn == {k: row['dawn'][k] for k in dawn}, (name,d,key,'handoff'))
                    upper = record['actual']
                else:
                    upper = certify(sim, stocks, dict(day=d, steps=row['steps'], dawn=dawn), False)
                tomorrow = DayState(d, row['steps'], tuple(res['positions']), tuple(res['fuels']),
                                    tuple(roles), roads)
                carried = {engine: adjust_waits(game, sim, tomorrow, plan)
                           for engine, plan in diag['raw_next'][key].items()}
                record['alternatives'][key] = dict(today=len(res['brands']), expected=diag[key]['b1'],
                                                    upper=upper.get('upper_bound'), status=upper['result'],
                                                    carried=carried,
                                                    **({} if key == diag['pick'] else dict(dawn=dawn, proof=upper)))
        yield record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('--maps', nargs='+')
    parser.add_argument('--after-beam', action='store_true',
                        help='check every selected beam, even when the next day was fully covered')
    args = parser.parse_args()
    for name in args.maps or sorted(read(args.run/'manifest.json')['names']):
        for arm in (('new',) if args.after_beam else ('old', 'new')):
            for row in inspect(args.run, name, arm, arm=='new', after_beam=args.after_beam):
                print(json.dumps(row, separators=(',',':')), flush=True)

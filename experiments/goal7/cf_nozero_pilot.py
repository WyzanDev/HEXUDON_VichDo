"""Pilot (goal7, 19/11/2026): "no-zero" handoff fuel. For each patrol, drop the trailing commands after its last
collection (and after its last refuel), if today's (brand set, servings) are unchanged and the car ends with more fuel.
Live logs: 9/24 of our patrols that ended a day at 0 fuel burnt fuel after their last collection.

Modes: zero = only patrols that end the day at 0 fuel; low = end < 20% of the fuel limit; all = any patrol.
Incumbent = the dump's own actions; alternative = trimmed actions. Scored by cf_eval (horizon 2, seeds 1-2).
Usage: python experiments/goal7/cf_nozero_pilot.py <out.jsonl> <mode> <case_label>=<dump.json> [...]
  SCAN=1 only counts the trimmable states (no evaluation)."""
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cf_eval import evaluate, load_case  # noqa: E402
from hexudon.models import Agent, Board, Kind  # noqa: E402
from hexudon.simulator import simulate_day  # noqa: E402


def completion_steps(board, agent, row, roads):
    """Step at which each command of `row` completes (commands run back to back)."""
    pos, t, out = agent.pos, 0, []
    for c in row:
        if c < 0:
            t -= c
        else:
            t += board.costs(pos, roads)[0]
            pos = board.neighbor(pos, c)
        out.append(t)
    return out


def trim(board, agents, roads, actions, steps, mode):
    base = simulate_day(board, agents, roads, actions, steps, capture=True)
    fr = base.frames
    new, trimmed = [list(r) for r in actions], []
    for i, a in enumerate(agents):
        if a.kind != Kind.PATROL:
            continue
        end = base.agents[i].fuel
        if mode == 'zero' and end != 0 or mode == 'low' and end >= 0.2 * board.fuel_limit:
            continue
        keep_until = 0  # last step that must be reached: a collection or a refuel by car i
        for t in range(1, len(fr)):
            cell = fr[t]['agents'][i]['cell']
            if cell in fr[t]['collected'] and fr[t - 1]['agents'][i]['cell'] != cell:
                keep_until = t
            if fr[t]['agents'][i]['fuel'] > fr[t - 1]['agents'][i]['fuel']:
                keep_until = t
        done = completion_steps(board, a, actions[i], roads)
        k = next((j + 1 for j, s in enumerate(done) if s >= keep_until), 0) if keep_until else 0
        if k >= len(actions[i]) or not any(c >= 0 for c in actions[i][k:]):
            continue
        cand = [list(r) for r in new]
        cand[i] = actions[i][:k]
        r = simulate_day(board, agents, roads, cand, steps)
        if r.brands == base.brands and r.servings == base.servings and r.agents[i].fuel > end:
            new = cand
            trimmed.append([i, end, r.agents[i].fuel, len(actions[i]) - k])
    return new, trimmed


def main(out, mode, pairs):
    for pair in pairs:
        label, dump_file = pair.split('=')
        case = load_case(label)
        board = Board.from_json(case['config'])
        dump = json.loads(Path(dump_file).read_text())
        for day in range(len(dump['days']) - 1):  # the last day's handoff does not matter
            d = dump['days'][day]
            agents = [Agent.from_json(a) for a in d['start']]
            roads = {int(p): v for p, v in d['roads'].items()}
            alt, trimmed = trim(board, agents, roads, d['actions'], board.day_steps[day], mode)
            if not trimmed:
                continue
            rec = {'map': Path(label).name, 'day': day, 'mode': mode, 'trimmed': trimmed}
            if not os.environ.get('SCAN'):
                e = evaluate(label, dump_file, day, alt, horizon=2, seeds=(1, 2), workers=4)
                rec['diffs'] = [p['diff'] for p in e['per_seed']]
                rec['inc'] = [p['incumbent']['days'] for p in e['per_seed']]
                rec['alt'] = [p['alternative']['days'] for p in e['per_seed']]
            with open(out, 'a') as fh:
                fh.write(json.dumps(rec) + '\n')
            print(rec['map'][:24], day, trimmed, rec.get('diffs'), flush=True)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], sys.argv[3:])

"""H-R1 research: joint meeting + route repair by refuel-token insertion (goal7, 18/11/2026).

The day plan's patrol visit orders are read back from its actions. A refuel token (-1) inserted before a patrol's k-th
goal makes the Decoder schedule a tanker meeting there; the whole day is then re-decoded, so the tanker route, the
meeting times and every patrol's waits are rebuilt together (not a tanker-only edit of a fixed plan).
Local search: in each round, try one token for every patrol and position (and dropping one existing token), keep the
best plan by (match types, day types, servings, -zero-fuel stall steps, patrol end fuel). The incumbent is kept unless a
candidate is strictly better in that order.
"""
import time

from .hybrid import Decoder, visits_from_actions
from .models import Kind
from .simulator import simulate_day


def measure(board, agents, roads, steps, actions, brands):
    result = simulate_day(board, agents, roads, actions, steps, capture=True)
    patrols = [i for i, a in enumerate(agents) if a.kind == Kind.PATROL]
    frames = result.frames
    stall = sum(1 for a, b in zip(frames, frames[1:]) for i in patrols
                if a['agents'][i]['fuel'] == 0 and a['agents'][i]['cell'] == b['agents'][i]['cell'])
    end_fuel = sum(result.agents[i].fuel for i in patrols)
    rank = (len(set(brands) | result.brands), len(result.brands), result.servings, -stall, end_fuel)
    return rank, result


def repair(board, agents, roads, steps, actions, brands, *, threshold=.25, rounds=3, seconds=8.0, max_positions=40):
    started = time.monotonic()
    if not any(a.kind == Kind.REFUEL for a in agents):
        return actions, {'status': 'no_tanker'}
    best_rank, _ = measure(board, agents, roads, steps, actions, brands)
    incumbent_rank = best_rank
    best_actions = actions
    decoder = Decoder(board, agents, roads, steps, brands, threshold)
    goals = [list(row) for row in visits_from_actions(board, agents, actions)]
    evaluated = 0
    seen = set()

    def try_goals(rows):
        nonlocal evaluated
        key = tuple(tuple(r) for r in rows)
        if key in seen:
            return None
        seen.add(key)
        evaluated += 1
        try:
            decoded = decoder.decode(key, fill=True)
        except Exception:
            return None
        acts = [list(r) for r in decoded.plan.actions]
        try:
            rank, _ = measure(board, agents, roads, steps, acts, brands)
        except Exception:
            return None
        return rank, acts

    base = try_goals(goals)
    current_rank, current_goals = (base[0], goals) if base else (None, goals)
    if base and base[0] > best_rank:
        best_rank, best_actions = base
    history = []
    for _ in range(rounds):
        if current_rank is None:
            break
        round_best = None
        for i in decoder.patrols:
            row = current_goals[i]
            positions = range(min(len(row), max_positions) + 1)
            for k in positions:
                if time.monotonic() - started > seconds:
                    break
                if k < len(row) and row[k] < 0:
                    continue
                cand = [list(r) for r in current_goals]
                cand[i] = row[:k] + [-1] + row[k:]
                out = try_goals(cand)
                if out and (round_best is None or out[0] > round_best[0]):
                    round_best = (out[0], cand, out[1])
            for k, g in enumerate(row):
                if g < 0:
                    cand = [list(r) for r in current_goals]
                    cand[i] = row[:k] + row[k+1:]
                    out = try_goals(cand)
                    if out and (round_best is None or out[0] > round_best[0]):
                        round_best = (out[0], cand, out[1])
        if round_best is None or round_best[0] <= current_rank:
            break
        current_rank, current_goals = round_best[0], round_best[1]
        history.append(list(current_rank))
        if current_rank > best_rank:
            best_rank, best_actions = current_rank, round_best[2]
        if time.monotonic() - started > seconds:
            break
    return best_actions, {'status': 'improved' if best_actions is not actions else 'kept',
                          'incumbent': list(incumbent_rank), 'chosen': list(best_rank),
                          'evaluated': evaluated, 'history': history,
                          'seconds': round(time.monotonic() - started, 2)}

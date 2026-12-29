"""Bounded one-day rollout over diverse valid current-day fleet plans.

Only known board fields, current observations and simulated own traffic are
used. No future saved observation or Reference result is read.
"""
from hexudon.solvers.coordinated import plan_day as cheap_day
from hexudon.core.models import Kind
from hexudon.core.simulator import next_roads


def choose(board, agents, roads, steps, incumbent, proposals, decoder, *, day,
           history, seed, keep=4, slack=2, strength=0, horizon=1, state_diversity=False):
    if day is None:
        raise ValueError('One-day rollout requires the current day index')
    if day+1 >= len(board.day_steps):
        return incumbent, {'calls': 0, 'status': 'last day; no future reward'}
    head = decoder.key(incumbent)[:2]
    candidates = [p for p in [incumbent, *proposals] if hasattr(p, 'result') and
                  decoder.key(p)[:2] == head and p.result.servings >= incumbent.result.servings-slack]
    candidates.sort(key=decoder.key, reverse=True)
    signature_of = lambda p: tuple((a.pos,a.fuel) if state_diversity else a.pos for a in p.result.agents)
    selected, seen = [incumbent], {signature_of(incumbent)}
    for p in candidates:
        signature = signature_of(p)
        if signature not in seen:
            selected.append(p)
            seen.add(signature)
            if len(selected) >= keep:
                break
    if keep == 1:
        selected = [incumbent]
    best, best_key, records = incumbent, None, []
    search = dict(coverage_seeds=3, alns_iterations=0, coverage_beam_width=32,
                  coverage_beam_branches=8, local_candidates=0, rescue_candidates=8,
                  exchange_candidates=0, exchange_rounds=0)
    if strength:
        search.update(coverage_seeds=6, alns_iterations=strength, coverage_beam_width=64,
                      coverage_beam_branches=12, local_candidates=8, rescue_candidates=24,
                      exchange_candidates=12, exchange_rounds=1)
    for index, p in enumerate(selected):
        brands = decoder.brands | p.result.brands
        simulated_agents=p.result.agents
        simulated_history=[*history,p.result.traffic] if history is not None else None
        types,parts=len(p.result.brands),p.result.servings;future_scores=[]
        for offset in range(1,min(horizon,len(board.day_steps)-day-1)+1):
            forecast=next_roads(board,simulated_history) if simulated_history is not None else roads
            future=cheap_day(board,simulated_agents,forecast,board.day_steps[day+offset],
                             collected_brands=brands,seed=seed ^ (0xD1B54A32D192ED03*offset),
                             refuel_threshold=decoder.threshold,search=search,native_search=bool(strength))
            brands |= future.result.brands;types+=len(future.result.brands);parts+=future.result.servings
            simulated_agents=future.result.agents
            if simulated_history is not None:simulated_history.append(future.result.traffic)
            future_scores.append([len(future.result.brands),future.result.servings])
        score = (len(brands),types,parts)
        key = (*score, *decoder.key(p))
        records.append({'candidate': index, 'current_score': list(decoder.key(p)[:3]),
                        'next_score': [len(future.result.brands), future.result.servings],
                        'future_scores': future_scores,
                        'window_score': list(score)})
        if best_key is None or key > best_key:
            best, best_key = p, key
    return best, {'calls': len(selected), 'simulated_days': sum(len(r['future_scores']) for r in records), 'evaluations': records,
                  'status': 'one-day heuristic rollout; forecast is not an optimality guarantee',
                  'traffic_model': 'own simulated traffic' if history is not None else 'current roads held fixed',
                  'selected_current_score': list(decoder.key(best)[:3])}

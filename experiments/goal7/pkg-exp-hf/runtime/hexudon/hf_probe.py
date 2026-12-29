"""Feasibility probe (goal7, 18/11/2026): among today's pool plans that tie the chosen plan on (match types, day types),
how much better a next-day handoff is available if some servings (TC3) are given up?
Stranding uses the forecast roads of tomorrow (rule-based next_roads on history + the plan's own traffic): a patrol
is stranded when its fuel is below the fuel of the cheapest-fuel route to the nearest tanker's end cell."""
from .hybrid import CachedRouter
from .models import Kind
from .simulator import next_roads


def stranding(board, plan, history, roads):
    froads = next_roads(board, [*history, plan.result.traffic]) if history is not None else roads
    router = CachedRouter(board, froads)
    cars = plan.result.agents
    tankers = [c.pos for c in cars if c.kind == Kind.REFUEL]
    if not tankers:
        return 0, 0
    count = deficit = 0
    for c in cars:
        if c.kind != Kind.PATROL:
            continue
        need = min(((r.fuel if r else 10**4) if t != c.pos else 0)
                   for t in tankers for r in [router.route(c.pos, t, economy=True) if t != c.pos else None])
        if c.fuel < need:
            count += 1
            deficit += need - c.fuel
    return count, deficit


def probe(board, best, plans, decoder, history, roads):
    target = decoder.key(best)[:2]
    base = stranding(board, best, history, roads)
    out = {'base_stranded': base[0], 'base_deficit': base[1], 'pool': len(plans), 'tied2': 0}
    buckets = {0: None, 2: None, 5: None, 10: None, 999: None}
    seen = set()
    for p in plans:
        if not hasattr(p, 'result') or decoder.key(p)[:2] != target:
            continue
        sig = tuple((a.pos, a.fuel) for a in p.result.agents)
        if sig in seen:
            continue
        seen.add(sig)
        out['tied2'] += 1
        loss = best.result.servings - p.result.servings
        s = stranding(board, p, history, roads)
        for cap in buckets:
            if loss <= cap and (buckets[cap] is None or s < buckets[cap][:2]):
                buckets[cap] = (s[0], s[1], loss)
    out['best_by_loss'] = {str(k): v for k, v in buckets.items()}
    return out


def apply(board, best, plans, decoder, history, roads, slack):
    """H-TF: among pool plans tying `best` on (match types, day types) and losing at most `slack` servings, take the
    one with the fewest stranded patrols (then smallest deficit, then most servings); switch only if stranded drops."""
    target = decoder.key(best)[:2]
    base = stranding(board, best, history, roads)
    choice, choice_key = best, (base[0], base[1], -best.result.servings)
    seen = set()
    for p in plans:
        if not hasattr(p, 'result') or decoder.key(p)[:2] != target:
            continue
        if best.result.servings - p.result.servings > slack:
            continue
        sig = tuple((a.pos, a.fuel) for a in p.result.agents)
        if sig in seen:
            continue
        seen.add(sig)
        s = stranding(board, p, history, roads)
        key = (s[0], s[1], -p.result.servings)
        if s[0] < base[0] and key < choice_key:
            choice, choice_key = p, key
    return choice, {'base': list(base), 'chosen': list(choice_key[:2]), 'loss': best.result.servings - choice.result.servings,
                    'switched': choice is not best, 'candidates': len(seen)}

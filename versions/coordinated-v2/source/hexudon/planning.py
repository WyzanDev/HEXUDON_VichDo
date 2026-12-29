"""Solver dispatch and process/order-independent random seeds."""
import hashlib

from .greedy import plan_day as baseline_day


def day_seed(master: int, game_id: str, day: int) -> int:
    material = f'hexudon-v1|{master}|{game_id}|{day}'.encode()
    return int.from_bytes(hashlib.sha256(material).digest()[:8], 'big')


def plan(settings, board, agents, roads, steps, *, day, collected_brands):
    kwargs = {'collected_brands': collected_brands,
              'refuel_threshold': settings.planner.get('refuel_threshold', .25)}
    if settings.solver == 'baseline':
        return baseline_day(board, agents, roads, steps, **kwargs)
    if settings.solver == 'hybrid':
        from .hybrid import plan_day
        return plan_day(board, agents, roads, steps, **kwargs,
                        seed=day_seed(settings.seed, settings.game_id, day),
                        search=settings.planner.get('search', {}))
    if settings.solver == 'coordinated':
        from .coordinated import plan_day
        return plan_day(board, agents, roads, steps, **kwargs,
                        seed=day_seed(settings.seed, settings.game_id, day),
                        search=settings.planner.get('search', {}))
    raise ValueError(f'Unknown solver: {settings.solver}')


def configure_record(store, settings):
    store.data['solver'] = settings.solver + ('-v2' if settings.solver == 'coordinated' else '-v1')
    store.data['seed'] = settings.seed
    store.data['seed_derivation'] = 'SHA256(hexudon-v1|master|game_id|day), first 64 bits'
    store.data['budget_policy'] = 'fixed iteration counts; timing is measurement, not a search cutoff'


def record_diagnostics(store, row, candidate, settings, day):
    row['plan']['day_seed'] = day_seed(settings.seed, settings.game_id, day)
    row['plan']['diagnostics'] = getattr(candidate, 'diagnostics', {})
    store.flush()

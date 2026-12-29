"""Solver dispatch and process/order-independent random seeds."""
import hashlib

from .greedy import plan_day as baseline_day
from .runtime import CPU_SCOPE


def prepare_solver(settings):
    """Build optional native kernels before fetching a timed day's state."""
    if settings.solver != 'portfolio':
        return {}
    from pathlib import Path
    from .research_v3 import DEFAULT_SEARCH
    from .route_master import ensure_native as ensure_master
    options = {**DEFAULT_SEARCH, **settings.planner.get('search', {})}
    kernels = {}
    if options['route_master']:
        kernels['route_master'] = ensure_master()
    if options['patrol_dp_rounds'] or options['fragment_windows']:
        from .patrol_dp import ensure_native
        kernels['patrol_dp'] = ensure_native()
    if options['patrol_beam_rounds']:
        from .patrol_beam import ensure_native
        kernels['patrol_beam'] = ensure_native()
    return {key: {'binary': Path(path).name,
                  'sha256': hashlib.sha256(Path(path).read_bytes()).hexdigest()}
            for key, path in kernels.items()}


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
    if settings.solver == 'portfolio':
        from .research_v3 import plan_day
        return plan_day(board, agents, roads, steps, **kwargs,
                        seed=day_seed(settings.seed, settings.game_id, day),
                        search=settings.planner.get('search', {}))
    raise ValueError(f'Unknown solver: {settings.solver}')


def configure_record(store, settings):
    version = 'v3' if settings.solver == 'portfolio' else 'v2' if settings.solver == 'coordinated' else 'v1'
    store.data['solver'] = settings.solver + '-' + version
    store.data['seed'] = settings.seed
    store.data['seed_derivation'] = 'SHA256(hexudon-v1|master|game_id|day), first 64 bits'
    store.data['budget_policy'] = 'fixed iteration counts; timing is measurement, not a search cutoff'
    store.data['cpu_scope'] = CPU_SCOPE
    if settings.solver == 'portfolio':
        store.data['native_kernels'] = prepare_solver(settings)
        store.data['budget_policy'] = 'fixed iteration/node/point-work limits; helper timeout is a recorded failure'


def record_diagnostics(store, row, candidate, settings, day):
    row['plan']['day_seed'] = day_seed(settings.seed, settings.game_id, day)
    row['plan']['diagnostics'] = getattr(candidate, 'diagnostics', {})
    store.flush()

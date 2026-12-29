"""Solver dispatch and reproducible seeds based on gameplay configuration."""
from dataclasses import asdict
import hashlib
import json

from hexudon.solvers.greedy import Plan, plan_day as baseline_day
from hexudon.core.models import Board
from hexudon.core.runtime import CPU_SCOPE


SEED_DERIVATION = 'SHA256(hexudon-board-v2|master|seed_config_sha256|day), first 64 bits'


def prepare_solver(settings):
    """Build optional native kernels before fetching a timed day's state."""
    if settings.solver != 'portfolio':
        return {}
    from pathlib import Path
    from hexudon.solvers.research_v3 import DEFAULT_SEARCH
    from hexudon.cover.route_master import ensure_native as ensure_master
    options = {**DEFAULT_SEARCH, **settings.planner.get('search', {})}
    kernels = {}
    if options['route_master']:
        kernels['route_master'] = ensure_master()
    if options['patrol_dp_rounds'] or options['fragment_windows']:
        from hexudon.patrol.patrol_dp import ensure_native
        kernels['patrol_dp'] = ensure_native()
    if options['patrol_beam_rounds']:
        from hexudon.patrol.patrol_beam import ensure_native
        kernels['patrol_beam'] = ensure_native()
    if options.get('native_search') or options['handoff_candidates']:
        from hexudon.native.native_search import ensure_native
        kernels['native_search'] = ensure_native()
    if options.get('patrol_select_orders'):
        from hexudon.patrol.patrol_select import ensure_native
        kernels['patrol_select'] = ensure_native()
    if options['rendezvous_width'] or options['joint_tanker_alternatives']:
        from hexudon.patrol.patrol_rendezvous import ensure_native
        kernels['patrol_rendezvous'] = ensure_native()
    if ((options['joint_tanker_alternatives'] or options['patrol_ils_iterations']
         or options['patrol_ils_final_iterations'])
            and 'route_master' not in kernels):
        kernels['route_master'] = ensure_master()
    if ((options['short_route_steps'] and options['short_route_work']) or
            (options['handoff_candidates'] and options['handoff_work'])):
        from hexudon.cover.short_routes import ensure_native
        kernels['short_routes'] = ensure_native()
    if options['patrol_ils_iterations'] or options['patrol_ils_final_iterations']:
        from hexudon.patrol.patrol_ils import ensure_native
        kernels['patrol_ils'] = ensure_native()
    if options['timeline_tanker']:
        from hexudon.tanker.tanker_timeline import ensure_native
        kernels['tanker_timeline'] = ensure_native()
    if options.get('exact_route_steps'):
        # Exact orienteering polish needs both the route generator and the tanker timeline kernel.
        from hexudon.cover.exact_routes import ensure_native as ensure_exact
        from hexudon.tanker.tanker_timeline import ensure_native as ensure_timeline
        kernels['exact_routes'] = ensure_exact()
        kernels['tanker_timeline'] = ensure_timeline()
    if options.get('independent_columns_iterations') and options.get('independent_columns_combinations'):
        from hexudon.native.native_metric import ensure_native as ensure_metric
        from hexudon.patrol.patrol_ils import ensure_native as ensure_ils
        from hexudon.tanker.tanker_timeline import ensure_native as ensure_timeline
        kernels['native_metric'] = ensure_metric()
        kernels['patrol_ils'] = ensure_ils()
        kernels['tanker_timeline'] = ensure_timeline()
    if options.get('team_cover_steps') or options.get('cover_handoff_steps'):
        from hexudon.tanker.tanker_timeline import ensure_native as ensure_timeline
        from hexudon.cover.team_cover import ensure_native as ensure_cover
        kernels['team_cover'] = ensure_cover()
        kernels['tanker_timeline'] = ensure_timeline()
    return {key: {'binary': Path(path).name,
                  'sha256': hashlib.sha256(Path(path).read_bytes()).hexdigest()}
            for key, path in kernels.items()}


def seed_fingerprint(board: Board) -> str:
    """Hash the parsed gameplay fields, excluding IDs and wall-clock metadata.

    Agent order is meaningful. Spot/dictionary order and integer-vs-float
    threshold spelling are not. Daily observations remain planner inputs;
    this identity is fixed for the whole match.
    """
    payload = asdict(board)
    payload['spots'] = [asdict(spot) for _, spot in sorted(board.spots.items())]
    payload['busy_threshold'] = float(board.busy_threshold)
    payload['jammed_threshold'] = float(board.jammed_threshold)
    canonical = json.dumps(payload, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def day_seed(master: int, board: Board, day: int) -> int:
    material = f'hexudon-board-v2|{master}|{seed_fingerprint(board)}|{day}'.encode()
    return int.from_bytes(hashlib.sha256(material).digest()[:8], 'big')


def plan(settings, board, agents, roads, steps, *, day, collected_brands, traffic_history=None,
         continuation=None, checkpoint=None):
    kwargs = {'collected_brands': collected_brands,
              'refuel_threshold': settings.planner.get('refuel_threshold', .25)}
    if settings.solver == 'baseline':
        return baseline_day(board, agents, roads, steps, **kwargs)
    if checkpoint is not None:
        publish, best_score = checkpoint, None
        previous = set(collected_brands or ())

        def checkpoint(candidate, stage):
            nonlocal best_score
            result = candidate.result
            score = (len(previous | result.brands), len(result.brands), result.servings)
            if best_score is None or score >= best_score:
                publish(candidate, stage)
                best_score = score

        checkpoint(baseline_day(board, agents, roads, steps, **kwargs), 'greedy')
        if (settings.solver == 'portfolio' and settings.planner.get('search', {}).get('handoff_reuse')
                and continuation is not None and continuation['day'] == day):
            from hexudon.core.simulator import InvalidPlan, simulate_day
            actions = continuation['actions']
            try:
                result = simulate_day(board, agents, roads, actions, steps)
            except InvalidPlan:
                pass
            else:
                checkpoint(Plan(actions, result, []), 'continuation')
    if settings.solver == 'hybrid':
        from hexudon.solvers.hybrid import plan_day
        return plan_day(board, agents, roads, steps, **kwargs,
                        seed=day_seed(settings.seed, board, day),
                        search=settings.planner.get('search', {}))
    if settings.solver == 'coordinated':
        from hexudon.solvers.coordinated import plan_day
        return plan_day(board, agents, roads, steps, **kwargs,
                        seed=day_seed(settings.seed, board, day),
                        search=settings.planner.get('search', {}))
    if settings.solver == 'portfolio':
        from hexudon.solvers.research_v3 import plan_day
        return plan_day(board, agents, roads, steps, **kwargs,
                        seed=day_seed(settings.seed, board, day),
                        search=settings.planner.get('search', {}), day=day, traffic_history=traffic_history,
                        continuation=continuation, checkpoint=checkpoint)
    raise ValueError(f'Unknown solver: {settings.solver}')


def configure_record(store, settings):
    version = 'v3' if settings.solver == 'portfolio' else 'v2' if settings.solver == 'coordinated' else 'v1'
    store.data['solver'] = settings.solver + '-' + version
    store.data['seed'] = settings.seed
    store.data['seed_derivation'] = SEED_DERIVATION
    store.data['seed_config_sha256'] = seed_fingerprint(store.board)
    store.data['budget_policy'] = 'fixed iteration counts; timing is measurement, not a search cutoff'
    store.data['cpu_scope'] = CPU_SCOPE
    if settings.solver == 'portfolio':
        store.data['native_kernels'] = prepare_solver(settings)
        store.data['budget_policy'] = 'fixed iteration/node/point-work limits; helper timeout is a recorded failure'


def record_diagnostics(store, row, candidate, settings, day):
    row['plan']['day_seed'] = day_seed(settings.seed, store.board, day)
    row['plan']['diagnostics'] = getattr(candidate, 'diagnostics', {})
    store.flush()

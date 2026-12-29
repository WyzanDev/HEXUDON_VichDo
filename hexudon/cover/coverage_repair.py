"""Generate routes through missing brands and recombine under the incumbent tanker."""
from hexudon.cover.column_generation import RouteProposal
from hexudon.solvers.hybrid import HybridPlan
from hexudon.patrol.patrol_dp import command_boundaries
from hexudon.cover.route_master import recombine
from hexudon.core.simulator import FixedTankerReplay, InvalidPlan


def refine(board, agents, roads, steps, incumbent, decoder, *, rounds):
    targets_by_brand = {}
    for point, spot in sorted(board.spots.items()):
        if spot.stocks > 0:
            targets_by_brand.setdefault(spot.brand, []).append(point)
    if not targets_by_brand or len(board.spots) > 63:
        return incumbent, {'status': 'unsupported number of stocked shops'}

    if not decoder.patrols or not (targets_by_brand.keys() - incumbent.result.brands):
        return incumbent, {'rounds': []}

    best = incumbent
    diagnostics = []
    for _ in range(rounds):
        missing = targets_by_brand.keys() - best.result.brands
        if not missing:
            break
        targets = [p for brand in sorted(missing) for p in targets_by_brand[brand]]
        tanker_route = FixedTankerReplay(board, roads, [agents[i] for i in decoder.tankers],
                                        [best.actions[i] for i in decoder.tankers], steps)
        proposals = []
        checked = 0
        for index in decoder.patrols:
            agent = agents[index]
            commands = best.actions[index]
            # Final waits can be shortened. Keep intermediate waits to preserve rendezvous options.
            stop = len(commands)
            while stop and commands[stop - 1] < 0:
                stop -= 1
            commands = commands[:stop]
            boundaries = command_boundaries(board, agent, roads, commands, steps)[:stop + 1]
            finish_time = boundaries[-1][1]
            columns = {}
            seen = set()
            for target in targets:
                for start_index, start_time, start in boundaries:
                    first = decoder.router.route(start, target)
                    if not first or start_time + first.time > steps:
                        continue
                    # Leave the route open at the missing shop, or rejoin its original suffix.
                    suffixes = [(stop, first.directions)]
                    for end_index, end_time, end in boundaries[start_index:stop]:
                        second = decoder.router.route(target, end)
                        if second and start_time + first.time + second.time + finish_time - end_time <= steps:
                            suffixes.append((end_index, first.directions + second.directions))
                    for end_index, directions in suffixes:
                        candidate = (*commands[:start_index], *directions, *commands[end_index:])
                        if candidate in seen:
                            continue
                        seen.add(candidate)
                        try:
                            car, visits = tanker_route.patrol(agent, list(candidate))
                        except InvalidPlan:
                            continue
                        pickup_points = frozenset(p for p in visits if board.spots[p].stocks > 0)
                        if not any(board.spots[p].brand in missing for p in pickup_points):
                            continue
                        previous = columns.get(pickup_points)
                        if previous is None or car.fuel > previous[0]:
                            columns[pickup_points] = car.fuel, candidate
            checked += len(seen)
            for _, commands in columns.values():
                actions = best.actions.copy()
                actions[index] = list(commands)
                proposals.append(RouteProposal(actions))
        entry = {'missing': len(missing), 'splice_candidates': checked, 'columns': len(proposals)}
        diagnostics.append(entry)
        if not proposals:
            break
        selected, _ = recombine(board, agents, roads, steps, best, proposals, decoder.brands,
                                max_columns=80, node_limit=400_000, work_limit=10_000_000)
        candidate = HybridPlan(*selected)
        entry['types'] = len(candidate.result.brands)
        candidate_coverage = len(decoder.brands | candidate.result.brands), len(candidate.result.brands)
        best_coverage = len(decoder.brands | best.result.brands), len(best.result.brands)
        if candidate_coverage <= best_coverage:
            break
        best = candidate
    return best, {'rounds': diagnostics}

"""Optimize coverage on the time-expanded grid, including fuel and two-day traffic."""
from argparse import ArgumentParser
from hashlib import sha256
from math import ceil, floor
from pathlib import Path
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'experiments/legacy'), str(ROOT / 'artifacts/coverage-20261114/deps')]

import ortools
from ortools.sat.python import cp_model

from compare_current_best import replay
from coverage_rollout import load_prefix
from hexudon.core.models import Board, Kind, Terrain
from hexudon.core.records import read, save
from hexudon.core.routing import Router
from hexudon.core.simulator import next_roads, simulate_day
from practice_trajectory import extend


def traffic_cutoff(threshold, players):
    limit = max(0, ceil(threshold * players))
    while limit / players < threshold:
        limit += 1
    while limit and (limit - 1) / players >= threshold:
        limit -= 1
    return limit


def movement_hints(board, agent, roads, actions, steps):
    """Expand saved commands into the model's one-step movement state."""
    position, remaining, target, cost = agent.pos, 0, agent.pos, 0
    pending = iter(actions)
    waiting = 0
    result = []
    for _ in range(steps):
        destination, wait = position, 1
        if remaining == 0:
            if waiting:
                command = -1
                waiting -= 1
            else:
                command = next(pending, -1)
                if command < 0:
                    waiting = -command - 1
            wait = int(command < 0)
            if wait:
                target, remaining, cost = position, 1, 0
            else:
                target = board.neighbor(position, command)
                remaining, cost = board.costs(position, roads)
                if agent.kind == Kind.REFUEL:
                    cost = 0
                destination = target
        remaining -= 1
        result.append((target, cost, destination, wait, remaining))
        if remaining == 0:
            position = target
    return result


class GridCoverage:
    def __init__(self, board, roles, state, warm_rows, first_day, days, future_brands=(), *,
                 free_agents=None, free_days=None, preserve_suffix=False, prune=True, terminal_fuel=False):
        self.board, self.roles, self.initial = board, roles, state
        self.first_day, self.days = first_day, days
        self.model = cp_model.CpModel()
        self.domain = cp_model.Domain.FromValues([p for p, cell in enumerate(board.cells) if cell != Terrain.POND])
        self.tankers = [i for i, role in enumerate(roles) if role == Kind.REFUEL]
        self.patrols = [i for i, role in enumerate(roles) if role == Kind.PATROL]
        self.occupancies = {}
        self.allowed_positions = {}
        self.free_agents, self.free_days = free_agents, free_days
        self.preserve_terminal, self.prune = preserve_suffix, prune
        self.slots, self.frames, self.road_times = [], [], []
        self.traffic = list(state.traffic)
        self.brands = sorted({spot.brand for spot in board.spots.values() if spot.stocks > 0})
        self.daily_brands = []
        self.adjacency = [(p, p, 1) for p, cell in enumerate(board.cells) if cell != Terrain.POND]
        self.adjacency.extend((p, target, 0) for p, cell in enumerate(board.cells) if cell != Terrain.POND
                              for _, target in board.neighbors(p))
        self.hint_roads = []
        for offset in range(days):
            day = first_day + offset
            roads = next_roads(board, state.traffic)
            outcome = simulate_day(board, state.agents, roads, warm_rows[day]['actions'], board.day_steps[day], capture=True)
            self.frames.append(outcome.frames)
            self.hint_roads.append(roads)
            self.add_day(offset, state, warm_rows[day]['actions'])
            state = extend(board, state, warm_rows[day]['actions'], day)
        self.baseline = state
        match_brands = []
        for brand in self.brands:
            collected = self.model.NewBoolVar(f'match_brand_{brand}')
            if brand in self.initial.brands or brand in future_brands:
                self.model.Add(collected == 1)
            else:
                self.model.AddMaxEquality(collected, [row[brand] for row in self.daily_brands])
            self.model.AddHint(collected, int(brand in state.brands or brand in future_brands))
            match_brands.append(collected)
        weight = len(self.brands) * days + 1
        self.coverage_objective = weight * sum(match_brands) + sum(value for row in self.daily_brands for value in row.values())
        self.baseline_objective = weight * len(state.brands | set(future_brands)) + sum(
            len({self.board.spots[p].brand for frame in frames for p in frame['collected']}) for frames in self.frames)
        self.objective_scale = board.fuel_limit * len(self.patrols) + 1 if terminal_fuel else 1
        reserve = sum(self.slots[-1][agent]['fuel'][-1] for agent in self.patrols) if terminal_fuel else 0
        self.model.Maximize(self.coverage_objective * self.objective_scale + reserve)

    def equal(self, left, right, name):
        value = self.model.NewBoolVar(name)
        self.model.Add(left == right).OnlyEnforceIf(value)
        self.model.Add(left != right).OnlyEnforceIf(value.Not())
        return value

    def occupies(self, day, agent, step, cell):
        key = day, agent, step, cell
        allowed = self.allowed_positions[day, agent, step]
        if cell not in allowed:
            return 0
        if len(allowed) == 1:
            return 1
        if key not in self.occupancies:
            variable = self.equal(self.slots[day][agent]['position'][step], cell, f'at_{day}_{agent}_{step}_{cell}')
            self.model.AddHint(variable, int(self.frames[day][step]['agents'][agent]['cell'] == cell))
            self.occupancies[key] = variable
        return self.occupancies[key]

    def day_costs(self, offset):
        board, model = self.board, self.model
        times = [0] * len(board.cells)
        fuel = [0] * len(board.cells)
        for position, terrain in enumerate(board.cells):
            if terrain != Terrain.ROAD:
                times[position], fuel[position] = board.costs(position, {}) if terrain != Terrain.POND else (0, 0)
                continue
            count = sum(history.get(position, 0) for history in self.traffic[-2:])
            if isinstance(count, int):
                status = 2 if count / board.players >= board.jammed_threshold else int(count / board.players >= board.busy_threshold)
                times[position], fuel[position] = (1, 2, 4)[status], 2
                continue
            busy = model.NewBoolVar(f'busy_{offset}_{position}')
            jam = model.NewBoolVar(f'jam_{offset}_{position}')
            for flag, threshold in ((busy, board.busy_threshold), (jam, board.jammed_threshold)):
                limit = traffic_cutoff(threshold, board.players)
                model.Add(count >= limit).OnlyEnforceIf(flag)
                model.Add(count < limit).OnlyEnforceIf(flag.Not())
            duration = model.NewIntVar(1, 4, f'road_time_{offset}_{position}')
            model.Add(duration == 4).OnlyEnforceIf(jam)
            model.Add(duration == 2).OnlyEnforceIf([jam.Not(), busy])
            model.Add(duration == 1).OnlyEnforceIf([jam.Not(), busy.Not()])
            model.AddHint(duration, board.costs(position, self.hint_roads[offset])[0])
            times[position], fuel[position] = duration, 2
        self.road_times.append(times)
        return times, fuel

    def fixed_positions(self, offset, agent):
        return ((self.free_agents is not None and agent not in self.free_agents)
                or (self.free_days is not None and self.first_day + offset + 1 not in self.free_days))

    def position_domains(self, offset, agent, state, steps):
        if self.fixed_positions(offset, agent):
            return [{frame['agents'][agent]['cell']} for frame in self.frames[offset]]
        passable = {p for p, cell in enumerate(self.board.cells) if cell != Terrain.POND}
        if not self.prune:
            return [passable] * (steps + 1)
        known_roads = all(isinstance(value, int) for history in self.traffic[-2:] for value in history.values())
        roads = self.hint_roads[offset] if known_roads else {}
        router = Router(self.board, roads)
        source = state.agents[agent].pos if offset == 0 or self.fixed_positions(offset - 1, agent) else None
        endpoint = (self.frames[offset][-1]['agents'][agent]['cell']
                    if (self.preserve_terminal and offset == self.days - 1)
                    or (offset + 1 < self.days and self.fixed_positions(offset + 1, agent)) else None)
        earliest, tail = {}, {}
        if source is not None:
            router.route(source, source)
            earliest = {p: value[0] for p, value in router.cache[source, False][0].items()}
        if endpoint is not None:
            router.route(endpoint, endpoint)
            end_cost = self.board.costs(endpoint, roads)[0]
            # Reverse a path in the undirected grid. Departure costs differ only at its endpoints.
            tail = {p: value[0] + self.board.costs(p, roads)[0] - end_cost
                    for p, value in router.cache[endpoint, False][0].items()}
        domains = []
        for step in range(steps + 1):
            # A car can still occupy its departure cell during a move of up to four steps.
            allowed = {p for p in passable if (source is None or earliest.get(p, steps + 1) <= step)
                       and (endpoint is None or tail.get(p, steps + 4) <= steps - step + 3)}
            if step == steps and endpoint is not None:
                allowed = {endpoint}
            domains.append(allowed)
        return domains

    def add_day(self, offset, initial_state, actions):
        board, model = self.board, self.model
        steps = board.day_steps[self.first_day + offset]
        times, fuel_costs = self.day_costs(offset)
        slots = []
        for agent in range(len(self.roles)):
            name = f'{offset}_{agent}'
            domains = self.position_domains(offset, agent, initial_state, steps)
            for step, domain in enumerate(domains):
                self.allowed_positions[offset, agent, step] = domain
            slot = {'position': [model.NewIntVarFromDomain(cp_model.Domain.FromValues(sorted(domain)), f'position_{name}_{t}')
                                 for t, domain in enumerate(domains)],
                    'target': [model.NewIntVarFromDomain(self.domain, f'target_{name}_{t}') for t in range(steps + 1)]}
            slot.update({key: [model.NewIntVar(0, bound, f'{key}_{name}_{t}') for t in range(steps + 1)]
                         for key, bound in (('remaining', 3), ('cost', 2), ('fuel', board.fuel_limit))})
            slot['destination'] = [model.NewIntVarFromDomain(self.domain, f'destination_{name}_{t}') for t in range(steps)]
            slot['wait'] = [model.NewBoolVar(f'wait_{name}_{t}') for t in range(steps)]
            slots.append(slot)
            previous = self.slots[offset - 1][agent] if offset else None
            model.Add(slot['position'][0] == previous['position'][-1] if previous else slot['position'][0] == initial_state.agents[agent].pos)
            model.Add(slot['fuel'][0] == previous['fuel'][-1] if previous else slot['fuel'][0] == initial_state.agents[agent].fuel)
            model.Add(slot['remaining'][0] == 0)
            model.Add(slot['remaining'][-1] == 0)
            model.Add(slot['target'][0] == slot['position'][0])
            model.Add(slot['cost'][0] == 0)
        self.slots.append(slots)
        for agent, slot in enumerate(slots):
            hints = movement_hints(board, initial_state.agents[agent], self.hint_roads[offset], actions[agent], steps)
            for step in range(steps + 1):
                model.AddHint(slot['position'][step], self.frames[offset][step]['agents'][agent]['cell'])
                model.AddHint(slot['fuel'][step], self.frames[offset][step]['agents'][agent]['fuel'])
            model.AddHint(slot['remaining'][0], 0)
            model.AddHint(slot['target'][0], initial_state.agents[agent].pos)
            model.AddHint(slot['cost'][0], 0)
            for step in range(steps):
                position, destination = slot['position'][step], slot['destination'][step]
                rest = self.equal(slot['remaining'][step], 0, f'rest_{offset}_{agent}_{step}')
                last = self.equal(slot['remaining'][step], 1, f'last_{offset}_{agent}_{step}')
                ongoing = model.NewBoolVar(f'ongoing_{offset}_{agent}_{step}')
                model.Add(slot['remaining'][step] >= 2).OnlyEnforceIf(ongoing)
                model.Add(slot['remaining'][step] < 2).OnlyEnforceIf(ongoing.Not())
                wait = slot['wait'][step]
                allowed = self.allowed_positions[offset, agent, step]
                model.AddAllowedAssignments([position, destination, wait], [row for row in self.adjacency if row[0] in allowed])
                model.Add(wait == 1).OnlyEnforceIf(rest.Not())
                base_time = model.NewIntVar(1, 4, f'base_time_{offset}_{agent}_{step}')
                base_fuel = model.NewIntVar(0, 2, f'base_fuel_{offset}_{agent}_{step}')
                model.AddElement(position, times, base_time)
                model.AddElement(position, fuel_costs, base_fuel)
                duration = model.NewIntVar(1, 4, f'duration_{offset}_{agent}_{step}')
                cost = model.NewIntVar(0, 2, f'new_cost_{offset}_{agent}_{step}')
                model.Add(duration == 1).OnlyEnforceIf(wait)
                model.Add(duration == base_time).OnlyEnforceIf(wait.Not())
                if self.roles[agent] == Kind.REFUEL:
                    model.Add(cost == 0)
                else:
                    model.Add(cost == 0).OnlyEnforceIf(wait)
                    model.Add(cost == base_fuel).OnlyEnforceIf(wait.Not())
                    model.Add(slot['fuel'][step] >= cost).OnlyEnforceIf(rest)
                instant = self.equal(duration, 1, f'instant_{offset}_{agent}_{step}')
                model.Add(slot['remaining'][step + 1] == duration - 1).OnlyEnforceIf(rest)
                model.Add(slot['remaining'][step + 1] == slot['remaining'][step] - 1).OnlyEnforceIf(rest.Not())
                model.Add(slot['position'][step + 1] == destination).OnlyEnforceIf([rest, instant])
                model.Add(slot['position'][step + 1] == position).OnlyEnforceIf([rest, instant.Not()])
                model.Add(slot['position'][step + 1] == slot['target'][step]).OnlyEnforceIf(last)
                model.Add(slot['position'][step + 1] == position).OnlyEnforceIf(ongoing)
                model.Add(slot['target'][step + 1] == destination).OnlyEnforceIf(rest)
                model.Add(slot['target'][step + 1] == slot['target'][step]).OnlyEnforceIf(rest.Not())
                model.Add(slot['cost'][step + 1] == cost).OnlyEnforceIf(rest)
                model.Add(slot['cost'][step + 1] == slot['cost'][step]).OnlyEnforceIf(rest.Not())
                paid = model.NewIntVar(0, 2, f'paid_{offset}_{agent}_{step}')
                model.Add(paid == cost).OnlyEnforceIf([rest, instant])
                model.Add(paid == 0).OnlyEnforceIf([rest, instant.Not()])
                model.Add(paid == slot['cost'][step]).OnlyEnforceIf(last)
                model.Add(paid == 0).OnlyEnforceIf(ongoing)
                if self.roles[agent] == Kind.REFUEL:
                    model.Add(slot['fuel'][step + 1] == 0)
                else:
                    contacts = [self.equal(slot['position'][step + 1], slots[tanker]['position'][step + 1],
                                           f'contact_{offset}_{agent}_{tanker}_{step}') for tanker in self.tankers]
                    contact = model.NewBoolVar(f'refueled_{offset}_{agent}_{step}')
                    model.AddMaxEquality(contact, contacts or [0])
                    model.Add(slot['fuel'][step + 1] == board.fuel_limit).OnlyEnforceIf(contact)
                    model.Add(slot['fuel'][step + 1] == slot['fuel'][step] - paid).OnlyEnforceIf(contact.Not())
                target, stored_cost, destination_hint, wait_hint, remaining = hints[step]
                model.AddHint(slot['destination'][step], destination_hint)
                model.AddHint(wait, wait_hint)
                model.AddHint(slot['remaining'][step + 1], remaining)
                model.AddHint(slot['target'][step + 1], target)
                model.AddHint(slot['cost'][step + 1], stored_cost)
        day_brands = {}
        for brand in self.brands:
            visits = [self.occupies(offset, agent, step, spot.pos) for spot in board.spots.values()
                      if spot.brand == brand and spot.stocks > 0 for agent in self.patrols for step in range(1, steps + 1)]
            value = model.NewBoolVar(f'brand_{offset}_{brand}')
            model.AddMaxEquality(value, visits)
            model.AddHint(value, int(any(brand in [board.spots[p].brand for p in frame['collected']] for frame in self.frames[offset])))
            day_brands[brand] = value
        self.daily_brands.append(day_brands)
        self.traffic.append({position: sum(self.occupies(offset, agent, step, position)
                                          for agent in range(len(self.roles)) for step in range(steps))
                             for position, terrain in enumerate(board.cells) if terrain == Terrain.ROAD})

    def decode(self, solver):
        state = self.initial
        for offset, slots in enumerate(self.slots):
            day = self.first_day + offset
            actions = []
            for agent, slot in enumerate(slots):
                commands = []
                for step in range(self.board.day_steps[day]):
                    if solver.Value(slot['remaining'][step]):
                        continue
                    source, target = solver.Value(slot['position'][step]), solver.Value(slot['destination'][step])
                    if source == target:
                        if commands and commands[-1] < 0:
                            commands[-1] -= 1
                        else:
                            commands.append(-1)
                    else:
                        commands.append(next(direction for direction, cell in self.board.neighbors(source) if cell == target))
                actions.append(commands)
            roads = next_roads(self.board, state.traffic)
            actual = simulate_day(self.board, state.agents, roads, actions, self.board.day_steps[day], capture=True)
            for step, frame in enumerate(actual.frames):
                for agent, car in enumerate(frame['agents']):
                    if car['cell'] != solver.Value(slots[agent]['position'][step]) or car['fuel'] != solver.Value(slots[agent]['fuel'][step]):
                        raise ValueError(f'CP-SAT trajectory differs from simulator at day {day}, step {step}, agent {agent}')
            expected = {brand for brand, value in self.daily_brands[offset].items() if solver.Value(value)}
            if expected != actual.brands:
                raise ValueError('CP-SAT coverage differs from simulator')
            state = extend(self.board, state, actions, day)
        return state


    def preserve_suffix(self, warm_rows):
        """Preserve the exact next two road states and sufficient terminal fuel."""
        for agent, car in enumerate(self.baseline.agents):
            self.model.Add(self.slots[-1][agent]['position'][-1] == car.pos)
            self.model.Add(self.slots[-1][agent]['fuel'][-1] >= car.fuel)
        future = self.baseline
        history = list(self.traffic)
        first = self.first_day + self.days
        for day in range(first, min(first + 2, len(self.board.day_steps))):
            roads = next_roads(self.board, future.traffic)
            for position, status in roads.items():
                count = sum(record.get(position, 0) for record in history[-2:])
                busy = traffic_cutoff(self.board.busy_threshold, self.board.players)
                jam = traffic_cutoff(self.board.jammed_threshold, self.board.players)
                if status == 2:
                    self.model.Add(count >= jam)
                else:
                    self.model.Add(count < jam)
                    self.model.Add(count >= busy if status == 1 else count < busy)
            future = extend(self.board, future, warm_rows[day]['actions'], day)
            if future is None:
                raise ValueError('Warm suffix does not replay')
            history.append(future.traffic[-1])


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--warm', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--start-day', type=int, default=1)
    parser.add_argument('--days', type=int)
    parser.add_argument('--seconds', type=float, default=120)
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--seed', type=int, default=20261114)
    parser.add_argument('--free-agents', type=int, nargs='+')
    parser.add_argument('--free-days', type=int, nargs='+')
    parser.add_argument('--preserve-suffix', action='store_true')
    parser.add_argument('--require-improvement', action='store_true')
    parser.add_argument('--terminal-fuel', action='store_true', help='Prefer more terminal fuel after maximizing both coverage criteria')
    parser.add_argument('--minimum-terminal-fuel', type=int,
                        help='Require this much fuel on every patrol at the end of the selected window')
    parser.add_argument('--verify-hint', action='store_true')
    args = parser.parse_args()
    began = monotonic()
    source = Path(__file__).read_bytes()
    digest = sha256(source).hexdigest()
    source_path = Path(args.output).with_suffix('.source.py')
    source_path.parent.mkdir(parents=True, exist_ok=True)
    source_path.write_bytes(source)
    fingerprints = {name: sha256((ROOT / name).read_bytes()).hexdigest() for name in
                    ('hexudon/models.py', 'hexudon/simulator.py', 'experiments/legacy/practice_trajectory.py',
                     'experiments/legacy/compare_current_best.py', 'versions/coordinated-v2/source/hexudon/models.py',
                     'versions/coordinated-v2/source/hexudon/simulator.py')}
    print('experiment', vars(args), 'source_sha256', digest, 'ortools', ortools.__version__, flush=True)
    warm = read(args.warm)
    fixture = ROOT / warm['fixture']
    fixture_digest = sha256(fixture.read_bytes()).hexdigest()
    if warm.get('fixture_sha256', fixture_digest) != fixture_digest:
        parser.error('Warm replay belongs to a different fixture snapshot')
    board, roles = Board.from_json(read(fixture)), warm['roles']
    if args.minimum_terminal_fuel is not None and not 0 <= args.minimum_terminal_fuel <= board.fuel_limit:
        parser.error('Terminal fuel minimum must be inside the map fuel capacity')
    first = args.start_day - 1
    days = args.days if args.days is not None else len(board.day_steps) - first
    if not 0 <= first < first + days <= len(board.day_steps) or args.seconds <= 0 or args.workers <= 0:
        parser.error('Choose a playable window and positive solver limits')
    if len(warm['rows']) < first + days:
        parser.error('Warm replay must contain every day of the selected window')
    if args.preserve_suffix and len(warm['rows']) != len(board.day_steps):
        parser.error('Preserving the suffix requires a complete warm replay')
    if args.free_agents is not None and any(not 0 <= agent < len(roles) for agent in args.free_agents):
        parser.error('Free agent indices must belong to the selected fleet')
    if args.free_days is not None and any(not first < day <= first + days for day in args.free_days):
        parser.error('Free days must belong to the selected window')
    prefix = dict(rows=warm['rows'][:first], score=warm['rows'][first - 1]['score'] if first else [0, 0, 0])
    state = load_prefix(board, roles, prefix)
    verified_warm = load_prefix(board, roles, warm)
    warm_rows = verified_warm.rows
    future_brands = {brand for row in warm_rows[first + days:] for brand in row['daily_brands']} if args.preserve_suffix else set()
    model = GridCoverage(board, roles, state, warm_rows, first, days, future_brands,
                         free_agents=args.free_agents, free_days=args.free_days, preserve_suffix=args.preserve_suffix,
                         terminal_fuel=args.terminal_fuel)
    if args.preserve_suffix:
        model.preserve_suffix(warm_rows)
    if args.require_improvement:
        model.model.Add(model.coverage_objective > model.baseline_objective)
    if args.minimum_terminal_fuel is not None:
        for agent in model.patrols:
            model.model.Add(model.slots[-1][agent]['fuel'][-1] >= args.minimum_terminal_fuel)
    baseline = model.baseline
    if args.preserve_suffix:
        for day in range(first + days, len(board.day_steps)):
            baseline = extend(board, baseline, warm_rows[day]['actions'], day)
            if baseline is None:
                raise ValueError('Warm suffix does not replay')
    built = monotonic()
    print('built', round(built - began, 3), 'seconds', model.model.ModelStats(), flush=True)
    validation = model.model.Validate()
    if validation:
        raise ValueError(validation)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = args.seconds
    solver.parameters.num_search_workers = args.workers
    solver.parameters.random_seed = args.seed
    solver.parameters.fix_variables_to_their_hinted_value = args.verify_hint
    status = solver.Solve(model.model)
    report = dict(parameters=vars(args), fixture=warm['fixture'], fixture_sha256=fixture_digest,
                  roles=roles, source_sha256=digest, source_snapshot=str(source_path), source_fingerprints=fingerprints,
                  warm_sha256=sha256(Path(args.warm).read_bytes()).hexdigest(),
                  traffic='Own-team traffic, scaled by the fixture player count',
                  ortools_version=ortools.__version__, status=solver.StatusName(status),
                  bound_scope='Fixed hinted trajectory' if args.verify_hint else 'Fixed initial state and vehicle roles',
                  build_seconds=built - began, solve_seconds=monotonic() - built,
                  baseline_score=list(baseline.score()), solver_statistics=solver.ResponseStats())
    if not args.verify_hint and (args.free_agents is not None or args.free_days is not None):
        report['bound_scope'] += ', with recorded positions outside the selected neighborhood'
    if args.preserve_suffix:
        report['bound_scope'] += ', preserving terminal positions, minimum fuel, and the next two road states'
    if args.minimum_terminal_fuel is not None:
        report['bound_scope'] += f', with terminal patrol fuel at least {args.minimum_terminal_fuel}'
    if status in (cp_model.FEASIBLE, cp_model.OPTIMAL):
        candidate = model.decode(solver)
        if args.preserve_suffix:
            for day in range(first + days, len(board.day_steps)):
                candidate = extend(board, candidate, warm_rows[day]['actions'], day)
                if candidate is None:
                    raise ValueError('Suffix replay failed after the CP-SAT window')
        best = candidate if candidate.score() >= baseline.score() else baseline
        report.update(score=list(best.score()), rows=best.rows, candidate_score=list(candidate.score()),
                      candidate_rows=candidate.rows, objective=solver.ObjectiveValue(),
                      objective_bound=solver.BestObjectiveBound(), objective_scale=model.objective_scale,
                      coverage_value=solver.Value(model.coverage_objective),
                      coverage_bound=floor(solver.BestObjectiveBound() / model.objective_scale))
        if len(best.rows) == len(board.day_steps):
            report['replay'] = replay(read(fixture), best.rows, roles, final=report['score'], full_record=False)
            report['candidate_replay'] = replay(read(fixture), candidate.rows, roles, final=report['candidate_score'], full_record=False)
        print('verified', report['candidate_score'], 'retained', report['score'], flush=True)
    save(args.output, report)
    print(report['status'], report['bound_scope'], flush=True)


if __name__ == '__main__':
    main()

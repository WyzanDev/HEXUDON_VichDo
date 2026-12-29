"""Compare two-day road reservation with the saved Practice trajectory."""
from collections import Counter
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'experiments/legacy')]

import coverage_rollout
from hexudon.core.models import Terrain
from hexudon.core.simulator import next_roads
from practice_forecast import RoadForecast
from practice_rollout import _Access
from practice_trajectory import candidate_states


class RoadReservationRollout(coverage_rollout.CoverageRollout):
    def expand(self, state, day, slot, *, probe):
        candidates = super().expand(state, day, slot, probe=probe)
        horizon = self.board.day_steps
        # Reuse the existing planner on days that can contaminate a short day.
        windows = range(day + 1, min(day + 3, len(horizon)))
        if all(horizon[future] > 79 for future in windows):
            return candidates
        patrol_positions = tuple(agent.pos for agent in state.agents)
        hint, _ = max(self.elites, key=lambda pair: (
            sum(left == right for left, right in zip(pair[0][day]['positions'], patrol_positions, strict=True)),
            pair[1][-1].score(),
        ))
        roads = next_roads(self.board, state.traffic)
        previous = state.traffic[-1] if state.traffic else {}
        after = self.anchor[day + 1].traffic[-1]
        later = self.usage[day + 2] if day + 2 < len(horizon) else Counter()
        forecast = RoadForecast(self.board, roads, self.anchor[day].traffic[-1], Counter(previous), after,
                                self.usage[day + 1], later, scale=self.args.directed_traffic)
        # Separate arterial corridors used by the planned short-day routes.
        # Vary the strength across beam slots, with extra cost before consecutive short days.
        weight = (3, 5, 8)[slot % 3]
        for future in windows:
            if horizon[future] > 79:
                continue
            for position, count in self.usage[future].items():
                if self.board.cells[position] == Terrain.ROAD:
                    forecast.tolls[position] = forecast.tolls.get(position, 0) + weight * min(4, count)
        extra = candidate_states(
            self.board, state, day, _Access(self.terminal_cost), hint,
            seed=self.args.seed + 11003 + day * 1009 + slot * 211 + 91 * probe,
            iterations=self.args.probe_iterations if probe else self.args.iterations,
            combinations=self.args.probe_combinations if probe else self.args.combinations,
            toll=weight, forecast=forecast,
        )
        return candidates + extra


if __name__ == '__main__':
    coverage_rollout.CoverageRollout = RoadReservationRollout
    coverage_rollout.main()

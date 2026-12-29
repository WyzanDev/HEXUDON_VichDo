"""Same-state test of waiting for an initial tanker visit on real PvP observations."""
from dataclasses import asdict
import argparse
import hashlib
import json
from pathlib import Path
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hexudon.hybrid import HybridPlan
from hexudon.models import Agent, Board
from hexudon.refuel_start_cover import refine
from hexudon.simulator import simulate_day
from hexudon.team_cover import ensure_native
from hexudon.terminal_access import AccessDecoder
from native_router_eval import use_native_routes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    home = ROOT.parent
    plan = json.loads((home / 'plan.json').read_text())
    output = args.output or home / 'refuel-probe.json'
    assert not output.exists()
    ensure_native()
    rows = []
    with use_native_routes():
        for job in plan['screen']:
            case = json.loads(Path(job['path']).read_text())
            board = Board.from_json(case['config'])
            path = home/'observed-state-screen'/f'{job["label"]}-day{job["day"]}-native.json'
            record = json.loads(path.read_text())['rows'][0]
            agents = [Agent.from_json(a) for a in record['start_agents']]
            roads = {int(p): s for p,s in record['roads'].items()}
            day, steps = record['day'], board.day_steps[record['day']]
            incumbent = HybridPlan(record['actions'], simulate_day(board, agents, roads, record['actions'], steps), [])
            decoder = AccessDecoder(board, agents, roads, steps, set(case['rows'][day]['collected_before']), .25)
            started = monotonic()
            chosen, detail = refine(board, agents, roads, steps, incumbent, decoder)
            elapsed = monotonic()-started
            replay = simulate_day(board, agents, roads, chosen.actions, steps)
            assert (replay.brands, replay.servings, replay.agents, replay.traffic, replay.stock) == (
                chosen.result.brands,chosen.result.servings,chosen.result.agents,chosen.result.traffic,chosen.result.stock)
            assert decoder.key(chosen) >= decoder.key(incumbent)
            rows.append(dict(case=job['label'], day=day, before=[len(incumbent.result.brands),incumbent.result.servings],
                             after=[len(replay.brands),replay.servings], seconds=elapsed, diagnostic=detail,
                             actions=chosen.actions, end_agents=[asdict(a) for a in replay.agents],
                             combined_time_estimate=record['seconds']+elapsed))
            output.write_text(json.dumps(dict(complete=len(rows)==len(plan['screen']),rows=rows,
                              source_sha256=hashlib.sha256((ROOT/'hexudon/refuel_start_cover.py').read_bytes()).hexdigest(),
                              scope='Same-state diagnostic, additional helper time is not integrated with the daily process deadline.'),indent=2)+'\n')
            print(job['label'],day,rows[-1]['before'],rows[-1]['after'],round(elapsed,3),detail.get('fleets'),flush=True)


if __name__ == '__main__':
    main()

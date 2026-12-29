"""H-HM per-day probe on DUMP dirs: same state/roads/incumbent actions; reports today's score (must be unchanged),
stranded far-low patrols and far-patrol fuel before/after, and the edit."""
import json, glob, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / 'pkg-exp-r1/runtime'))
from hexudon.models import Agent, Board
from hexudon.handoff_meet import refine
from hexudon.simulator import simulate_day
for d in sys.argv[1:]:
    for f in sorted(glob.glob(d + '/*.json')):
        run = json.load(open(f)); b = Board.from_json(run['config']); n = imp = 0; tmax = 0; s0 = s1 = 0
        for day in run['days'][:-1]:
            ag = [Agent.from_json(a) for a in day['start']]; roads = {int(k): v for k, v in day['roads'].items()}
            steps = b.day_steps[day['day']]
            t = time.monotonic(); acts, info = refine(b, ag, roads, steps, day['actions']); tmax = max(tmax, time.monotonic() - t)
            n += 1
            if info.get('edits'):
                imp += 1
                r0 = simulate_day(b, ag, roads, day['actions'], steps); r1 = simulate_day(b, ag, roads, acts, steps)
                assert (r0.brands, r0.servings) == (r1.brands, r1.servings)
                print('  ', Path(f).stem[:24], day['day'], info['edits'], [a.fuel for a in r0.agents], '->', [a.fuel for a in r1.agents])
        print(Path(f).stem[:30], 'days', n, 'improved', imp, 'max s', round(tmax, 2), flush=True)

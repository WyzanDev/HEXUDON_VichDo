"""H-R1 per-day paired screen on maquy_replay DUMP files: same day-start state, roads and incumbent (H3S) actions.
Usage: python experiments/goal7/r1_day_screen.py <seconds> <dump dir>... ; prints per day and per map totals."""
import json, glob, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent / 'pkg-exp-r1/runtime'))
from hexudon.models import Agent, Board
from hexudon.simulator import simulate_day
from hexudon.r1_repair import repair, measure
seconds = float(sys.argv[1]); out = []
for d in sys.argv[2:]:
    for f in sorted(glob.glob(d + '/*.json')):
        run = json.load(open(f)); b = Board.from_json(run['config']); brands = set()
        tot = dict(dtypes=0, dserv=0, stall0=0, stall1=0, fuel0=0, fuel1=0, improved=0, days=0, maxs=0)
        for day in run['days']:
            ag = [Agent.from_json(a) for a in day['start']]; roads = {int(k): v for k, v in day['roads'].items()}
            steps = b.day_steps[day['day']]
            r0, res0 = measure(b, ag, roads, steps, day['actions'], brands)
            acts, info = repair(b, ag, roads, steps, day['actions'], brands, seconds=seconds)
            r1, _ = measure(b, ag, roads, steps, acts, brands)
            tot['days'] += 1; tot['dtypes'] += r1[1] - r0[1]; tot['dserv'] += r1[2] - r0[2]
            tot['stall0'] += -r0[3]; tot['stall1'] += -r1[3]; tot['fuel0'] += r0[4]; tot['fuel1'] += r1[4]
            tot['improved'] += acts is not day['actions']; tot['maxs'] = max(tot['maxs'], info.get('seconds', 0))
            out.append(dict(file=Path(f).stem, day=day['day'], r0=list(r0), r1=list(r1), info=info))
            print(Path(f).stem[:26], day['day'], r0, '->', r1, info.get('evaluated'), info.get('seconds'), flush=True)
            brands |= res0.brands  # the incumbent's history drives later days (paired per day)
        print('MAP', Path(f).stem[:26], tot, flush=True)
json.dump(out, open('artifacts/live-maquy-20261117/weakness/r1-screen-%s.json' % int(seconds), 'w'))

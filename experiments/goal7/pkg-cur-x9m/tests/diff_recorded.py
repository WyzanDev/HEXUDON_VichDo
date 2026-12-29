"""x6 S1: replay recorded real capture calls (HEXUDON_SIM_RECORD=dir run -> calls_<pid>.pkl) through the Python and the
native capture path with deep comparison (HEXUDON_SIM_VERIFY machinery). usage: python tests/diff_recorded.py RUNTIME DIR"""
import glob, os, pickle, sys
os.environ['HEXUDON_SIM_VERIFY'] = '1'
os.environ.setdefault('HEXUDON_SIM_VERIFY_DIR', '/tmp')
sys.path.insert(0, sys.argv[1])
from hexudon import simulator, route_master
n = 0
for path in sorted(glob.glob(os.path.join(sys.argv[2], 'calls_*.pkl'))):
    with open(path, 'rb') as handle:
        while True:
            try:
                board, agents, roads, actions, steps = pickle.load(handle)
            except EOFError:
                break
            try:
                result = simulator.simulate_day(board, agents, roads, actions, steps, capture=True)
                route_master.observed_rendezvous(result, agents)
            except (simulator.InvalidPlan, ValueError):
                pass
            n += 1
print('recorded calls compared', n, simulator.VERIFY_STATS)
assert simulator.VERIFY_STATS['mismatch'] == 0 and simulator.VERIFY_STATS['native'] > 0

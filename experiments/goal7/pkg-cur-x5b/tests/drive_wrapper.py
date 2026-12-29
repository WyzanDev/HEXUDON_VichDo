"""Run p3_wrapper.main on a runtime dir with the fake inner solver. argv: <runtime dir> <fake solver> [solver args...].
FAKE_SIM=1 replaces pvp_solver.simulate_day (the wrapper's scoring of candidates) by a table keyed on the plan: waits of the
full day = K0 end state; any other plan = one brand, one serving, patrol 0 loses one fuel."""
import os
import sys
from collections import Counter
from types import SimpleNamespace

runtime, entry, args = sys.argv[1], sys.argv[2], sys.argv[3:]
sys.path.insert(0, runtime)
import pvp_solver as ps  # noqa: E402
import p3_wrapper  # noqa: E402

if os.environ.get('FAKE_SIM') == '1':
    real = ps.simulate_day

    def fake(board, agents, roads, actions, steps, **kw):
        cars = [a.copy() for a in agents]
        if actions[0] == [-steps]:
            return SimpleNamespace(brands=set(), servings=0, agents=cars, traffic=Counter())
        first = next(c for c in cars if int(c.kind) == 0)
        first.fuel = max(0, first.fuel - 1)
        return SimpleNamespace(brands={'b'}, servings=1, agents=cars, traffic=Counter())
    ps.simulate_day = fake
if os.environ.get('FAKE_DEBUG') == '1':  # print the traceback of an exception the wrapper would swallow into a K0 fallback
    import traceback
    _orig = p3_wrapper.choose_h2

    def _dbg(*a, **k):
        try:
            return _orig(*a, **k)
        except Exception:
            traceback.print_exc()
            raise
    p3_wrapper.choose_h2 = _dbg
sys.exit(p3_wrapper.main(entry, args))

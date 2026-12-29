"""Stage 0 probe-compatibility check (advisor condition for Z3): for each of the 9 probe zero-loss days, run ZHR on the
probe's patrol only, with the probe's arm only (MM0 or TAIL for PART), no 'other patrol at-risk' rule, the probe's
meeting tie-break (nearest cell) and one change; compare the end state with the probe arm's end state.
Usage: CF_RUNTIME=experiments/goal7/pkg-zhr/runtime .venv/bin/python -I experiments/goal7/pkg-zhr/tests/probe_compat.py OUT.json"""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_zhr as T  # noqa: E402
import hexudon.handoff_repair as H  # noqa: E402
from hexudon.simulator import simulate_day  # noqa: E402

mod = T.probe()
sets = mod.SETS
orig = H.at_risk
H.CHECK_NEW_RISK, H.MEET_TIE = False, 'near'
out = []
for (key, e), (arm, p) in sorted(T.EXPECTED.items()):
    board, agents, roads, actions, brands = T.day_state(sets, key, e)
    steps = board.day_steps[e]
    H.ARMS = {'MM0'} if arm == 'MM0' else {'TAIL'}
    H.at_risk = lambda *a, _p=p, **k: [_p] if _p in orig(*a, **k) else []
    new, info = H.repair_day(board, agents, roads, steps, actions, board.day_steps[e + 1], collected=brands, max_changes=1)
    H.at_risk = orig
    zend = [[a.pos, a.fuel] for a in simulate_day(board, agents, roads, new, steps).agents]
    alts = [a for a in mod.alternatives(board, roads, agents, actions, steps, p) if a[0] == arm]
    pend = [[a.pos, a.fuel] for a in simulate_day(board, agents, roads, alts[0][1], steps).agents] if alts else None
    out.append({'set': key, 'day': e, 'arm': arm, 'patrol': p, 'fired': info['fired'], 'equal': zend == pend,
                'diff_agents': [i for i, (a, b) in enumerate(zip(zend, pend or [])) if a != b],
                'zhr_change': info['changes'], 'rejected': info['rejected'], 'probe_info': alts[0][2] if alts else None,
                'zhr_end': zend, 'probe_end': pend})
    print(key, e, arm, p, 'fired', info['fired'], 'equal', zend == pend, out[-1]['diff_agents'], info['rejected'],
          [(c['arm'], c['tanker'], c.get('tstar')) for c in info['changes']], alts[0][2] if alts else None)
Path(sys.argv[1]).write_text(json.dumps(out, indent=1))

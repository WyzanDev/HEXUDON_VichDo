"""V6-style live simulation. usage: v6_sim.py OUTJSON CAPDIR DAY DAYSECONDS [PKGDIR]
Arm A (guard run): live env, payload deadline_epoch = start + daySeconds - 1 (what the client sends), solver_state in payload as captured.
Arm B (full run): same, HEXUDON_GUARD=0 and a 600 s deadline -> the plan the solver would submit given unlimited time.
Reports guard fire time, rollout chains finished/submitted, last line (name, actions sha), equality with arm B, orphans."""
import hashlib, json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent)); sys.dont_write_bytecode = True
import test_guard_zygote as t
out, cap, day, ds = sys.argv[1], Path(sys.argv[2]), int(sys.argv[3]), float(sys.argv[4])
pkg = Path(sys.argv[5]) if len(sys.argv) > 5 else t.PKG
def sha(line): return hashlib.sha256(json.dumps(json.loads(line)['actions'], separators=(',', ':')).encode()).hexdigest()[:12]
res = {'cap': str(cap), 'day': day, 'daySeconds': ds}
for arm, budget, extra in (('guard', ds - 1, {}), ('full', 600.0, {'HEXUDON_GUARD': '0'})):
    time.sleep(8)
    r = t.Day(budget, cap=cap, day=day, env_extra=extra, pkg=pkg)
    r.watch_zygote(4); rc = r.p.wait(700); time.sleep(0.6)
    g = [json.loads(l.split(' ', 1)[1]) for l in r.err if l.startswith('HEXUDON_GUARD ')]
    last = json.loads(r.lines[-1][1])
    res[arm] = dict(rc=rc, wall_last_line=round(r.lines[-1][0], 2), n_lines=len(r.lines), line_times=[round(x[0], 2) for x in r.lines],
                    line_names=[json.loads(x[1])['diagnostics'].get('name') for x in r.lines], line_sha=[sha(x[1]) for x in r.lines],
                    guard_log=g, guard_flag=last['diagnostics'].get('p3h', {}).get('guard'), last_name=last['diagnostics'].get('name'),
                    last_sha=sha(r.lines[-1][1]), zygote_seen=r.zy_seen, orphans=t.tagged(r.tag),
                    memo_left=[n for n in __import__('os').listdir(r.memo_root) if n.startswith('hexudon-memo-')])
    r.cleanup()
res['plan_equal_full'] = res['guard']['last_sha'] == res['full']['last_sha']
json.dump(res, open(out, 'w'), indent=1); print(json.dumps(res, indent=1))

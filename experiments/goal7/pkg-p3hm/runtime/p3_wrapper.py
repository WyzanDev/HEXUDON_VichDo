"""P3 wrapper (26/11/2026, design: p3-rollout-20261126/IMPL_DESIGN.md).

Three tied-day candidate plans (HEXUDON_P2_KEY 0 = pkg-wb, A, B) are produced by parallel inner solver calls. Candidates whose
key2 = (|C u brands|, |brands|) is not below K0's are scored by a 0.25x-work pkg-wb rollout of day d+1 on the solver's own road
forecast (next_roads on the history the solver would see after day d, its own traffic included). Pick = max (key2, rollout
types, rollout servings + today's servings), ties K0 > A > B. Any failure falls back to K0's stdout, or to the plain solver.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
import json
import os
import subprocess
import sys

KEYS = ('0', 'A', 'B')
HOLD = {}
LIVE_KEYS = ('endsAt', 'day_deadline_in', 'remaining_seconds', 'remainingSeconds')


def run_inner(entry, argv, stdin_text, env_extra):
    env = dict(os.environ)
    env.setdefault('PYTHONHASHSEED', '0')
    env.update(env_extra)
    env['HEXUDON_P3_INNER'] = '1'
    p = subprocess.run([sys.executable, str(entry), *argv], input=stdin_text, text=True, capture_output=True, env=env)
    if p.returncode:
        raise RuntimeError(f'inner exit {p.returncode}: {p.stderr[-300:]}')
    out = json.loads(p.stdout)
    if not isinstance(out.get('actions'), list):
        raise RuntimeError('inner output without actions')
    return p.stdout, out


def players_override(argv):
    for i, a in enumerate(argv):
        if a == '--players' and i + 1 < len(argv):
            return int(argv[i + 1])
        if a.startswith('--players='):
            return int(a.split('=', 1)[1])
    return 0


def plain(entry, argv, stdin_text):
    env = dict(os.environ)
    env.setdefault('PYTHONHASHSEED', '0')
    env['HEXUDON_P3_INNER'] = '1'
    p = subprocess.run([sys.executable, str(entry), *argv], input=stdin_text, text=True, capture_output=True, env=env)
    sys.stdout.write(p.stdout)
    sys.stderr.write(p.stderr)
    return p.returncode


def forecast_roads(ps, board, history, own, roads, traffic):
    """The solver's own tomorrow forecast (pvp_solver.second_candidate_wb): next_roads on [*history, own traffic]; naive
    (today's roads) when no contiguous history exists, as the solver does."""
    from hexudon.simulator import next_roads
    hist = [*history, traffic] if history is not None else None
    if hist is None:
        return dict(roads), 'naive'
    return next_roads(board, hist), 'solver'


def choose(entry, argv, stdin_text, payload, notes):
    import pvp_solver as ps
    from hexudon.models import Agent, road_statuses
    from hexudon.simulator import simulate_day
    config = ps.response_data(payload['responses']['config'])
    obs = ps.response_data(payload['responses']['day'])
    if not obs.get('agents') or obs.get('day', -1) < 0:
        return None  # fleet selection request: plain
    d = obs['day']
    override = players_override(argv)
    board0 = ps.normalize_board(config, obs)
    if override:
        board0 = replace(board0, players=override)
    if not 0 <= d < len(board0.day_steps) - 1:
        return None  # last day (or invalid day): K0 only
    with ThreadPoolExecutor(3) as pool:
        futs = {k: pool.submit(run_inner, entry, argv, stdin_text, {'HEXUDON_P2_KEY': k}) for k in KEYS}
        res = {}
        for k in KEYS:
            try:
                res[k] = futs[k].result()
            except Exception as e:  # noqa: BLE001
                notes.append(f'cand {k} failed: {str(e)[:200]}')
    if '0' not in res:
        return None
    k0_text, k0 = res['0']
    HOLD['k0'] = res['0']
    # state the solver itself sees on day d (pvp_solver.solve_request)
    agents = [Agent.from_json(a) for a in obs['agents']]
    roads = road_statuses(obs)
    steps = board0.day_steps[d]
    collected, history, own = ps.history_state(board0, payload.get('x_history', []), d)
    players = int((k0.get('diagnostics') or {}).get('players') or board0.players)
    board = replace(board0, players=players)
    if players > 1 and d > 0:
        history = ps.inferred_history(board, [Counter(t) for t in own] if own else None, roads)
    elif players > 1:
        history = None
    team = obs.get('team', {})
    if isinstance(team, dict) and isinstance(team.get('distinct_types'), list):
        collected.update(team['distinct_types'])
    saved = payload.get('solver_state')
    if isinstance(saved, dict) and saved.get('board') == ps.seed_fingerprint(replace(board0, players=1)) \
            and saved.get('day') == d and saved.get('agents') == [dict(kind=int(a.kind), pos=a.pos, fuel=a.fuel) for a in agents]:
        collected.update(saved.get('brands', []))
    cands = {}
    for k in KEYS:
        if k not in res:
            continue
        text, out = res[k]
        r = ps.simulate_day(board, agents, roads, out['actions'], steps)
        key2 = (len(collected | r.brands), len(r.brands))
        cands[k] = dict(text=text, out=out, res=r, key2=key2, today=(len(r.brands), r.servings),
                        end=tuple((int(a.kind), a.pos, a.fuel) for a in r.agents))
    elig = [k for k in KEYS if k in cands and cands[k]['key2'] >= cands['0']['key2']]
    summary = {k: dict(key2=list(c['key2']), today=list(c['today'])) for k, c in sorted(cands.items())}
    ends = {cands[k]['end'] for k in elig}
    if len(elig) == 1 or len(ends) == 1:
        notes.append('single eligible end state')
        return k0_text, k0, '0', summary, 'n/a'
    # rollouts, one per distinct eligible end state
    jobs, order = {}, []
    for k in elig:
        c = cands[k]
        if c['end'] in jobs:
            continue
        nroads, fc = forecast_roads(ps, board, history, own, roads, c['res'].traffic)
        nobs = deepcopy(obs)
        nobs['day'] = d + 1
        nobs['agents'] = [dict(kind=a[0], pos=a[1], fuel=a[2]) for a in c['end']]
        for key in LIVE_KEYS:
            nobs.pop(key, None)
        if 'traffics' in nobs:
            nobs['traffics'] = [dict(pos=p, status=s) for p, s in sorted(nroads.items())]
            nobs.pop('road_condition', None)
        else:
            nobs['road_condition'] = {str(p): s for p, s in sorted(nroads.items())}
        if isinstance(nobs.get('team'), dict) and isinstance(nobs['team'].get('distinct_types'), list):
            nobs['team']['distinct_types'] = sorted(collected | c['res'].brands)
        state = deepcopy(c['out'].get('solver_state'))
        if isinstance(state, dict):
            state['continuation'] = None
        pay = deepcopy(payload)
        pay['responses']['day'] = dict(status=200, data=nobs) if 'data' in payload['responses']['day'] else nobs
        pay['x_history'] = [*(payload.get('x_history') or []),
                            dict(day=d, actions=c['out']['actions'], day_data=deepcopy(obs))]
        pay['solver_state'] = state
        jobs[c['end']] = (pay, nroads, fc)
        order.append(c['end'])
    with ThreadPoolExecutor(3) as pool:
        futs = {e: pool.submit(run_inner, entry, argv, json.dumps(jobs[e][0]),
                               {'HEXUDON_WB_SCALE': '0.25', 'HEXUDON_P2_KEY': '0'}) for e in order}
        rolled = {}
        for e in order:
            _, rout = futs[e].result()  # failure -> caller falls back to K0
            nroads = jobs[e][1]
            r2 = simulate_day(board, [Agent.from_json(dict(kind=a[0], pos=a[1], fuel=a[2])) for a in e], nroads,
                              rout['actions'], board.day_steps[d + 1])
            rolled[e] = (len(r2.brands), r2.servings)
    fcs = sorted({v[2] for v in jobs.values()})
    best = None
    for k in KEYS:
        if k not in elig:
            continue
        c = cands[k]
        r2 = rolled[c['end']]
        c['rollout'] = list(r2)
        score = (c['key2'], r2[0], r2[1] + c['today'][1])
        summary[k]['rollout'] = list(r2)
        if best is None or score > best[0]:
            best = (score, k)
    pick = best[1]
    return cands[pick]['text'], cands[pick]['out'], pick, summary, '+'.join(fcs)


def memo_dir_setup():
    """Stage 2 (p3hd): one shared helper-memo directory per wrapper run (= per day), removed at exit.
    HEXUDON_MEMO=0 disables; HEXUDON_MEMO_ROOT overrides /dev/shm. Stale directories of dead wrappers are swept."""
    import atexit
    import shutil
    import tempfile
    if os.environ.get('HEXUDON_MEMO', '1') == '0' or os.environ.get('HEXUDON_MEMO_DIR'):
        return
    base = os.environ.get('HEXUDON_MEMO_ROOT') or ('/dev/shm' if os.path.isdir('/dev/shm') else tempfile.gettempdir())
    try:
        for name in os.listdir(base):
            if name.startswith('hexudon-memo-'):
                pid = name.split('-')[2]
                if pid.isdigit() and not os.path.exists(f'/proc/{pid}'):
                    shutil.rmtree(os.path.join(base, name), ignore_errors=True)
        path = tempfile.mkdtemp(prefix=f'hexudon-memo-{os.getpid()}-', dir=base)
    except OSError:
        return
    os.environ['HEXUDON_MEMO_DIR'] = path
    atexit.register(shutil.rmtree, path, True)


def main(entry, argv):
    memo_dir_setup()
    mt_start(entry)
    if os.environ.get('HEXUDON_P3') == '3':
        return main_t(entry, argv)
    stdin_text = sys.stdin.read()
    notes = []
    p3h = os.environ.get('HEXUDON_P3') == '2'
    try:
        payload = json.loads(stdin_text)
        if p3h and MT['sched']:
            got = choose_h_mt(entry, argv, stdin_text, payload, notes)
        else:
            got = choose_h(entry, argv, stdin_text, payload, notes) if p3h else choose(entry, argv, stdin_text, payload, notes)
    except Exception as e:  # noqa: BLE001
        notes.append(f'p3 error: {repr(e)[:300]}')
        got = None
    finally:
        if MT['on']:
            kill_all()
    if got is None:
        # last day / role request / failure: K0 alone (plain solver with key 0)
        try:
            text, out = HOLD.get('k0') or run_inner(entry, argv, stdin_text, {'HEXUDON_P2_KEY': '0'})
        except Exception:  # noqa: BLE001
            return plain(entry, argv, stdin_text)
        sys.stdout.write(text)
        return 0
    if p3h:
        text, out, info = got
        diag = out.get('diagnostics')
        if isinstance(diag, dict):
            info['fallback'] = notes
            diag['p3h'] = info
            text = json.dumps(out, separators=(',', ':')) + '\n'
        sys.stdout.write(text)
        return 0
    text, out, pick, summary, fc = got
    diag = out.get('diagnostics')
    if isinstance(diag, dict):
        diag['p3'] = dict(candidates=summary, pick=pick, forecast=fc, fallback=notes)
        text = json.dumps(out, separators=(',', ':')) + '\n'
    sys.stdout.write(text)
    return 0


# ---------------------------------------------------------------------------------------------------------------------
# P3-H (HEXUDON_P3=2): seed portfolio + rollout to the end of the match (design: goal-20261126/iter1/P3H_DESIGN.md)

def argv_seed(argv):
    for i, a in enumerate(argv):
        if a == '--seed' and i + 1 < len(argv):
            return int(argv[i + 1])
        if a.startswith('--seed='):
            return int(a.split('=', 1)[1])
    return 20261108  # pvp_solver default


def with_seed(argv, seed):
    out, skip = [], False
    for i, a in enumerate(argv):
        if skip:
            skip = False
        elif a == '--seed':
            skip = True
        elif not a.startswith('--seed='):
            out.append(a)
    return [*out, '--seed', str(seed)]


def cand_spec(name, argv, seed):
    """-> (argv, env) of candidate: K0, KA, KB, Sk."""
    if name == 'K0':
        return argv, {'HEXUDON_P2_KEY': '0'}
    if name in ('KA', 'KB'):
        return argv, {'HEXUDON_P2_KEY': name[1]}
    if name[0] == 'S' and name[1:].isdigit():
        return with_seed(argv, seed + int(name[1:])), {'HEXUDON_P2_KEY': '0'}
    raise ValueError(f'bad candidate {name}')


def day_obs(base, day, agents, nroads, distinct):
    nobs = deepcopy(base)
    nobs['day'] = day
    nobs['agents'] = [dict(kind=a[0], pos=a[1], fuel=a[2]) for a in agents]
    for key in LIVE_KEYS:
        nobs.pop(key, None)
    if 'traffics' in nobs:
        nobs['traffics'] = [dict(pos=p, status=s) for p, s in sorted(nroads.items())]
        nobs.pop('road_condition', None)
    else:
        nobs['road_condition'] = {str(p): s for p, s in sorted(nroads.items())}
    if isinstance(nobs.get('team'), dict) and isinstance(nobs['team'].get('distinct_types'), list):
        nobs['team']['distinct_types'] = sorted(distinct)
    return nobs


def rollout_chain(entry, argv, payload, obs, board, d, horizon, seed, c, history, collected, roads, own_state):
    """Chain days d+1..d+horizon with the inner solver (0.25x work) from candidate c's end state."""
    from hexudon.models import Agent
    from hexudon.simulator import simulate_day
    cum = set(collected | c['res'].brands)
    cur_obs, cur_actions, cur_roads, traffic = obs, c['out']['actions'], roads, c['res'].traffic
    agents, hist = c['end'], history
    xh = [*(payload.get('x_history') or []), dict(day=d, actions=cur_actions, day_data=deepcopy(obs))]
    state = deepcopy(c['out'].get('solver_state'))
    types = servings = 0
    fcs = set()
    for j in range(d + 1, d + horizon + 1):
        nroads, fc = forecast_roads(None, board, hist, None, cur_roads, traffic)
        fcs.add(fc)
        hist = [*hist, traffic] if hist is not None else None
        nobs = day_obs(obs, j, agents, nroads, cum)
        if isinstance(state, dict):
            state['continuation'] = None
        pay = deepcopy(payload)
        pay['responses']['day'] = dict(status=200, data=nobs) if 'data' in payload['responses']['day'] else nobs
        pay['x_history'] = xh
        pay['solver_state'] = state
        _, rout = run_inner(entry, with_seed(argv, seed), json.dumps(pay),
                            {'HEXUDON_WB_SCALE': '0.25', 'HEXUDON_P2_KEY': '0'})
        r2 = simulate_day(board, [Agent.from_json(dict(kind=a[0], pos=a[1], fuel=a[2])) for a in agents], nroads,
                          rout['actions'], board.day_steps[j])
        cum |= r2.brands
        types += len(r2.brands)
        servings += r2.servings
        agents = tuple((int(a.kind), a.pos, a.fuel) for a in r2.agents)
        xh = [*xh, dict(day=j, actions=rout['actions'], day_data=deepcopy(nobs))]
        state = deepcopy(rout.get('solver_state'))
        cur_roads, traffic = nroads, r2.traffic
    return len(cum), types, servings, sorted(fcs)


def choose_h(entry, argv, stdin_text, payload, notes):
    import pvp_solver as ps
    from hexudon.models import Agent, road_statuses
    config = ps.response_data(payload['responses']['config'])
    obs = ps.response_data(payload['responses']['day'])
    if not obs.get('agents') or obs.get('day', -1) < 0:
        return None
    d = obs['day']
    override = players_override(argv)
    board0 = ps.normalize_board(config, obs)
    if override:
        board0 = replace(board0, players=override)
    last = len(board0.day_steps) - 1
    if not 0 <= d <= last:
        return None
    seed = argv_seed(argv)
    names = [n.strip() for n in os.environ.get('HEXUDON_P3_CANDS', 'K0,KA,S1,S2').split(',') if n.strip()]
    names = ['K0'] + [n for n in names if n != 'K0']
    names = list(dict.fromkeys(names))
    par = max(1, min(4, int(os.environ.get('HEXUDON_P3H_PAR', '4'))))
    with ThreadPoolExecutor(par) as pool:
        futs = {}
        for n in names:
            a, env = cand_spec(n, argv, seed)
            futs[n] = pool.submit(run_inner, entry, a, stdin_text, env)
        res = {}
        for n in names:
            try:
                res[n] = futs[n].result()
            except Exception as e:  # noqa: BLE001
                notes.append(f'cand {n} failed: {str(e)[:200]}')
    if 'K0' not in res:
        return None
    k0_text, k0 = res['K0']
    HOLD['k0'] = res['K0']
    agents = [Agent.from_json(a) for a in obs['agents']]
    roads = road_statuses(obs)
    steps = board0.day_steps[d]
    collected, history, own = ps.history_state(board0, payload.get('x_history', []), d)
    players = int((k0.get('diagnostics') or {}).get('players') or board0.players)
    board = replace(board0, players=players)
    if players > 1 and d > 0:
        history = ps.inferred_history(board, [Counter(t) for t in own] if own else None, roads)
    elif players > 1:
        history = None
    team = obs.get('team', {})
    if isinstance(team, dict) and isinstance(team.get('distinct_types'), list):
        collected.update(team['distinct_types'])
    saved = payload.get('solver_state')
    if isinstance(saved, dict) and saved.get('board') == ps.seed_fingerprint(replace(board0, players=1)) \
            and saved.get('day') == d and saved.get('agents') == [dict(kind=int(a.kind), pos=a.pos, fuel=a.fuel) for a in agents]:
        collected.update(saved.get('brands', []))
    cands = {}
    for n in names:
        if n not in res:
            continue
        text, out = res[n]
        r = ps.simulate_day(board, agents, roads, out['actions'], steps)
        cands[n] = dict(text=text, out=out, res=r, key2=(len(collected | r.brands), len(r.brands)),
                        today=(len(r.brands), r.servings),
                        end=tuple((int(a.kind), a.pos, a.fuel) for a in r.agents))
    elig = [n for n in names if n in cands and cands[n]['key2'] >= cands['K0']['key2']]
    summary = {n: dict(key2=list(c['key2']), today=list(c['today'])) for n, c in cands.items()}
    info = dict(candidates=summary, eligible=elig, H=0, forecast='n/a')

    def done(pick):
        info['pick'] = pick
        return cands[pick]['text'], cands[pick]['out'], info

    if d >= last:
        best = None
        for n in elig:
            s = (cands[n]['key2'], cands[n]['today'][1])
            if best is None or s > best[0]:
                best = (s, n)
        return done(best[1])
    if len(elig) == 1 or len({cands[n]['end'] for n in elig}) == 1:
        notes.append('single eligible end state')
        return done('K0')
    H = last - d if last - d <= 3 else 1
    info['H'] = H
    ends = list(dict.fromkeys(cands[n]['end'] for n in elig))
    rep = {e: next(cands[n] for n in elig if cands[n]['end'] == e) for e in ends}
    seeds = (seed + 100, seed + 101)
    jobs = [(e, s) for e in ends for s in seeds]
    with ThreadPoolExecutor(par) as pool:
        futs = {(e, s): pool.submit(rollout_chain, entry, argv, payload, obs, board, d, H, s, rep[e], history,
                                    collected, roads, None) for e, s in jobs}
        rolled = {k: f.result() for k, f in futs.items()}  # failure -> caller falls back to K0
    fcs = sorted({f for v in rolled.values() for f in v[3]})
    info['forecast'] = '+'.join(fcs)
    best = None
    for n in elig:
        c = cands[n]
        rs = [rolled[(c['end'], s)] for s in seeds]
        mean = lambda i: sum(r[i] for r in rs) / len(rs)
        c['rollout'] = [mean(0), mean(1), mean(2)]
        summary[n]['rollout'] = c['rollout']
        score = (c['key2'][0], mean(0), c['today'][0] + mean(1), c['today'][1] + mean(2))
        if best is None or score > best[0]:
            best = (score, n)
    return done(best[1])


# ---------------------------------------------------------------------------------------------------------------------
# P3-HT (HEXUDON_P3=3): time-limited P3-H (26/11/2026). Candidates K0,KA,S1,S2 run in parallel at work scale FC, rollouts of
# the next days at scale rs; live mode streams K0's line, enforces a wall deadline (start + B - SAFETY) and kills every inner
# process tree (own process group + PR_SET_PDEATHSIG). Fixed-work mode: no stream line, no wall watchdog, deterministic.

import ctypes
import math
import signal
import tempfile
import time

_LIBC = None
LIVE_PROCS = []


def _libc():
    global _LIBC
    if _LIBC is None:
        _LIBC = ctypes.CDLL(None, use_errno=True)
    return _LIBC


def _child_setup():
    os.setsid()
    _libc().prctl(1, int(signal.SIGKILL), 0, 0, 0)  # PR_SET_PDEATHSIG: inner dies with the wrapper


def _proc_start():
    """Monotonic time at which this process started (interpreter start-up included in the day budget)."""
    now = time.monotonic()
    try:
        with open('/proc/uptime') as f:
            up = float(f.read().split()[0])
        with open('/proc/self/stat') as f:
            st = int(f.read().rsplit(')', 1)[1].split()[19])
        age = up - st / os.sysconf('SC_CLK_TCK')
        if 0 <= age < 5:
            return now - age
    except Exception:  # noqa: BLE001
        pass
    return now


def _children_map():
    m = {}
    for n in os.listdir('/proc'):
        if n.isdigit():
            try:
                with open(f'/proc/{n}/stat') as f:
                    ppid = int(f.read().rsplit(')', 1)[1].split()[1])
            except Exception:  # noqa: BLE001
                continue
            m.setdefault(ppid, []).append(int(n))
    return m


def kill_tree(pid):
    """SIGKILL pid, every descendant (the planner worker is in its own session) and pid's process group."""
    for _ in range(3):
        m = _children_map()
        stack, allp = [pid], []
        while stack:
            x = stack.pop()
            allp.append(x)
            stack.extend(m.get(x, []))
        for x in reversed(allp):
            try:
                os.kill(x, signal.SIGKILL)
            except Exception:  # noqa: BLE001
                pass
        try:
            os.killpg(pid, signal.SIGKILL)
        except Exception:  # noqa: BLE001
            pass
        if len(allp) == 1:
            break


class Proc:
    def __init__(self, entry, argv, text, env_extra, live_deadline=None):
        env = dict(os.environ)
        env.setdefault('PYTHONHASHSEED', '0')
        env.update(env_extra)
        env['HEXUDON_P3_INNER'] = '1'
        env['HEXUDON_P3T_PDEATH'] = '1'
        if live_deadline is not None:
            d = json.loads(text)
            d['planning_deadline_monotonic'] = live_deadline
            text = json.dumps(d)
        self.inf, self.out, self.err = tempfile.TemporaryFile(), tempfile.TemporaryFile(), tempfile.TemporaryFile()
        self.inf.write(text.encode())
        self.inf.flush()
        self.inf.seek(0)
        self.t0 = time.monotonic()
        self.t1 = None
        self.p = subprocess.Popen([sys.executable, str(entry), *argv], stdin=self.inf, stdout=self.out, stderr=self.err,
                                  env=env, preexec_fn=_child_setup, close_fds=True)
        LIVE_PROCS.append(self)

    def done(self):
        if self.p.poll() is not None:
            if self.t1 is None:
                self.t1 = time.monotonic()
            return True
        return False

    def result(self):
        size = os.fstat(self.out.fileno()).st_size
        text = os.pread(self.out.fileno(), size, 0).decode()
        if self.p.returncode:
            esize = os.fstat(self.err.fileno()).st_size
            tail = os.pread(self.err.fileno(), esize, 0).decode()[-300:]
            raise RuntimeError(f'inner exit {self.p.returncode}: {tail}')
        lines = [l for l in text.splitlines() if l.strip() and '"actions"' in l]
        if not lines:
            raise RuntimeError('inner output without actions')
        out = json.loads(lines[-1])
        if not isinstance(out.get('actions'), list):
            raise RuntimeError('inner output without actions')
        return lines[-1] + '\n', out

    def kill(self):
        if self.p.poll() is None:
            kill_tree(self.p.pid)
            try:
                self.p.wait(timeout=2)
            except Exception:  # noqa: BLE001
                pass
        if self.t1 is None:
            self.t1 = time.monotonic()

    def close(self):
        for f in (self.inf, self.out, self.err):
            try:
                f.close()
            except Exception:  # noqa: BLE001
                pass
        if self in LIVE_PROCS:
            LIVE_PROCS.remove(self)


def kill_all():
    for pr in list(LIVE_PROCS):
        try:
            pr.kill()
        except Exception:  # noqa: BLE001
            pass
    close_zygote()


def _on_signal(signum, frame):
    kill_all()
    if os.environ.get('HEXUDON_MEMO_DIR'):
        import shutil
        shutil.rmtree(os.environ['HEXUDON_MEMO_DIR'], ignore_errors=True)
    os._exit(128 + signum)


def argv_time(argv, default=27.0):
    for i, a in enumerate(argv):
        if a == '--time' and i + 1 < len(argv):
            return float(argv[i + 1])
        if a.startswith('--time='):
            return float(a.split('=', 1)[1])
    return default


def emit(text):
    sys.stdout.write(text)
    sys.stdout.flush()


def envf(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return float(default)


def chain_gen(argv, payload, obs, board, d, horizon, seed, c, history, collected, roads, rs):
    """rollout_chain as a generator: yields (argv, stdin, env) requests, receives the inner output dict."""
    from hexudon.models import Agent
    from hexudon.simulator import simulate_day
    cum = set(collected | c['res'].brands)
    cur_roads, traffic = roads, c['res'].traffic
    agents, hist = c['end'], history
    xh = [*(payload.get('x_history') or []), dict(day=d, actions=c['out']['actions'], day_data=deepcopy(obs))]
    state = deepcopy(c['out'].get('solver_state'))
    types = servings = 0
    fcs = set()
    for j in range(d + 1, d + horizon + 1):
        nroads, fc = forecast_roads(None, board, hist, None, cur_roads, traffic)
        fcs.add(fc)
        hist = [*hist, traffic] if hist is not None else None
        nobs = day_obs(obs, j, agents, nroads, cum)
        if isinstance(state, dict):
            state['continuation'] = None
        pay = deepcopy(payload)
        pay['responses']['day'] = dict(status=200, data=nobs) if 'data' in payload['responses']['day'] else nobs
        pay['x_history'] = xh
        pay['solver_state'] = state
        rout = yield (with_seed(argv, seed), json.dumps(pay), {'HEXUDON_WB_SCALE': repr(rs), 'HEXUDON_P2_KEY': '0'})
        r2 = simulate_day(board, [Agent.from_json(dict(kind=a[0], pos=a[1], fuel=a[2])) for a in agents], nroads,
                          rout['actions'], board.day_steps[j])
        cum |= r2.brands
        types += len(r2.brands)
        servings += r2.servings
        agents = tuple((int(a.kind), a.pos, a.fuel) for a in r2.agents)
        xh = [*xh, dict(day=j, actions=rout['actions'], day_data=deepcopy(nobs))]
        state = deepcopy(rout.get('solver_state'))
        cur_roads, traffic = nroads, r2.traffic
    return len(cum), types, servings, sorted(fcs)


def choose_t(entry, argv, stdin_text, payload, notes, T):
    import pvp_solver as ps
    from hexudon.models import Agent, road_statuses
    start, live = T['start'], T['live']
    config = ps.response_data(payload['responses']['config'])
    obs = ps.response_data(payload['responses']['day'])
    d0 = obs.get('day', -1)
    requested = argv_time(argv)
    B = ps.wb_seconds(config, obs, requested) if 'day' in obs else requested
    safety = envf('HEXUDON_P3T_SAFETY', 1.5)
    T['B'] = B
    T['deadline'] = start + B - safety if live else None
    Dl = T['deadline']
    inner_dl = None if not live or os.environ.get('HEXUDON_P3T_NOINNERDL') == '1' else Dl - 0.5  # test knob
    fc = envf('HEXUDON_P3T_FC', 0.5)
    k0s = envf('HEXUDON_P3T_K0', fc)
    info = dict(fc=fc, k0_scale=k0s, B=round(B, 3), live=live, H=0, rs=None, n_chains=0, deadline_hit=False)
    T['info'] = info
    if not obs.get('agents') or d0 < 0:
        return None  # fleet selection request: single K0 (handled by the caller)
    d = d0
    override = players_override(argv)
    board0 = ps.normalize_board(config, obs)
    if override:
        board0 = replace(board0, players=override)
    last = len(board0.day_steps) - 1
    if not 0 <= d <= last:
        return None
    steps_today = board0.day_steps[d]
    T['emergency'] = [[-int(steps_today)] for _ in obs['agents']]
    seed = argv_seed(argv)
    names = [n.strip() for n in os.environ.get('HEXUDON_P3_CANDS', 'K0,KA,S1,S2').split(',') if n.strip()]
    names = list(dict.fromkeys(['K0'] + [n for n in names if n != 'K0']))
    par = max(1, min(4, int(os.environ.get('HEXUDON_P3H_PAR', '4'))))
    cand_cut = start + (fc + 0.1) * B if live else None

    def spawn(n):
        a, env = cand_spec(n, argv, seed)
        env = dict(env)
        env['HEXUDON_WB_SCALE'] = repr(k0s if n == 'K0' else fc)
        return make_proc(entry, a, stdin_text, env, inner_dl)

    pending, running, res, failed = list(names), {}, {}, set()
    while True:
        while pending and len(running) < par:
            n = pending.pop(0)
            running[n] = spawn(n)
        for n, pr in list(running.items()):
            if pr.done():
                del running[n]
                try:
                    res[n] = pr.result()
                    info.setdefault('cand_s', {})[n] = round(pr.t1 - start, 2)
                except Exception as e:  # noqa: BLE001
                    failed.add(n)
                    notes.append(f'cand {n} failed: {str(e)[:200]}')
                if n == 'K0' and n in res:
                    T['k0'] = res[n]
                    info['k0_s'] = round(pr.t1 - start, 2)
                    if live:
                        out = dict(res[n][1])
                        out['stream'] = 'k0'
                        emit(json.dumps(out, separators=(',', ':')) + '\n')
                pr.close()
        if not running and not pending:
            break
        now = time.monotonic()
        if live and now >= Dl:
            info['deadline_hit'] = True
            notes.append('deadline in candidate phase: killed ' + ','.join(sorted(running)))
            for pr in running.values():
                pr.kill()
                pr.close()
            running.clear()
            break
        if live and ('K0' in res or 'K0' in failed) and now >= cand_cut:
            notes.append('candidate cut: killed ' + ','.join(sorted(running)))
            for pr in running.values():
                pr.kill()
                pr.close()
            running.clear()
            break
        time.sleep(0.004)
    info['cand_phase_s'] = round(time.monotonic() - start, 2)
    if 'K0' not in res:
        return None
    k0_text, k0 = res['K0']
    agents = [Agent.from_json(a) for a in obs['agents']]
    roads = road_statuses(obs)
    steps = steps_today
    collected, history, own = ps.history_state(board0, payload.get('x_history', []), d)
    players = int((k0.get('diagnostics') or {}).get('players') or board0.players)
    board = replace(board0, players=players)
    if players > 1 and d > 0:
        history = ps.inferred_history(board, [Counter(t) for t in own] if own else None, roads)
    elif players > 1:
        history = None
    team = obs.get('team', {})
    if isinstance(team, dict) and isinstance(team.get('distinct_types'), list):
        collected.update(team['distinct_types'])
    saved = payload.get('solver_state')
    if isinstance(saved, dict) and saved.get('board') == ps.seed_fingerprint(replace(board0, players=1)) \
            and saved.get('day') == d and saved.get('agents') == [dict(kind=int(a.kind), pos=a.pos, fuel=a.fuel) for a in agents]:
        collected.update(saved.get('brands', []))
    cands = {}
    for n in names:
        if n not in res:
            continue
        text, out = res[n]
        r = ps.simulate_day(board, agents, roads, out['actions'], steps)
        cands[n] = dict(text=text, out=out, res=r, key2=(len(collected | r.brands), len(r.brands)),
                        today=(len(r.brands), r.servings),
                        end=tuple((int(a.kind), a.pos, a.fuel) for a in r.agents))
    elig = [n for n in names if n in cands and cands[n]['key2'] >= cands['K0']['key2']]
    summary = {n: dict(key2=list(c['key2']), today=list(c['today'])) for n, c in cands.items()}
    info.update(candidates=summary, eligible=elig)

    def done(pick):
        info['pick'] = pick
        return cands[pick]['text'], cands[pick]['out']

    def by_key2():
        best = None
        for n in elig:
            s = (cands[n]['key2'], cands[n]['today'][1]) if d >= last else cands[n]['key2']
            if best is None or s > best[0]:
                best = (s, n)
        return best[1]

    if d >= last:
        return done(by_key2())
    if len(elig) == 1 or len({cands[n]['end'] for n in elig}) == 1:
        notes.append('single eligible end state')
        return done('K0')
    hmax = int(envf('HEXUDON_P3T_HMAX', 3))
    H = last - d if last - d <= hmax else 1
    ends = list(dict.fromkeys(cands[n]['end'] for n in elig))
    rep = {e: next(cands[n] for n in elig if cands[n]['end'] == e) for e in ends}
    seeds = (seed + 100, seed + 101)
    keys = [(e, s) for e in ends for s in seeds]
    n_chains = len(keys)
    rs = min(0.25, (1 - fc) / (math.ceil(n_chains / par) * H))
    info.update(H=H, n_chains=n_chains, rs=round(rs, 4))
    rsmin = envf('HEXUDON_P3T_RSMIN', 0.03)
    if rs < rsmin:
        notes.append('rs below RSMIN: no rollouts')
        return done(by_key2())
    if live and Dl - time.monotonic() < 0.15 * B:
        notes.append('too little time left: no rollouts')
        return done(by_key2())
    T['roll_start'] = time.monotonic()
    gens = {k: chain_gen(argv, payload, obs, board, d, H, k[1], rep[k[0]], history, collected, roads, rs) for k in keys}
    queue, running, rolled = list(keys), {}, {}

    def issue(k, req):
        a, text, env = req
        running[k] = (gens[k], make_proc(entry, a, text, env, inner_dl))

    while queue or running:
        while queue and len(running) < par:
            k = queue.pop(0)
            try:
                issue(k, next(gens[k]))
            except Exception as e:  # noqa: BLE001
                notes.append(f'chain start failed: {repr(e)[:200]}')
        for k, (g, pr) in list(running.items()):
            if not pr.done():
                continue
            del running[k]
            try:
                _, rout = pr.result()
                pr.close()
                try:
                    issue(k, g.send(rout))
                except StopIteration as stop:
                    rolled[k] = stop.value
            except Exception as e:  # noqa: BLE001
                pr.close()
                notes.append(f'chain {k[1]} failed: {repr(e)[:200]}')
        if live and time.monotonic() >= Dl:
            if queue or running:
                info['deadline_hit'] = True
                notes.append(f'deadline in rollout phase: {len(rolled)}/{n_chains} chains done')
            for g, pr in running.values():
                pr.kill()
                pr.close()
            running.clear()
            break
        time.sleep(0.004)
    info['roll_phase_s'] = round(time.monotonic() - T['roll_start'], 2)
    fcs = sorted({f for v in rolled.values() for f in v[3]})
    info['forecast'] = '+'.join(fcs) if fcs else 'n/a'
    best = None
    for n in elig:
        c = cands[n]
        if any((c['end'], s) not in rolled for s in seeds):
            continue
        rs_ = [rolled[(c['end'], s)] for s in seeds]
        mean = lambda i: sum(r[i] for r in rs_) / len(rs_)
        c['rollout'] = [mean(0), mean(1), mean(2)]
        summary[n]['rollout'] = c['rollout']
        score = (c['key2'][0], mean(0), c['today'][0] + mean(1), c['today'][1] + mean(2))
        if best is None or score > best[0]:
            best = (score, n)
    if best is None or 'rollout' not in cands['K0']:
        notes.append('rollouts incomplete for K0: key2 rule')
        return done(by_key2())
    return done(best[1])


def main_t(entry, argv):
    start = _proc_start()
    live = os.environ.get('HEXUDON_FIXED_WORK') != '1'
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, _on_signal)
    stdin_text = sys.stdin.read()
    notes, T = [], dict(start=start, live=live)
    got = None
    try:
        payload = json.loads(stdin_text)
        got = choose_t(entry, argv, stdin_text, payload, notes, T)
    except Exception as e:  # noqa: BLE001
        notes.append(f'p3t error: {repr(e)[:300]}')
        got = None
    finally:
        kill_all()
    info = T.get('info') or {}
    if got is None:
        got = T.get('k0')
        if got is None:
            single = None
            try:  # fleet selection request / no K0: one plain solver call under the same deadline
                dl = T.get('deadline')
                if dl is None and live:
                    dl = start + argv_time(argv) - 1.5
                pr = make_proc(entry, argv, stdin_text, {'HEXUDON_P2_KEY': '0'}, None if dl is None else dl - 0.5)
                while not pr.done():
                    if live and dl is not None and time.monotonic() >= dl:
                        pr.kill()
                        info['deadline_hit'] = True
                        break
                    time.sleep(0.004)
                if pr.done() and not info.get('deadline_hit'):
                    single = pr.result()
                pr.close()
            except Exception as e:  # noqa: BLE001
                notes.append(f'single call failed: {repr(e)[:200]}')
            finally:
                kill_all()
            got = single
        if got is None:
            if T.get('emergency') is not None:
                notes.append('emergency wait plan')
                got = (None, dict(actions=T['emergency'], diagnostics={}))
            else:
                return 1
        info['pick'] = info.get('pick', 'K0')
    text, out = got
    diag = out.get('diagnostics')
    if isinstance(diag, dict):
        info['fallback'] = notes
        info['total_s'] = round(time.monotonic() - start, 2)
        diag['p3t'] = info
    out.pop('stream', None)
    emit(json.dumps(out, separators=(',', ':')) + '\n')
    return 0


# ---------------------------------------------------------------------------------------------------------------------
# p3hm (27/11/2026): CPU speed / multithreading layer. Every piece has an env switch; HEXUDON_MT=0 gives the pkg-p3hd behaviour.
#   HEXUDON_MT_FORK  warm zygote: inner solves are forked from a pristine pre-imported process (no interpreter start/imports)
#   HEXUDON_MT_SCHED mode 2: one single-threaded event loop; a candidate's rollout chains start as soon as its end state is
#                    known (same representative rule as choose_h, so the same chains with the same inputs)
#   HEXUDON_MT_POOL  per-task exact_routes pool = cpus / tasks running (HEXUDON_EXACT_POOL unchanged when set); outputs do not
#                    depend on the pool size
MT = dict(on=False, fork=False, sched=False, pool=False, zyg=None)


def _flag(name):
    return os.environ.get(name, '1') != '0'


def mt_start(entry):
    on = _flag('HEXUDON_MT') and os.environ.get('HEXUDON_P3_INNER') != '1'
    MT.update(on=on, sched=on and _flag('HEXUDON_MT_SCHED'), pool=on and _flag('HEXUDON_MT_POOL'), fork=False)
    if not on:
        return
    import atexit
    atexit.register(close_zygote)
    # fork-from-zygote only reproduces fresh inner interpreters when the wrapper has the inner's hash seed
    if _flag('HEXUDON_MT_FORK') and sys.flags.hash_randomization == 0 and os.environ.get('PYTHONHASHSEED', '0') == '0' \
            and hasattr(socket, 'send_fds'):
        try:
            from p3_zygote import Zygote
            z = Zygote(os.path.dirname(os.path.abspath(__file__)))
            if z.wait_ready(float(os.environ.get('HEXUDON_MT_ZYG_WAIT', '5'))):
                MT['zyg'] = z
                MT['fork'] = True
            else:
                z.close()
        except Exception:  # noqa: BLE001
            MT['fork'] = False


def close_zygote():
    z = MT.get('zyg')
    if z is not None:
        MT['zyg'] = None
        MT['fork'] = False
        z.close()


import socket  # noqa: E402


class ZProc:
    """Proc-compatible handle of an inner solve forked by the zygote."""

    def __init__(self, z, entry, argv, text, env_extra, live_deadline=None):
        env = dict(env_extra)
        env.setdefault('PYTHONHASHSEED', '0')
        env['HEXUDON_P3_INNER'] = '1'
        env['HEXUDON_P3T_PDEATH'] = '1'
        if live_deadline is not None:
            d = json.loads(text)
            d['planning_deadline_monotonic'] = live_deadline
            text = json.dumps(d)
        self.z = z
        self.inf, self.out, self.err = tempfile.TemporaryFile(), tempfile.TemporaryFile(), tempfile.TemporaryFile()
        self.inf.write(text.encode())
        self.inf.flush()
        self.inf.seek(0)
        self.t0 = time.monotonic()
        self.t1 = None
        self.id = z.submit(entry, argv, env, (self.inf.fileno(), self.out.fileno(), self.err.fileno()))
        LIVE_PROCS.append(self)

    @property
    def st(self):
        return self.z.status[self.id]

    @property
    def returncode(self):
        return self.st['rc']

    def done(self):
        if self.st['rc'] is None:
            self.z.pump()
            if self.z.dead and self.st['rc'] is None:
                self.st['rc'] = -9
        if self.st['rc'] is not None:
            if self.t1 is None:
                self.t1 = time.monotonic()
            return True
        return False

    def result(self):
        size = os.fstat(self.out.fileno()).st_size
        text = os.pread(self.out.fileno(), size, 0).decode()
        if self.st['rc']:
            esize = os.fstat(self.err.fileno()).st_size
            tail = os.pread(self.err.fileno(), esize, 0).decode()[-300:]
            raise RuntimeError(f"inner exit {self.st['rc']}: {tail}")
        lines = [l for l in text.splitlines() if l.strip() and '"actions"' in l]
        if not lines:
            raise RuntimeError('inner output without actions')
        out = json.loads(lines[-1])
        if not isinstance(out.get('actions'), list):
            raise RuntimeError('inner output without actions')
        return lines[-1] + '\n', out

    def kill(self):
        if self.st['rc'] is None:
            end = time.monotonic() + 1.0
            while self.st['pid'] is None and not self.z.dead and time.monotonic() < end:
                self.z.pump(0.01)
            if self.st['pid'] is not None:
                kill_tree(self.st['pid'])
            end = time.monotonic() + 2.0
            while self.st['rc'] is None and not self.z.dead and time.monotonic() < end:
                self.z.pump(0.01)
        if self.t1 is None:
            self.t1 = time.monotonic()

    def close(self):
        for f in (self.inf, self.out, self.err):
            try:
                f.close()
            except Exception:  # noqa: BLE001
                pass
        if self in LIVE_PROCS:
            LIVE_PROCS.remove(self)


def make_proc(entry, argv, text, env_extra, live_deadline=None):
    if MT['fork'] and MT['zyg'] is not None and not MT['zyg'].dead:
        try:
            return ZProc(MT['zyg'], entry, argv, text, env_extra, live_deadline)
        except Exception:  # noqa: BLE001
            pass
    return Proc(entry, argv, text, env_extra, live_deadline)


def pool_env(env, running):
    """Per-task exact_routes pool: the cpus shared by the tasks running when this one starts (default 2 * patrols otherwise)."""
    if MT['pool'] and not os.environ.get('HEXUDON_EXACT_POOL'):
        env = dict(env)
        env['HEXUDON_EXACT_POOL'] = str(max(1, (os.cpu_count() or 4) // max(1, running + 1)))
    return env


class Sched:
    """Single-threaded FIFO scheduler over par slots; results are read by key, so completion order never feeds a decision."""

    def __init__(self, entry, par):
        self.entry, self.par = entry, par
        self.queue, self.running = [], {}
        self.log = []

    def submit(self, key, argv, text, env):
        self.queue.append((key, argv, text, env))

    def poll(self):
        """Launch what fits, return [(key, proc)] of the tasks that finished (proc not yet closed)."""
        finished = []
        for key, pr in list(self.running.items()):
            if pr.done():
                del self.running[key]
                finished.append((key, pr))
                self.log.append((str(key), round(pr.t0, 3), round(pr.t1, 3), pr.returncode if hasattr(pr, 'returncode') else pr.p.returncode))
        while self.queue and len(self.running) < self.par:
            key, argv, text, env = self.queue.pop(0)
            self.running[key] = make_proc(self.entry, argv, text, pool_env(env, len(self.running)), None)
        return finished

    def busy(self):
        return bool(self.queue or self.running)

    def cancel(self, pred):
        self.queue = [q for q in self.queue if not pred(q[0])]
        for key, pr in list(self.running.items()):
            if pred(key):
                del self.running[key]
                pr.kill()
                pr.close()

    def kill_all(self):
        self.queue.clear()
        self.cancel(lambda k: True)


def choose_h_mt(entry, argv, stdin_text, payload, notes):
    """choose_h with the event-loop scheduler: same candidates, same representative per end state, same chains and score."""
    import pvp_solver as ps
    from hexudon.models import Agent, road_statuses
    config = ps.response_data(payload['responses']['config'])
    obs = ps.response_data(payload['responses']['day'])
    if not obs.get('agents') or obs.get('day', -1) < 0:
        return None
    d = obs['day']
    override = players_override(argv)
    board0 = ps.normalize_board(config, obs)
    if override:
        board0 = replace(board0, players=override)
    last = len(board0.day_steps) - 1
    if not 0 <= d <= last:
        return None
    seed = argv_seed(argv)
    names = [n.strip() for n in os.environ.get('HEXUDON_P3_CANDS', 'K0,KA,S1,S2').split(',') if n.strip()]
    names = ['K0'] + [n for n in names if n != 'K0']
    names = list(dict.fromkeys(names))
    par = max(1, min(4, int(os.environ.get('HEXUDON_P3H_PAR', '4'))))
    sched = Sched(entry, par)
    for n in names:
        a, env = cand_spec(n, argv, seed)
        sched.submit(('c', n), a, stdin_text, env)
    res, failed, cands, elig = {}, set(), {}, []
    base = {}
    H = last - d if last - d <= 3 else 1
    seeds = (seed + 100, seed + 101)
    gens, rolled, rep_of = {}, {}, {}
    nxt = 0

    def setup():
        k0 = res['K0'][1]
        agents = [Agent.from_json(a) for a in obs['agents']]
        roads = road_statuses(obs)
        collected, history, own = ps.history_state(board0, payload.get('x_history', []), d)
        players = int((k0.get('diagnostics') or {}).get('players') or board0.players)
        board = replace(board0, players=players)
        if players > 1 and d > 0:
            history = ps.inferred_history(board, [Counter(t) for t in own] if own else None, roads)
        elif players > 1:
            history = None
        team = obs.get('team', {})
        if isinstance(team, dict) and isinstance(team.get('distinct_types'), list):
            collected.update(team['distinct_types'])
        saved = payload.get('solver_state')
        if isinstance(saved, dict) and saved.get('board') == ps.seed_fingerprint(replace(board0, players=1)) \
                and saved.get('day') == d and saved.get('agents') == [dict(kind=int(a.kind), pos=a.pos, fuel=a.fuel) for a in agents]:
            collected.update(saved.get('brands', []))
        base.update(agents=agents, roads=roads, collected=collected, history=history, board=board, steps=board0.day_steps[d])

    def build(n):
        text, out = res[n]
        r = ps.simulate_day(base['board'], base['agents'], base['roads'], out['actions'], base['steps'])
        cands[n] = dict(text=text, out=out, res=r, key2=(len(base['collected'] | r.brands), len(r.brands)),
                        today=(len(r.brands), r.servings), end=tuple((int(a.kind), a.pos, a.fuel) for a in r.agents))

    def start_chains(n):
        c = cands[n]
        rep_of[c['end']] = c
        for s in seeds:
            g = chain_gen(argv, payload, obs, base['board'], d, H, s, c, base['history'], base['collected'], base['roads'], 0.25)
            gens[(c['end'], s)] = g
            a, text, env = next(g)
            sched.submit(('r', c['end'], s), a, text, env)

    while sched.busy():
        for key, pr in sched.poll():
            try:
                if key[0] == 'c':
                    n = key[1]
                    try:
                        res[n] = pr.result()
                    except Exception as e:  # noqa: BLE001
                        failed.add(n)
                        notes.append(f'cand {n} failed: {str(e)[:200]}')
                    if n == 'K0':
                        if n not in res:
                            sched.kill_all()
                            return None
                        HOLD['k0'] = res['K0']
                        setup()
                else:
                    _, rout = pr.result()  # failure -> caller falls back to K0
                    g = gens[(key[1], key[2])]
                    try:
                        a, text, env = g.send(rout)
                        sched.submit(key, a, text, env)
                    except StopIteration as stop:
                        rolled[(key[1], key[2])] = stop.value
            finally:
                pr.close()
        # candidates are consumed in name order once K0 is known: the first eligible candidate of an end state is its representative
        while 'K0' in res and nxt < len(names) and (names[nxt] in res or names[nxt] in failed):
            n = names[nxt]
            nxt += 1
            if n not in res:
                continue
            build(n)
            if cands[n]['key2'] >= cands['K0']['key2']:
                elig.append(n)
                if d < last and cands[n]['end'] not in rep_of:
                    start_chains(n)
        if nxt >= len(names) and sched.busy() and d < last and (len(elig) == 1 or len({cands[n]['end'] for n in elig}) == 1):
            sched.cancel(lambda k: k[0] == 'r')  # nothing to compare: chains started early are not needed
        time.sleep(0.003)
    if os.environ.get('HEXUDON_MT_TRACE'):
        with open(os.environ['HEXUDON_MT_TRACE'], 'a') as f:
            f.write(json.dumps(dict(fork=MT['fork'], pool=MT['pool'], par=par, tasks=sched.log)) + '\n')
    if 'K0' not in res:
        return None
    k0_text, k0 = res['K0']
    summary = {n: dict(key2=list(c['key2']), today=list(c['today'])) for n, c in cands.items()}
    info = dict(candidates=summary, eligible=elig, H=0, forecast='n/a')

    def done(pick):
        info['pick'] = pick
        return cands[pick]['text'], cands[pick]['out'], info

    if d >= last:
        best = None
        for n in elig:
            s = (cands[n]['key2'], cands[n]['today'][1])
            if best is None or s > best[0]:
                best = (s, n)
        return done(best[1])
    if len(elig) == 1 or len({cands[n]['end'] for n in elig}) == 1:
        notes.append('single eligible end state')
        return done('K0')
    info['H'] = H
    fcs = sorted({f for v in rolled.values() for f in v[3]})
    info['forecast'] = '+'.join(fcs)
    best = None
    for n in elig:
        c = cands[n]
        rs = [rolled[(c['end'], s)] for s in seeds]
        mean = lambda i: sum(r[i] for r in rs) / len(rs)
        c['rollout'] = [mean(0), mean(1), mean(2)]
        summary[n]['rollout'] = c['rollout']
        score = (c['key2'][0], mean(0), c['today'][0] + mean(1), c['today'][1] + mean(2))
        if best is None or score > best[0]:
            best = (score, n)
    return done(best[1])

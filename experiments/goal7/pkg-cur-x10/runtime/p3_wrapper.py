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
RES = os.environ.get('HEXUDON_RES') == '1'      # reserve candidates (iter5 experiment 1); off = byte-identical to pkg-p3h-r1
RES_RHOS = tuple(('R%02d' % round(float(x) * 100), float(x)) for x in os.environ.get('HEXUDON_RES_RHOS', '0.15,0.30').split(',') if x)
RES_DRY = float(os.environ.get('HEXUDON_RES_DRY', '0.15'))          # trigger: a K0 end state with a patrol below this share of the tank
RES_MAX_LOSS = int(os.environ.get('HEXUDON_RES_MAXLOSS', '2'))        # a reserve candidate may lose at most this many types today (and no cumulative types)
HOLD = {}
LIVE_KEYS = ('endsAt', 'day_deadline_in', 'remaining_seconds', 'remainingSeconds')

# --- early submit (29/11/2026): in live mode (not fixed-work) the K0 plan is written to stdout as soon as it exists, so the
# client's StreamSubmitter posts it at once (the server keeps the LAST valid submission of the day); the final pick replaces it.
# HEXUDON_EARLY=0 disables; fixed-work evaluation never emits early lines.
#
# --- live safety layer (x5b, B2 of the X5/CPU plan; every part below is inactive in fixed-work mode, so fixed-work output
# is byte-identical to pkg-cur-x5):
#  * provisional pick: after stage A (all candidates known) the best eligible candidate by (key2, today) is written when its
#    line differs from the previous line (early_emit skips a repeated line);
#  * watchdog: deadline = min(T0 + guard_budget(config, obs, --time), payload deadline_epoch, server_deadline_epoch - 1)
#    - HEXUDON_EARLY_MARGIN. Unlike the old --time-only watchdog it also works with --time 999 (live rule 17/11). On expiry,
#    once a line is out, it writes the best line so far (annotated diagnostics.p3h.guard), logs the guard on stderr, kills
#    every descendant process (all process groups) and os._exit(0). With no line out yet it keeps waiting for K0.
#  * HEXUDON_GUARD=0 turns the watchdog off (early lines stay), HEXUDON_GUARD_DAYSEC_OFFSET (default 1) is the "daySeconds - N"
#    hard line measured from process start (3 = the solver's deterministic budget), HEXUDON_GUARD_SERVER_OFFSET (default 1)
#    is the "- N" applied to the server-clock deadline the client puts in the payload.
import threading
import time as _time
T0 = _time.monotonic()
EARLY = os.environ.get('HEXUDON_EARLY', '1') != '0' and os.environ.get('HEXUDON_FIXED_WORK') != '1'
GUARD = EARLY and os.environ.get('HEXUDON_GUARD', '1') != '0'
_OUT_LOCK = threading.Lock()
_STATE = {'done': False, 'early': False, 'last': None, 'guard': None, 'dying': False,
          'chains_total': 0, 'chains_done': []}


def early_emit(text):
    if not EARLY or not text:
        return
    with _OUT_LOCK:
        if _STATE['done']:
            return
        line = text if text.endswith('\n') else text + '\n'
        if line == _STATE['last']:
            return  # only a line that differs from the previous one is worth a post
        sys.stdout.write(line)
        sys.stdout.flush()
        _STATE['early'] = True
        _STATE['last'] = line


def final_write(text):
    with _OUT_LOCK:
        _STATE['done'] = True
        sys.stdout.write(text)
        sys.stdout.flush()


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if value == value and abs(value) != float('inf') and value >= 0 else None


def guard_budget(config, obs, requested):
    """Seconds from the call; mirrors pvp_solver.available_seconds except the daySeconds offset (default 1 = hard line,
    HEXUDON_GUARD_DAYSEC_OFFSET=3 reproduces available_seconds exactly)."""
    budget = _num(requested)
    budget = float('inf') if budget is None else budget
    day = obs.get('day')
    values = config.get('daySeconds')
    if isinstance(day, int) and isinstance(values, list) and 0 <= day < len(values) and _num(values[day]) is not None:
        budget = min(budget, float(values[day]) - float(os.environ.get('HEXUDON_GUARD_DAYSEC_OFFSET', '1')))
    if _num(obs.get('endsAt')) is not None:
        budget = min(budget, float(obs['endsAt']) - _time.time() - 1)
    for key in ('day_deadline_in', 'remaining_seconds', 'remainingSeconds'):
        if _num(obs.get(key)) is not None:
            budget = min(budget, float(obs[key]) - 1)
    return max(0., budget)


def _time_arg(argv):
    budget = None
    for i, a in enumerate(argv):
        if a == '--time' and i + 1 < len(argv):
            budget = float(argv[i + 1])
        elif a.startswith('--time='):
            budget = float(a.split('=', 1)[1])
    return budget


def guard_deadline(argv, payload, now_mono=None, now_wall=None):
    """Monotonic time of the hard line (before HEXUDON_EARLY_MARGIN) or None when nothing bounds the day."""
    now_mono = _time.monotonic() if now_mono is None else now_mono
    now_wall = _time.time() if now_wall is None else now_wall
    ends = []
    config = obs = {}
    try:
        responses = payload['responses']
        config = responses['config'].get('data', responses['config'])
        obs = responses['day'].get('data', responses['day'])
        if not isinstance(config, dict) or not isinstance(obs, dict):
            config = obs = {}
    except Exception:  # noqa: BLE001
        pass
    requested = None
    try:
        requested = _time_arg(argv)
    except ValueError:
        pass
    budget = guard_budget(config, obs, requested)
    if budget != float('inf'):
        ends.append(T0 + budget)
    if _num(obs.get('deadline_epoch')) is not None:  # the client's kill time (wall clock)
        ends.append(now_mono + float(obs['deadline_epoch']) - now_wall)
    if _num(obs.get('server_deadline_epoch')) is not None:  # server-clock day end (client receipt time + day_deadline_in)
        ends.append(now_mono + float(obs['server_deadline_epoch']) - now_wall
                    - float(os.environ.get('HEXUDON_GUARD_SERVER_OFFSET', '1')))
    return min(ends) if ends else None


def kill_descendants():
    """SIGKILL every descendant of this process, in every process group (planner workers and helpers call setsid), then
    the groups they lead. Repeated because a descendant may fork while the tree is being walked."""
    import signal
    me = os.getpid()
    mine = os.getpgrp()
    for _ in range(4):
        kids = {}
        try:
            names = [n for n in os.listdir('/proc') if n.isdigit()]
        except OSError:
            return
        for n in names:
            try:
                with open(f'/proc/{n}/stat', 'rb') as handle:
                    raw = handle.read()
                fields = raw[raw.rindex(b')') + 2:].split()
                kids.setdefault(int(fields[1]), []).append(int(n))
            except (OSError, ValueError, IndexError):
                continue
        todo, found = [me], []
        while todo:
            for child in kids.get(todo.pop(), ()):
                found.append(child)
                todo.append(child)
        if not found:
            return
        for pid in found:
            try:
                group = os.getpgid(pid)
                if group != mine:
                    os.killpg(group, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError):
                pass
        _time.sleep(0.005)


def _guard_line(last, at):
    """The best line so far with diagnostics.p3h.guard added (same actions, so the client's post is a no-op duplicate)."""
    try:
        out = json.loads(last)
        diag = out.get('diagnostics')
        if isinstance(diag, dict):
            diag.setdefault('p3h', {})['guard'] = {'fired': True, 'at': round(at, 3)}
            return json.dumps(out, separators=(',', ':')) + '\n'
    except Exception:  # noqa: BLE001
        pass
    return last


def guard_log(fired, at):
    # chains = [finished, submitted] rollout chains (passive counters, x10; they never feed a decision)
    info = {'fired': fired, 'at': None if at is None else round(at, 3), 'chains': [len(_STATE['chains_done']), _STATE['chains_total']]}
    sys.stderr.write('HEXUDON_GUARD ' + json.dumps(info) + '\n')
    sys.stderr.flush()


def start_watchdog(argv, payload=None):
    if not GUARD:
        return
    end = guard_deadline(argv, payload or {})
    if end is None:
        return
    margin = float(os.environ.get('HEXUDON_EARLY_MARGIN', '0.25'))
    end -= margin
    _STATE['guard_deadline'] = end

    def run():
        while True:
            left = end - _time.monotonic()
            if left > 0:
                _time.sleep(min(left, 0.5))
                continue
            with _OUT_LOCK:
                if _STATE['done']:
                    return
                if _STATE['early']:
                    at = _time.monotonic() - T0
                    _STATE['guard'] = {'fired': True, 'at': at}
                    sys.stdout.write(_guard_line(_STATE['last'], at))
                    sys.stdout.flush()
                    guard_log(True, at)
                    _STATE['dying'] = True  # x10: no pool thread may spawn a fallback inner once the tree is being killed
                    kill_descendants()  # first: closing the zygote (memo_cleanup) would make run_inner fall back to a spawn
                    memo_cleanup()
                    os._exit(0)
            _time.sleep(0.02)  # no line yet: keep waiting for K0 (the client kills the day at its own deadline)
    threading.Thread(target=run, daemon=True).start()


_DUMP_SEQ = [0]


def _dump_call(stdin_text, argv, env_extra, t0, p):
    """HEXUDON_DUMP_DIR: save every inner call's payload + timing (profiling only)."""
    d = os.environ.get('HEXUDON_DUMP_DIR')
    if not d:
        return
    try:
        with _OUT_LOCK:
            _DUMP_SEQ[0] += 1
            n = _DUMP_SEQ[0]
        os.makedirs(d, exist_ok=True)
        pay = json.loads(stdin_text)
        day = (pay['responses']['day'].get('data') or pay['responses']['day']).get('day')
        base = f'{d}/{os.getpid()}_{n:03d}_d{day}_{env_extra.get("HEXUDON_P2_KEY", "x")}'
        with open(base + '.json', 'w') as f:
            f.write(stdin_text)
        with open(base + '.meta', 'w') as f:
            json.dump(dict(argv=argv, env=env_extra, wall=_time.monotonic() - t0, start=t0 - T0, rc=p.returncode), f)
    except Exception:  # noqa: BLE001
        pass


_ZY = {'z': None, 'tried': False}


def zygote_start(entry):
    """x8 S3: start the warm interpreter (HEXUDON_ZYGOTE, default 1; 0 = spawn path). Called from the main thread
    (PR_SET_PDEATHSIG of the zygote is tied to this thread) after the memo directory is set up."""
    if _ZY['tried']:
        return
    _ZY['tried'] = True
    if os.environ.get('HEXUDON_ZYGOTE', '1') == '0':
        return
    try:
        import atexit
        from p3_zygote import Zygote
        base = dict(os.environ)
        base.setdefault('PYTHONHASHSEED', '0')
        base['HEXUDON_P3_INNER'] = '1'
        _ZY['z'] = Zygote(os.path.dirname(os.path.abspath(__file__)), base)
        atexit.register(zygote_close)  # runs after in-flight pool threads are joined, like the subprocess.run children
    except Exception:  # noqa: BLE001
        _ZY['z'] = None


def zygote_close():
    z, _ZY['z'] = _ZY['z'], None
    if z is not None:
        z.close()


def run_inner(entry, argv, stdin_text, env_extra):
    env = dict(os.environ)
    env.setdefault('PYTHONHASHSEED', '0')
    env.update(env_extra)
    env['HEXUDON_P3_INNER'] = '1'
    if GUARD:
        env.setdefault('HEXUDON_P3T_PDEATH', '1')  # x5b: forked planner workers and helpers die with their inner solver
    _t0 = _time.monotonic()
    z = _ZY['z']
    if z is not None:
        if not _ZY.get('ok'):
            _ZY['ok'] = z.usable()  # first task waits for the zygote's imports (a spawned inner would pay them too)
        got = z.run(entry, argv, stdin_text, env) if _ZY['ok'] else None
        if got is not None and (got[0] == 0 or not z.dead):
            rc, out, err = got
            _dump_call(stdin_text, argv, env_extra, _t0, type('P', (), {'returncode': rc})())
            if rc:
                raise RuntimeError(f'inner exit {rc}: {err.decode(errors="replace")[-300:]}')
            text = out.decode()
            parsed = json.loads(text)
            if not isinstance(parsed.get('actions'), list):
                raise RuntimeError('inner output without actions')
            return text, parsed
    if _STATE['dying']:
        raise RuntimeError('guard fired')
    p = subprocess.run([sys.executable, str(entry), *argv], input=stdin_text, text=True, capture_output=True, env=env)
    _dump_call(stdin_text, argv, env_extra, _t0, p)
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


def rho_payload(ps, payload, rho):
    """Payload for a tank of L(1-rho): fuelLimits and every patrol's fuel reduced by rho*L (floor 0). Every plan feasible
    there is feasible on the real tank (real fuel >= planned fuel + rho*L at every frame once start fuel >= rho*L)."""
    from hexudon.models import Agent
    from hexudon.planning import seed_fingerprint
    pay = deepcopy(payload)
    cfg = ps.response_data(pay['responses']['config'])
    obs = ps.response_data(pay['responses']['day'])
    real_limit = int(cfg['fuelLimits'])
    cut = int(round(rho * real_limit))
    saved = pay.get('solver_state')
    real_ident = None
    if isinstance(saved, dict):
        real_ident = saved.get('board')
    cfg['fuelLimits'] = real_limit - cut
    for a in obs['agents']:
        if a.get('kind', a.get('type', 0)) in (0, 'patrol'):
            a['fuel'] = max(0, int(a.get('fuel') or 0) - cut)
    if isinstance(saved, dict):
        board = ps.normalize_board(cfg, obs)
        saved['board'] = seed_fingerprint(replace(board, players=1))
        saved['agents'] = [dict(kind=int(x.kind), pos=x.pos, fuel=x.fuel) for x in map(Agent.from_json, obs['agents'])]
        saved['continuation'] = None
    return pay, real_limit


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


def unit_counts(cands):
    """Diagnostics only (diagnostics.p3h.units): per-candidate deterministic work units [plan, end] of the inner call."""
    out = {}
    for n, c in cands.items():
        wb = ((c.get('out') or {}).get('diagnostics') or {}).get('wb') or {}
        out[n] = [wb.get('units_plan'), wb.get('units_end')]
    return out


_MEMO_STATE = {'path': None}


def memo_cleanup():
    zygote_close()
    path = _MEMO_STATE.get('path')
    if path:
        import shutil
        shutil.rmtree(path, ignore_errors=True)


def memo_dir_setup():
    """x5 (p3hd Stage 2): one shared helper-memo directory per wrapper run (= per day), removed at exit and on SIGTERM/SIGINT/
    SIGHUP. HEXUDON_MEMO=0 disables; HEXUDON_MEMO_ROOT overrides /dev/shm. Stale directories of dead wrappers are swept."""
    import atexit
    import shutil
    import signal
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
    _MEMO_STATE['path'] = path
    atexit.register(shutil.rmtree, path, True)

    def on_signal(signum, frame):
        if GUARD:
            _STATE['dying'] = True
            kill_descendants()  # x5b: planner workers/helpers live in their own process groups; the client's killpg misses them
        memo_cleanup()
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        try:
            if signal.getsignal(sig) in (signal.SIG_DFL, signal.default_int_handler):
                signal.signal(sig, on_signal)
        except (ValueError, OSError):
            pass


def main(entry, argv):
    code = _main(entry, argv)
    if GUARD and _STATE.get('guard_deadline') is not None:
        guard_log(False, None)  # reaching here means the watchdog did not fire
    return code


def _main(entry, argv):
    stdin_text = sys.stdin.read()
    memo_dir_setup()
    if GUARD:
        # x10: set before the zygote starts so that the zygote's own environment (and its at-fork PDEATHSIG hook, registered when
        # pvp_solver is imported) equals every task's environment (Zygote.env_ok); a mismatch would silently disable the zygote
        os.environ.setdefault('HEXUDON_P3T_PDEATH', '1')
    zygote_start(entry)
    try:
        start_watchdog(argv, json.loads(stdin_text))
    except Exception:  # noqa: BLE001  a payload the guard cannot read must never stop the solver
        start_watchdog(argv, None)
    notes = []
    p3h = os.environ.get('HEXUDON_P3') == '2'
    try:
        payload = json.loads(stdin_text)
        got = (choose_h2 if os.environ.get('HEXUDON_P3H_STREAM', '1') != '0' else choose_h)(entry, argv, stdin_text, payload, notes) if p3h else choose(entry, argv, stdin_text, payload, notes)
    except Exception as e:  # noqa: BLE001
        notes.append(f'p3 error: {repr(e)[:300]}')
        got = None
    if got is None:
        # last day / role request / failure: K0 alone (plain solver with key 0)
        try:
            text, out = HOLD.get('k0') or run_inner(entry, argv, stdin_text, {'HEXUDON_P2_KEY': '0'})
        except Exception:  # noqa: BLE001
            return plain(entry, argv, stdin_text)
        final_write(text)
        return 0
    if p3h:
        text, out, info = got
        diag = out.get('diagnostics')
        if isinstance(diag, dict):
            info['fallback'] = notes
            diag['p3h'] = info
            text = json.dumps(out, separators=(',', ':')) + '\n'
        final_write(text)
        return 0
    text, out, pick, summary, fc = got
    diag = out.get('diagnostics')
    if isinstance(diag, dict):
        diag['p3'] = dict(candidates=summary, pick=pick, forecast=fc, fallback=notes)
        text = json.dumps(out, separators=(',', ':')) + '\n'
    final_write(text)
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
    if name == 'ECO2':
        return argv, {'HEXUDON_P2_KEY': '0', 'HEXUDON_ECO_SLACK': '2'}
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
    par = max(1, min(8, int(os.environ.get('HEXUDON_P3H_PAR', str(min(8, os.cpu_count() or 4))))))  # fast: was min(4, default 4)
    with ThreadPoolExecutor(par) as pool:
        futs = {}
        for n in names:
            a, env = cand_spec(n, argv, seed)
            futs[n] = pool.submit(run_inner, entry, a, stdin_text, env)
        res = {}
        for n in names:
            try:
                res[n] = futs[n].result()
                if n == 'K0':
                    early_emit(res[n][0])  # x5b: K0 is out as soon as it exists, not after the slowest candidate
            except Exception as e:  # noqa: BLE001
                notes.append(f'cand {n} failed: {str(e)[:200]}')
    if 'K0' not in res:
        return None
    k0_text, k0 = res['K0']
    HOLD['k0'] = res['K0']
    early_emit(res['K0'][0])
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
    res_names, res_info = [], None
    if RES and d < last:
        limit = board0.fuel_limit
        dry = [i for i, e in enumerate(cands['K0']['end']) if e[0] == 0 and e[2] < RES_DRY * limit]
        res_info = dict(trigger=bool(dry), dry=dry, k0_end=[list(e) for e in cands['K0']['end']])
        if dry:
            real_ident = ps.seed_fingerprint(replace(board0, players=1))
            jobs_r = {}
            for rn, rho in RES_RHOS:
                pay, real_limit = rho_payload(ps, payload, rho)
                jobs_r[rn] = (pay, real_limit)
            with ThreadPoolExecutor(par) as pool:
                futs = {rn: pool.submit(run_inner, entry, argv, json.dumps(jobs_r[rn][0]),
                                        {'HEXUDON_P2_KEY': '0', 'HEXUDON_RES_REALL': str(jobs_r[rn][1])})
                        for rn, _ in RES_RHOS}
                for rn, _ in RES_RHOS:
                    try:
                        text, out = futs[rn].result()
                        r = ps.simulate_day(board, agents, roads, out['actions'], steps)  # real tank
                        st = out.get('solver_state')
                        if isinstance(st, dict):
                            st['board'] = real_ident
                            st['agents'] = [dict(kind=int(a.kind), pos=a.pos, fuel=a.fuel) for a in r.agents]
                            st['brands'] = sorted(set(st.get('brands', [])) | collected | r.brands)
                            st['players'] = players
                            st['continuation'] = None
                        text = json.dumps(out, separators=(',', ':')) + '\n'
                        cands[rn] = dict(text=text, out=out, res=r, key2=(len(collected | r.brands), len(r.brands)),
                                         today=(len(r.brands), r.servings),
                                         end=tuple((int(a.kind), a.pos, a.fuel) for a in r.agents))
                        res_names.append(rn)
                    except Exception as e:  # noqa: BLE001
                        notes.append(f'cand {rn} failed: {str(e)[:200]}')
            res_info['dry_after'] = {rn: sum(1 for e in cands[rn]['end'] if e[0] == 0 and e[2] < RES_DRY * limit)
                                     for rn in res_names}
    elig = [n for n in names if n in cands and cands[n]['key2'] >= cands['K0']['key2']]
    elig += [n for n in res_names if cands[n]['key2'][0] >= cands['K0']['key2'][0]
             and cands[n]['today'][0] >= cands['K0']['today'][0] - RES_MAX_LOSS]
    names = names + res_names
    if RES:
        HOLD['cands'] = cands
        HOLD['ctx'] = dict(obs=obs, board=board, d=d, history=history, collected=collected, roads=roads, last=last)
    summary = {n: dict(key2=list(c['key2']), today=list(c['today'])) for n, c in cands.items()}
    info = dict(candidates=summary, eligible=elig, H=0, forecast='n/a')
    info['units'] = unit_counts(cands)
    if res_info is not None:
        info['res'] = res_info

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
    if RES and res_names and any(n in elig for n in res_names):
        H = max(H, min(int(os.environ.get('HEXUDON_RES_H', '1')), last - d))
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
# fast (29/11/2026): same decisions as choose_h, different scheduling. One pool of HEXUDON_P3H_PAR (default cpu_count) workers;
# reserve candidates start when K0 finishes; rollout chains start as soon as their representative candidate (the first
# eligible one with that end state, in the order of choose_h) is known. HEXUDON_P3H_STREAM=0 -> choose_h.

def choose_h2(entry, argv, stdin_text, payload, notes):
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
    if d >= last or os.environ.get('HEXUDON_RES_H', '1') != '1':
        return choose_h(entry, argv, stdin_text, payload, notes)
    seed = argv_seed(argv)
    names = [n.strip() for n in os.environ.get('HEXUDON_P3_CANDS', 'K0,KA,S1,S2').split(',') if n.strip()]
    names = ['K0'] + [n for n in names if n != 'K0']
    names = list(dict.fromkeys(names))
    par = max(1, min(64, int(os.environ.get('HEXUDON_P3H_PAR', str(os.cpu_count() or 4)))))
    pool = ThreadPoolExecutor(par)
    try:
        futs = {}
        for n in names:
            a, env = cand_spec(n, argv, seed)
            futs[n] = pool.submit(run_inner, entry, a, stdin_text, env)
        res = {}
        try:
            res['K0'] = futs['K0'].result()
        except Exception as e:  # noqa: BLE001
            notes.append(f'cand K0 failed: {str(e)[:200]}')
            return None
        k0_text, k0 = res['K0']
        HOLD['k0'] = res['K0']
        early_emit(res['K0'][0])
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

        def add(n, text, out, real=False):
            r = ps.simulate_day(board, agents, roads, out['actions'], steps)
            cands[n] = dict(text=text, out=out, res=r, key2=(len(collected | r.brands), len(r.brands)),
                            today=(len(r.brands), r.servings),
                            end=tuple((int(a.kind), a.pos, a.fuel) for a in r.agents))

        add('K0', k0_text, k0)
        res_names, res_info, res_futs, jobs_r = [], None, {}, {}
        if RES and d < last:
            limit = board0.fuel_limit
            dry = [i for i, e in enumerate(cands['K0']['end']) if e[0] == 0 and e[2] < RES_DRY * limit]
            res_info = dict(trigger=bool(dry), dry=dry, k0_end=[list(e) for e in cands['K0']['end']])
            if dry:
                for rn, rho in RES_RHOS:
                    pay, real_limit = rho_payload(ps, payload, rho)
                    jobs_r[rn] = (pay, real_limit)
                    res_futs[rn] = pool.submit(run_inner, entry, argv, json.dumps(pay),
                                               {'HEXUDON_P2_KEY': '0', 'HEXUDON_RES_REALL': str(real_limit)})
        H = last - d if last - d <= 3 else 1
        seeds = (seed + 100, seed + 101)
        elig, ends, rep, rollfuts = [], [], {}, {}

        def submit_roll(e):
            for s in seeds:
                rollfuts[(e, s)] = pool.submit(rollout_chain, entry, argv, payload, obs, board, d, H, s, rep[e], history,
                                               collected, roads, None)
                _STATE['chains_total'] += 1
                rollfuts[(e, s)].add_done_callback(lambda f: _STATE['chains_done'].append(1) if f.exception() is None else None)

        def consider(n):
            c = cands[n]
            elig.append(n)
            if c['end'] not in rep:
                rep[c['end']] = c
                ends.append(c['end'])
                if len(ends) == 2:
                    for e in ends:
                        submit_roll(e)
                elif len(ends) > 2:
                    submit_roll(c['end'])

        consider('K0')
        for n in names[1:]:
            try:
                res[n] = futs[n].result()
            except Exception as e:  # noqa: BLE001
                notes.append(f'cand {n} failed: {str(e)[:200]}')
                continue
            add(n, *res[n])
            if cands[n]['key2'] >= cands['K0']['key2']:
                consider(n)
        if EARLY and len(ends) >= 2:
            # x5b provisional pick after stage A: several end states are still being rolled out, so write the best eligible
            # candidate by (key2, today) now (ties: K0 first); skipped when it is the line already out (early_emit dedupes)
            prov = max(elig, key=lambda n: (cands[n]['key2'], cands[n]['today']))
            early_emit(cands[prov]['text'])
        if RES and d < last and res_info is not None and res_futs:
            real_ident = ps.seed_fingerprint(replace(board0, players=1))
            for rn, _ in RES_RHOS:
                try:
                    text, out = res_futs[rn].result()
                    r = ps.simulate_day(board, agents, roads, out['actions'], steps)  # real tank
                    st = out.get('solver_state')
                    if isinstance(st, dict):
                        st['board'] = real_ident
                        st['agents'] = [dict(kind=int(a.kind), pos=a.pos, fuel=a.fuel) for a in r.agents]
                        st['brands'] = sorted(set(st.get('brands', [])) | collected | r.brands)
                        st['players'] = players
                        st['continuation'] = None
                    text = json.dumps(out, separators=(',', ':')) + '\n'
                    cands[rn] = dict(text=text, out=out, res=r, key2=(len(collected | r.brands), len(r.brands)),
                                     today=(len(r.brands), r.servings),
                                     end=tuple((int(a.kind), a.pos, a.fuel) for a in r.agents))
                    res_names.append(rn)
                    if cands[rn]['key2'][0] >= cands['K0']['key2'][0] \
                            and cands[rn]['today'][0] >= cands['K0']['today'][0] - RES_MAX_LOSS:
                        consider(rn)
                except Exception as e:  # noqa: BLE001
                    notes.append(f'cand {rn} failed: {str(e)[:200]}')
            res_info['dry_after'] = {rn: sum(1 for e in cands[rn]['end'] if e[0] == 0 and e[2] < RES_DRY * board0.fuel_limit)
                                     for rn in res_names}
        names = names + res_names
        if RES:
            HOLD['cands'] = cands
            HOLD['ctx'] = dict(obs=obs, board=board, d=d, history=history, collected=collected, roads=roads, last=last)
        summary = {n: dict(key2=list(c['key2']), today=list(c['today'])) for n, c in cands.items()}
        info = dict(candidates=summary, eligible=elig, H=0, forecast='n/a')
        info['units'] = unit_counts(cands)
        if res_info is not None:
            info['res'] = res_info

        def done(pick):
            info['pick'] = pick
            return cands[pick]['text'], cands[pick]['out'], info

        if len(elig) == 1 or len(ends) < 2:
            notes.append('single eligible end state')
            return done('K0')
        info['H'] = H
        rolled = {k: f.result() for k, f in rollfuts.items()}  # failure -> caller falls back to K0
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
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

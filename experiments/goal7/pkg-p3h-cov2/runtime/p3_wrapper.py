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


def main(entry, argv):
    stdin_text = sys.stdin.read()
    notes = []
    p3h = os.environ.get('HEXUDON_P3') == '2'
    try:
        payload = json.loads(stdin_text)
        got = choose_h(entry, argv, stdin_text, payload, notes) if p3h else choose(entry, argv, stdin_text, payload, notes)
    except Exception as e:  # noqa: BLE001
        notes.append(f'p3 error: {repr(e)[:300]}')
        got = None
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


COV_ON = os.environ.get('HEXUDON_COV', '1') != '0'


def cov_prepare(entry, argv, stdin_text, ps, board, d, last, collected, agents, roads, steps, elig, cands, summary, info,
                notes):
    """E3 coverage slack. Returns None (pkg-p3h behaviour, byte-identical) unless the match is within HEXUDON_COV_K days of the
    end, brands are missing after some eligible candidate and its remaining-coverage slack is below HEXUDON_COV_MARGIN; then
    adds REPAIR candidates (coverage-key plans RC / RR), widens eligibility to coverable candidates and returns the level map."""
    if not COV_ON or d >= last or last - d > int(os.environ.get('HEXUDON_COV_K', '2')):
        return None
    from hexudon import covslack
    margin = int(os.environ.get('HEXUDON_COV_MARGIN', '16'))
    allb = frozenset(s.brand for s in board.spots.values() if s.stocks > 0)
    rem = sum(board.day_steps[d + 1:])

    def measure(c):
        miss = allb - (collected | c['res'].brands)
        pats = [(a.pos, a.fuel) for a in c['res'].agents if int(a.kind) == 0]
        r = covslack.slack(board, pats, miss, rem)
        c['cov'] = r
        return r

    for n in elig:
        measure(cands[n])
    risky = [n for n in elig if cands[n]['cov']['n_missing'] and cands[n]['cov']['slack_fuel'] < margin]
    cinfo = dict(active=bool(risky), margin=margin, remaining=rem, risky=risky)
    info['cov'] = cinfo
    if not risky:
        cinfo['slack'] = {n: cands[n]['cov']['slack_fuel'] for n in elig}
        return None
    k0 = cands['K0']
    repair = [n for n in os.environ.get('HEXUDON_COV_CANDS', 'RC,RR').split(',') if n]
    keyenv = {'RC': 'C', 'RR': 'R'}
    par = max(1, min(4, int(os.environ.get('HEXUDON_P3H_PAR', '4'))))
    envs = {n: {'HEXUDON_P2_KEY': '0', 'HEXUDON_COV_KEY': keyenv[n], 'HEXUDON_COV_REM': str(rem),
                'HEXUDON_COV_MARGIN': str(margin)} for n in repair}
    with ThreadPoolExecutor(par) as pool:
        futs = {n: pool.submit(run_inner, entry, argv, stdin_text, envs[n]) for n in repair}
        for n in repair:
            try:
                text, out = futs[n].result()
            except Exception as e:  # noqa: BLE001
                notes.append(f'repair {n} failed: {str(e)[:200]}')
                continue
            r = ps.simulate_day(board, agents, roads, out['actions'], steps)
            cands[n] = dict(text=text, out=out, res=r, key2=(len(collected | r.brands), len(r.brands)),
                            today=(len(r.brands), r.servings),
                            end=tuple((int(a.kind), a.pos, a.fuel) for a in r.agents))
            summary[n] = dict(key2=list(cands[n]['key2']), today=list(cands[n]['today']))
            measure(cands[n])
    loss = int(os.environ.get('HEXUDON_COV_LOSS', '1'))

    def level(n):
        r = cands[n]['cov']
        if not r['n_missing']:
            return 2
        s = r['slack_fuel']
        return 2 if s >= margin else 1 if s >= 0 else 0

    wide = list(elig)
    for n in cands:
        if n in wide or 'cov' not in cands[n]:
            continue
        if cands[n]['key2'][0] >= k0['key2'][0] - loss and level(n) >= 1:
            wide.append(n)
    lv = {n: level(n) for n in wide}
    cinfo.update(slack={n: cands[n]['cov']['slack_fuel'] for n in cands if 'cov' in cands[n]},
                 cover={n: cands[n]['cov']['cover'] for n in cands if 'cov' in cands[n]},
                 repair=[n for n in repair if n in cands], wide=wide, level=lv)
    for n in cands:
        if 'cov' in cands[n]:
            summary[n]['slack'] = cands[n]['cov']['slack_fuel']
    return dict(elig=wide, level=lv)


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
    cov = cov_prepare(entry, argv, stdin_text, ps, board, d, last, collected, agents, roads, steps, elig, cands, summary,
                      info, notes)
    if cov:
        elig = cov['elig']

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
        if cov:  # cov2: the old rollout score stays ahead; the slack level only breaks exact ties
            score = (*score, cov['level'][n])
        if best is None or score > best[0]:
            best = (score, n)
    return done(best[1])

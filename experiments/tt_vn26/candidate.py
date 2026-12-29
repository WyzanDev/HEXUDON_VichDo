"""Offline TT variant. The frozen arbiter still owns replay, adapters and state repair."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'chung_ket/toi/trongtai-20261209/hexudon-tt/trongtai'))
import arbiter as tt
from beam import search
from forecast import forecast

FORECAST_TIME = 1.0
BEAM_TIME = 0.27


def projected_board(game, own, prev1, oprev, onow):
    def combined(a, b):
        return {c: a.get(c, 0) + b.get(c, 0) for c in a.keys() | b.keys()}
    return game.statuses_from_stays(combined(own, onow), combined(prev1, oprev))


def judge(ctx, game, board, day, kinds, day_data, history, finalists, seconds, info):
    """Keep both exact continuation engines and the two-day tie-break of 09/12."""
    ajobs, hjobs = [], []
    for name, c in finalists.items():
        result, road = c['out'], c['road']
        agents = [dict(kind=k, pos=p, fuel=f) for k, p, f in zip(kinds, result['positions'], result['fuels'])]
        dd = dict(day=day+1, agents=agents, others=day_data.get('others') or [],
                  traffics=[dict(pos=p, status=s) for p, s in sorted(road.items()) if s])
        past = list(ctx.payload.get('x_history') or []) + [dict(day=day, actions=c['acts'], day_data=day_data)]
        data = dict(game_id=f'{ctx.game_id}-cont-{name}', phase='day', x_history=past,
                    responses=dict(config=dict(status=200, data=ctx.cfg), day=dict(status=200, data=dd)))
        job = dict(payload=data, seconds=seconds, share=1 / len(finalists))
        hjobs.append(dict(job, state_name=f'cont/d{day}_{name}', players=game.players))
        ajobs.append(dict(job, state=ctx.state/'cont'/f'd{day}_{name}'))
    for engine, jobs in [('hexa', ctx.hexa_jobs(hjobs, seconds)), ('alns', ctx.alns_jobs(ajobs))]:
        for (name, c), job in zip(finalists.items(), jobs):
            diag = info['continuations'].setdefault(name, {})
            if job.get('err') or not job.get('value'):
                diag[engine] = {'error': job.get('err') or 'no actions'}
                continue
            try:
                out = tt.day_replay(game, board, day+1, c['out']['positions'], c['out']['fuels'],
                                    kinds, c['road'], job['value'])
            except tt.ReplayError as exc:
                diag[engine] = {'error': str(exc)}
                continue
            b1, s1 = set(out['brands']), out['servings']
            diag[engine] = dict(actions=job['value'], brands=sorted(b1), servings=s1)
            seen = history | c['b0']
            key = (len(seen | b1), len(b1), s1)
            if 'b1' not in c or key > (len(seen | c['b1']), len(c['b1']), c['s1']):
                c.update(b1=b1, s1=s1, by=engine)


def plan(ctx, day_data):
    day = day_data['day']
    game = tt.Game.from_config(ctx.cfg)
    if day + 1 == game.days:
        return tt.plan_day(ctx)
    board = tt.board_of(game)
    statuses = tt.statuses_of(day_data)
    agents = day_data['agents']
    positions, fuels, kinds = ([a[k] for a in agents] for k in ('pos', 'fuel', 'kind'))
    game.players = int(os.getenv('TT_PLAYERS') or tt.teams_in_match(day_data, len(agents)) or game.players)
    budget = ctx.real_day[min(day, len(ctx.real_day)-1)] - tt.CLIENT_MARGIN - (time.time() - tt.T_START)
    jc = min(2.5, max(1., 0.06 * budget))
    cont = jc + tt.CONT_EXTRA
    # TT_SEQ spends W twice. Charge the extra serial stage once in total.
    window = budget - cont - tt.JUDGE_TAIL - (FORECAST_TIME + BEAM_TIME) / 2
    if window < 1.2:
        return tt.plan_day(ctx)
    info = dict(day=day, mode='duo', seq=True, B=round(budget, 3), W=round(window, 3), jc=jc,
                proposals={}, continuations={})
    results = dict(hexa=ctx.hexa_jobs([dict(payload=ctx.payload, seconds=window, share=1.,
                                            state_name=ctx.hexa_state_name, players=game.players)], window)[0],
                   alns=tt.tt_core.run_local('alns', ctx.payload, window, ctx.threads, ctx.alns_state))

    past = ctx.payload.get('x_history') or []
    history = set(day_data.get('team', {}).get('distinct_types') or [])
    stays = {}
    for e in past:
        k = e['day']
        if k < day:
            rec = tt.record_of(e['day_data'], e['actions'])
            history.update(tt.replay(game, board, k, rec)['brands'])
            stays[k] = game.server_stays(rec['positions'], e['actions'], tt.statuses_of(e['day_data']),
                                         game.day_steps[k])
    prev1, prev2 = stays.get(day-1, {}), stays.get(day-2, {})

    def check(acts):
        try:
            return tt.day_replay(game, board, day, positions, fuels, kinds, statuses, acts)
        except tt.ReplayError:
            return None

    cands = {}
    for name in ('alns', 'hexa'):
        result = results[name]
        info['t_'+name] = result['elapsed']
        if result.get('err'):
            info['err_'+name] = result['err']
        acts = result.get('value')
        out = check(acts) if acts else None
        if out is None:
            info['bad_'+name] = 'no valid plan'
            continue
        cands[name] = dict(acts=acts, out=out, b0=set(out['brands']), s0=out['servings'])
        info['proposals'][name] = dict(actions=acts, brands=sorted(out['brands']), servings=out['servings'])
    if not cands:
        raise RuntimeError('Both original proposals failed replay')

    start = time.monotonic()
    oprev, onow, info['forecast'] = forecast(game, day, day_data, statuses, prev1, prev2,
                                            ctx.state, ctx.game_id, start + FORECAST_TIME)
    finalists, info['beam'] = search(game, day, positions, fuels, kinds, statuses, history, prev1,
                                     oprev, onow, cands, check, start + FORECAST_TIME + BEAM_TIME)
    for c in finalists.values():
        own = game.server_stays(positions, c['acts'], statuses, game.day_steps[day])
        c['road'] = projected_board(game, own, prev1, oprev, onow)
    judge(ctx, game, board, day, kinds, day_data, history, finalists, cont, info)
    info['t_judge'] = round(time.monotonic() - start, 3)

    def value(c):
        b1 = c.get('b1', set())
        return (len(history | c['b0'] | b1), len(c['b0']) + len(b1), c['s0'] + c.get('s1', 0),
                len(c['b0']), c['s0'])

    pick = max(finalists, key=lambda name: (value(finalists[name]), name == 'alns'))
    actions = finalists[pick]['acts']
    for name, c in finalists.items():
        info[name] = dict(b0=len(c['b0']), s0=c['s0'], b1=len(c.get('b1', ())), s1=c.get('s1', 0),
                          by=c.get('by', ''), v=value(c)[:3], actions=c['acts'],
                          predicted={p: s for p, s in c['road'].items() if s})
    if pick != 'alns':
        tt.fix_alns_state(ctx, game, day, positions, actions, statuses, past)
    tt.emit({'actions': actions})
    info.update(pick=pick, t_total=round(time.time() - tt.T_START, 3))
    ctx.write_log(info)
    return 0


if __name__ == '__main__':
    if not (tt.env_flag('TT_SEQ') and tt.env_flag('TT_FINAL_ONLY') and os.getenv('TT_STATE')
            and os.getenv('TT_REAL_DAY')):
        sys.exit('Offline only. Use bench.py with an isolated state folder.')
    context = tt.Ctx(json.load(sys.stdin))
    sys.exit(plan(context, tt.data_of(context.payload['responses']['day'])))

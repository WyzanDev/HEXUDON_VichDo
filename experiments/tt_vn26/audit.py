"""Re-evaluate archived arbiter decisions without invoking a solver or changing a run."""
import argparse
from collections import Counter
from dataclasses import replace
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import zipfile

from bench import ROOT, DayState, ROAD_STEPS, load_case, others_scenario, read, require, simulate_day
from core.simulator import _move_costs, SimulationError
from forecast import _fit_previous, _read_prediction, TODAY_WEIGHT


def check_package(path):
    sources = read(path/'manifest.json')['sources']
    archive = ROOT/'deliverables/PROCON_TT.zip'
    checked = []
    with zipfile.ZipFile(archive) as z:
        for local, digest in sources.items():
            if '/hexudon-tt/' in local:
                key = 'PROCON_TT/hexudon-tt/' + local.split('/hexudon-tt/')[1]
                require(sha256(z.read(key)).hexdigest() == digest, key)
                checked.append(key)
    return dict(sha256=sha256(archive.read_bytes()).hexdigest(), checked=checked)


def rows(path):
    return [json.loads(s) for s in path.read_text().splitlines()]


def traffic(game, row):
    reported = {e['pos']: e['status'] for e in row['dawn']['traffics']}
    return {c: reported.get(c, 0) for c in game.roads}


def departures(game, row):
    for agent, route in zip(row['dawn']['agents'], row['actions'], strict=True):
        pos = agent['pos']
        for cmd in route:
            if cmd >= 0:
                if game.cells[pos] == 1:
                    yield pos
                pos = game.neighbor(pos, cmd)


def adjust_waits(game, sim, state, actions):
    """Keep each move and intermediate wait. Only resize the final wait for actual roads."""
    plans = []
    for pos, route in zip(state.positions, actions, strict=True):
        moves = list(route)
        while moves and moves[-1] < 0:
            moves.pop()
        left = state.step_limit
        for cmd in moves:
            if cmd < 0:
                left += cmd
            else:
                left -= _move_costs(sim, state.road_state, pos, state.day)[0]
                pos = game.neighbor(pos, cmd)
        if left < 0:
            return 'overrun'
        plans.append(moves + ([-left] if left else []))
    try:
        out = simulate_day(sim, state, plans, mode='server')
        return [len(out['brands']), out['servings']]
    except SimulationError:
        return 'invalid'


def inspect(path, name, arm):
    _, game, sim, roles, ghosts = load_case(name)
    replay = rows(path/'replay.jsonl')
    diags = rows(path/'diagnostics.jsonl')
    require(len(replay) == len(diags) == game.days, 'length')
    own = [Counter({int(c): n for c, n in r['own_stays'].items()}) for r in replay]
    opponents = [Counter({int(c): n for c, n in g['stays'].items()}) for g in ghosts]
    seen, misses, stats, previous = set(), [], Counter(), {}
    cache = path/'state/forecast-v1'/sha256(name.encode()).hexdigest()
    for d, (row, log) in enumerate(zip(replay, diags, strict=True)):
        agents = row['dawn']['agents']
        road = traffic(game, row)
        state = DayState(d, row['steps'], tuple(a['pos'] for a in agents), tuple(a['fuel'] for a in agents),
                         tuple(roles), road)
        finals = {k: v for k, v in log.items() if isinstance(v, dict) and 'b0' in v}
        require(len(finals) == 2, (name, arm, d, 'finalists'))
        originals = {k: simulate_day(sim, state, plan, mode='server') for k, plan in log['originals'].items()}
        stats['originals'] += len(originals)
        if 'proposals' in log:
            for k, out in originals.items():
                require(out['brands'] == log['proposals'][k]['brands'] and
                        out['servings'] == log['proposals'][k]['servings'], (name, d, k, 'proposal'))
        count = {k: len(v['brands']) for k, v in originals.items()}
        stats['better_today_available'] += int(max(count.values()) > len(row['brands']))
        if row['missing']:
            misses.append(dict(map=name, arm=arm, day=d+1, steps=row['steps'], missing=row['missing'],
                               alns=count['alns'], hexa=count['hexa'], pick=row['pick'], got=len(row['brands']),
                               **previous))
        pick = log['pick']
        stats['pick_'+pick] += 1
        stats['days'] += 1
        if 'beam' in log:
            stats.update({k:v for k,v in log['beam'].items() if k not in ('beam_ms','beam_depth')})
            stats['depth_'+str(log['beam']['beam_depth'])] += 1
            stats['forecaster_'+log['forecast']['source']] += 1
            stats.update({k:log['forecast'].get(k,0) for k in ('failed','projected','cut','skipped')})
        if d+1 < game.days:
            prev1, prev2 = (own[d-i] if d >= i else Counter() for i in (1, 2))
            oy, ot = others_scenario(game, d, road, prev1, prev2, 2, 1000+d)
            actual = traffic(game, replay[d+1])
            stats['transitions'] += 1
            if arm == 'new' and log['forecast']['source'] == 'hexa':
                raw = _read_prediction(cache, d)
                past = [_read_prediction(cache, d-i) for i in (1,2)]
                require(raw is not None, (name, d, 'no current projection'))
                history = [x if x is not None else (oy if d >= i else {}) for i,x in enumerate(past,1)]
                oprev = _fit_previous(game, d, road, prev1, prev2, *history)
                onow = {c: x*TODAY_WEIGHT for c,x in raw.items()}
        values, realized = {}, {}
        for k, v in finals.items():
            acts = v['actions'] if 'actions' in v else log['originals'][k]
            out = simulate_day(sim, state, acts, mode='server')
            b0, s0 = set(out['brands']), out['servings']
            if k.startswith('beam_'):
                require(len(b0) >= max(count.values()), 'beam lost current coverage')
                require(len(seen | b0) >= max(len(seen | set(x['brands'])) for x in originals.values()),
                        'beam lost match coverage')
                stats['beam_plus_today'] += int(len(b0) > max(count.values()))
            val, by = (len(seen | b0), 0, 0), ''
            if d+1 < game.days:
                own_now = Counter(game.server_stays(state.positions, acts, road, state.step_limit))
                generic = game.statuses_from_stays(own_now + Counter(ot), prev1 + Counter(oy))
                forecast = (generic if arm == 'old' else
                            {c: v['predicted'].get(str(c), 0) for c in game.roads})
                if arm == 'new':
                    expected = generic
                    if log['forecast']['source'] == 'hexa':
                        expected = game.statuses_from_stays(own_now + Counter(onow), prev1 + Counter(oprev))
                    require(expected == forecast, (name, d, k, 'forecast reconstruction'))
                tomorrow = DayState(d+1, game.day_steps[d+1], tuple(out['positions']), tuple(out['fuels']),
                                    tuple(roles), forecast)
                for engine in ('hexa', 'alns'):
                    cont = log['raw_next'][k][engine]
                    require(any(a >= 0 for route in cont for a in route), (name, d, k, engine, 'no moves'))
                    fut = simulate_day(sim, tomorrow, cont, mode='server')
                    if arm == 'new':
                        recorded = log['continuations'][k][engine]
                        require(recorded == dict(actions=cont, brands=fut['brands'], servings=fut['servings']),
                                (name,d,k,engine,'continuation'))
                    key = (len(seen | b0 | set(fut['brands'])), len(fut['brands']), fut['servings'])
                    stats['continuations'] += 1
                    if not by or key > val:
                        val, by = key, engine
                # Retrospective diagnostic only. Rebuild the next morning from
                # this finalist's traffic, including the one that was not played.
                prior = own[d-1] + opponents[d-1] if d else Counter()
                alternate = game.statuses_from_stays(own_now + opponents[d], prior)
                realized[k] = dict(today=len(b0), predicted_next=val[1],
                                   plans={solver:adjust_waits(game, sim, replace(tomorrow, road_state=alternate), a)
                                          for solver, a in log['raw_next'][k].items()})
                if k == pick:
                    require(alternate == actual, (name, d, 'recomputed next morning'))
                    previous = dict(previous_pick=k, forecast_types=val[1],
                                    replayed=realized[k]['plans'], finalists=realized)
                    if arm == 'new':
                        for cells, label in [(game.roads, 'cells'), (list(departures(game, replay[d+1])), 'moves')]:
                            stats[label] += len(cells)
                            for code, pred in [('base', generic), ('new', forecast)]:
                                stats[label+'_'+code+'_wrong'] += sum(pred[c] != actual[c] for c in cells)
                                stats[label+'_'+code+'_cost'] += sum(abs(ROAD_STEPS[pred[c]]-ROAD_STEPS[actual[c]])
                                                                      for c in cells)
            values[k] = (val[0], len(b0)+val[1], s0+val[2], len(b0), s0)
            require((v['b0'],v['s0'],v['by'],v['b1'],v['s1'],v['v']) ==
                    (len(b0),s0,by,val[1],val[2],list(values[k][:3])), (name,arm,d,k,'ranking'))
        require(pick == max(values, key=lambda k: (values[k], k == 'alns')), (name,arm,d,'pick'))
        seen.update(row['brands'])
    return stats, misses, [r['seconds'] for r in replay]


def audit(path):
    summary = read(path/'summary.json')
    require(not summary['errors'], 'incomplete benchmark')
    results = summary['results']
    stats, seconds = {k: Counter() for k in ('old','new')}, {'old':[], 'new':[]}
    misses, tables, per_map = [], [], {}
    for name, result in sorted(results.items()):
        a, b = result['old'], result['new']
        require(a['roles'] == b['roles'] and a['cap'] == b['cap'], name)
        def fmt(v):
            return ' / '.join(map(str, v))
        tables.append(f"| {name} | {fmt(a['cap'])} | {fmt(a['score'])} | {fmt(b['score'])} | "
                      f"{fmt(a['gap'])} | {fmt(b['gap'])} | {result['delta'][1]:+d} | {result['delta'][2]:+d} |")
        for arm in stats:
            rec = result[arm]
            counts, lost, elapsed = inspect(path/name/arm, name, arm)
            stats[arm].update(counts)
            seconds[arm].extend(elapsed)
            stats[arm].update(dict(tc1=rec['score'][0], tc2=rec['score'][1], tc3=rec['score'][2],
                                   missing_days=len(lost), missing_types=rec['gap'][1], missing_tc1=rec['gap'][0],
                                   full_maps=int(rec['gap'][1] == 0)))
            misses.extend(lost)
            if arm == 'new':
                per_map[name] = counts
    for k, s in seconds.items():
        stats[k].update(dict(p95=sorted(s)[ceil(.95*len(s))-1], maximum=max(s), seconds=round(sum(s),3)))
    lines = ['# So sánh theo map', '', 'Điểm theo thứ tự TC1 / TC2 / TC3. Trần và thiếu theo TC1 / TC2. '
             'Chênh lệch lấy bản mới trừ bản cũ. Trần giả định mỗi ngày lấy đủ mọi loại có hàng.', '',
             '| Map | Trần | Cũ | Mới | Thiếu cũ | Thiếu mới | ΔTC2 | ΔTC3 |',
             '|---|---:|---:|---:|---:|---:|---:|---:|', *tables,
             '', '## Số loại thiếu mỗi ngày', '', 'Chỉ liệt kê map có ít nhất một ngày hụt. '
             'Mỗi ô ghi số loại thiếu của bản cũ → bản mới. Dấu gạch ngang chỉ ngày nằm ngoài lịch map.', '']
    days = max(p['old']['days'] for p in results.values())
    lines.extend(['| Map | ' + ' | '.join(f'N{d+1}' for d in range(days)) + ' |',
                  '|---|' + '---:|' * days])
    for name, result in sorted(results.items()):
        if result['old']['misses'] or result['new']['misses']:
            def gap(d):
                if d > result['old']['days']:
                    return '–'
                old, new = (len(result[a]['misses'].get(str(d), [])) for a in ('old', 'new'))
                return f'**{old}→{new}**' if old != new else f'{old}→{new}'
            lines.append(f'| {name} | ' + ' | '.join(gap(d+1) for d in range(days)) + ' |')
    lines.extend(['', '## Sai số dự báo và quyết định dùng beam', '',
             'So hai cách dự báo trên cùng quỹ đạo của bản mới. Sai số là tổng trị tuyệt đối của chênh lệch '
             'số bước cần để rời ô đường, tính từng lần xe thực sự di chuyển trong ngày kế. '
             'Số bước này không phải thời gian tiết kiệm được. Cột cuối tính số ngày có ứng viên beam được '
             'trọng tài so sánh và số ngày được chọn.', '',
             '| Map | Lượt rời ô đường | Sai số gốc | Sai số mới | Beam được xét / chọn |',
             '|---|---:|---:|---:|---:|'])
    for name, s in per_map.items():
        lines.append(f"| {name} | {s['moves']} | {s['moves_base_cost']} | {s['moves_new_cost']} | "
                     f"{s['beam_kept']} / {s['pick_beam_alns'] + s['pick_beam_hexa']} |")
    lines.extend(['', '## Các ngày hụt TC2', '', 'Ngày tính từ 1. Mã loại giữ nguyên trong JSON. Hai cột ALNS và HEXA4U '
             'là số loại của từng đề xuất gốc hôm đó. Cột dự kiến là số loại tốt nhất trọng tài dự báo hôm trước '
             'cho phương án đã chọn. Dấu gạch ngang chỉ ngày đầu trận.', '',
             '| Map | Bản | Ngày | Bước | Dự kiến | ALNS | HEXA4U | Được chọn | Đạt | Mã loại thiếu |',
             '|---|---|---:|---:|---:|---:|---:|---|---:|---|'])
    for m in misses:
        label = 'cũ' if m['arm'] == 'old' else 'mới'
        lines.append(f"| {m['map']} | {label} | {m['day']} | {m['steps']} | {m.get('forecast_types','–')} | "
                     f"{m['alns']} | {m['hexa']} | {m['pick']} | {m['got']} | {', '.join(map(str,m['missing']))} |")
    delta = Counter('win' if p['delta'][1]>0 else 'loss' if p['delta'][1]<0 else 'tie' for p in results.values())
    return dict(arms=stats, tc2=delta, overall=summary['outcomes'], misses=misses, new_by_map=per_map,
                package=check_package(path)), lines


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    report, lines = audit(args.run)
    if args.report:
        args.report.mkdir(parents=True, exist_ok=True)
        (args.report/'audit.json').write_text(json.dumps(report, indent=2)+'\n')
        (args.report/'RESULTS.md').write_text('\n'.join(lines)+'\n')
    print(json.dumps({k:report[k] for k in ('arms','tc2','overall')}, indent=2))

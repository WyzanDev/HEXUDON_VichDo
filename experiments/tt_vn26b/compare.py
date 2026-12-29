"""Rebuild four-arm tables from verified paired runs and post-match dawn bounds."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path


def load(path):
    return json.loads(path.read_bytes())


def lines(path):
    return [json.loads(s) for s in path.read_bytes().splitlines()]


def check(ok, context):
    if not ok:
        raise ValueError(context)


def fmt(values):
    return ' / '.join(map(str, values))


def transitions(data, subset):
    items = [r for r in data if r['arm'] == subset]
    count = Counter()
    for r in items:
        a, opts = r['actual'], r['alternatives']
        count['lost'] += r['lost']
        count['missed_days'] += 1
        if 'upper_bound' in a:
            minimum = a['target'] - a['upper_bound']
            count['blocked'] += minimum
            count['blocked_days'] += bool(minimum)
        else:
            count['unknown'] += 1
        if not opts:
            continue
        pick = opts[r['pick']]
        base = pick['today'] + a['observed']
        count['preceded'] += 1
        count['optimistic_forecast'] += pick['expected'] > a['observed']
        for k, opt in opts.items():
            for final in opt['carried'].values():
                if isinstance(final, list):
                    count['valid'] += 1
                    count['better_tc2'] += final[0] + opt['today'] > base
                else:
                    count[final] += 1
        if any(o['upper'] is None for o in opts.values()):
            count['unresolved_pair'] += 1
            continue
        diff = max(v['today'] + v['upper'] for v in opts.values()) - pick['today'] - pick['upper']
        count['best_higher_days'] += diff > 0
        count['best_extra'] += diff
        if pick['upper'] < a['target']:
            count['all_blocked_days'] += all(v['upper'] < a['target'] for v in opts.values())
    return dict(count)


def snapshot(run, name, side, summary, audit, bounds):
    score = summary[name][side]
    path = run / name / side
    rows, logs = (lines(path / f'{key}.jsonl') for key in ('replay', 'diagnostics'))
    n = len(rows)
    check(len(logs) == n == score['days'], (name, side, 'day count'))
    seen = set()
    missed = {}
    for i, row in enumerate(rows):
        seen.update(row['brands'])
        check(i == row['day'] == logs[i]['day'] and
              len(set(row['brands'])) + len(row['missing']) == score['cap'][0], name)
        if row['missing']:
            missed[str(i+1)] = row['missing']
    points = [len(seen), sum(len(row['brands']) for row in rows), sum(row['servings'] for row in rows)]
    check(score['score'] == points == [audit[f'tc{i}'] for i in range(1, 4)], (name, side, points))
    gap = [c - p for c, p in zip(score['cap'], points[:2])]
    check(score['misses'] == missed and gap == score['gap'], name)
    evidence = [r for r in bounds if r['arm'] == side and r['map'] == name]
    check(len(evidence) == len(missed) and
          {str(r['day']): r['actual']['missing'] for r in evidence} == missed, (name, side, 'bounds'))
    return score, rows, logs


def run_dir(folder, kind):
    merged = folder / 'beam-final'
    return merged if kind == 'beam' and merged.is_dir() else folder / kind


def arm(folder, kind, side):
    run = run_dir(folder, kind)
    pairs = load(run / 'summary.json')
    audit = load(folder / f'audit-{kind}.json')
    bounds = lines(folder / f'handoffs-{kind}.jsonl')
    check(not pairs['errors'] and not audit['partial'] and
          set(pairs['results']) == set(audit['maps']) and len(audit['maps']) == 15, kind)
    stats, seconds, horizons, maps, changes = Counter(), [], [], {}, []
    for name in sorted(pairs['results']):
        score, rows, logs = snapshot(run, name, side, pairs['results'], audit['by_map'][name][side], bounds)
        maps[name] = score
        seconds.extend(row['seconds'] for row in rows)
        stats['days'] += len(rows)
        stats['full'] += score['gap'][1] == 0
        stats['missed'] += len(score['misses'])
        for i, value in enumerate(score['score'], 1):
            stats[f'tc{i}'] += value
        for i, value in enumerate(score['cap'], 1):
            stats[f'cap{i}'] += value
        if side != 'new':
            continue
        for d, log in enumerate(logs[:-1]):
            b = log['beam']
            if kind == 'traffic':
                check(b['enabled'] is False and b['beam_replays'] == 0, (name, d, 'beam enabled'))
            else:
                horizons.append(b['beam_horizon'])
                check(horizons[-1] == rows[d+1]['steps'], (name, d, 'horizon'))
                for key in ('beam_variants', 'beam_replays', 'beam_rollouts', 'beam_coverage_rejected', 'beam_valid'):
                    stats[key] += b[key]
                stats['reached_depth4'] += b['beam_depth'] == 4
                if b['beam_kept']:
                    chosen = log['pick'].startswith('beam_')
                    stats['multi_offered'] += b['beam_edits'] > 1
                    stats['multi_selected'] += b['beam_edits'] > 1 and chosen
                    stats['deep_offered'] += b['beam_winner_cut'] > 13
                    stats['deep_selected'] += b['beam_winner_cut'] > 13 and chosen
                    if chosen:
                        changes.append([name, d+1, log['pick'], b['beam_edits'], b['beam_winner_cut'],
                                        log[log['pick']]['b1'], len(rows[d+1]['brands'])])
    stats['loss'] = stats['cap2'] - stats['tc2']
    diagnosis = transitions(bounds, side)
    check(stats['days'] == 122 and stats['loss'] == diagnosis['lost'] and
          stats['missed'] == diagnosis['missed_days'], (side, 'coverage'))
    return dict(scores=maps, total=dict(stats), audit=audit['arms'][side], bounds=diagnosis,
                p95=sorted(seconds)[math.ceil(.95 * len(seconds))-1], maximum=max(seconds),
                horizon=[min(horizons), max(horizons)] if horizons else None, edits=changes)


def delta(old, new):
    result = dict(win=0, tie=0, loss=0, tc2_up={}, tc2_down={}, tc1_down=[], delta=[0, 0, 0])
    check(old.keys() == new.keys(), 'maps')
    for k in old:
        a, b = old[k], new[k]
        check(all(a[key] == b[key] for key in ('roles','days','cap')), (k, 'conditions'))
        x, y = a['score'], b['score']
        result['win' if y > x else 'tie' if y == x else 'loss'] += 1
        if y[0] < x[0]:
            result['tc1_down'].append(k)
        if y[1] != x[1]:
            result['tc2_up' if y[1] > x[1] else 'tc2_down'][k] = y[1] - x[1]
        for i in range(3):
            result['delta'][i] += y[i] - x[i]
    result['passes'] = result['delta'][1] > 0 and not (result['tc1_down'] or result['tc2_down'])
    return result


def build(folder):
    a, b = (load(run_dir(folder, kind) / 'manifest.json') for kind in ('traffic', 'beam'))
    for key in ('names','workers','python','TT_REAL_DAY','opponent_seed','solver_seed'):
        check(a[key] == b[key], key)
    check({k:v for k,v in a['env'].items() if k != 'TT_STATE'} ==
          {k:v for k,v in b['env'].items() if k != 'TT_STATE'}, 'environment')
    check(a['sources'].items() <= b['sources'].items(), 'shared source drift')
    runs = {label:arm(folder, kind, side) for kind, labels in [('traffic', ('A1','B')), ('beam', ('A2','C'))]
            for side,label in zip(('old','new'), labels)}
    pairs = [('A1','B'),('A2','C'),('A1','A2'),('B','C')]
    diffs = {f'{x}-{y}': delta(runs[x]['scores'], runs[y]['scores']) for x,y in pairs}
    return dict(runs=runs, comparisons=diffs)


def tables(result, folder):
    runs = result['runs']
    names = list(runs['B']['scores'])
    out = ['# Điểm và ngày hụt trên 15 map Việt Nam 2026', '',
           'A1 và A2 là hai lần chạy lại bản thi. B chỉ thêm dự báo. C dùng dự báo và beam cả ngày kế tiếp. '
           'Mỗi dòng ghi TC1 / TC2 / TC3. Trần và thiếu lần lượt là TC1 / TC2, theo số loại có hàng. '
           'Trần này có thể vượt khả năng di chuyển của đội xe. Ngày tính từ 1, mã loại giữ nguyên như trong map.', '']
    for old, new, kind in [('A1','B','traffic'),('A2','C','beam')]:
        a, b = (runs[k]['scores'] for k in [old, new])
        out += [f'## {new} so với {old}', '',
                f'| Map | Trần | {old} | Thiếu {old} | {new} | Thiếu {new} | Δ TC2 |',
                '|---|---:|---:|---:|---:|---:|---:|']
        for k in names:
            x, y = a[k], b[k]
            out.append(f"| {k} | {fmt(x['cap'])} | {fmt(x['score'])} | {fmt(x['gap'])} | "
                       f"{fmt(y['score'])} | {fmt(y['gap'])} | {y['score'][1] - x['score'][1]:+d} |")
        out += ['', '### Loại bị thiếu và giới hạn do thời gian', '',
                'Cột “Bắt buộc hụt” giữ vị trí và đường buổi sáng, bỏ giới hạn xăng. '
                'Cột cuối ghi số loại hôm trước + trần theo thời gian hôm sau nếu chọn từng phương án hôm trước. '
                'Dấu ★ chỉ phương án đã chọn. Dấu ? là chưa tính được cận. Dấu – là ngày đầu hoặc nhánh đối chứng '
                'không thử lại các lựa chọn. Các cận dùng để chẩn đoán sau trận, không cấp cho solver.', '',
                '| Map | Bản | Ngày | Mã loại hụt | Bắt buộc hụt | Phương án hôm trước và cận hai ngày |',
                '|---|---|---:|---|---:|---|']
        for row in lines(folder / f'handoffs-{kind}.jsonl'):
            detail = row['actual']
            label = old if row['arm'] == 'old' else new
            lost = detail['target'] - detail['upper_bound'] if 'upper_bound' in detail else '?'
            variants = ', '.join(f"{'★' if row['pick'] == k else ''}{k} {v['today']}+"
                                 f"{v['upper'] if v['upper'] is not None else '?'}"
                                 for k,v in row['alternatives'].items())
            out.append(f"| {row['map']} | {label} | {row['day']} | {', '.join(map(str,detail['missing']))} | "
                       f"{lost} | {variants or '–'} |")
        out.append('')
    out += ['## Những lần trọng tài chọn beam', '',
            'Số bước sửa là độ dài phần đuôi dài nhất được xét trong các xe đã sửa. '
            'Sáng hôm sau hai solver lập kế hoạch lại trên đường đã cập nhật.', '',
            '| Map | Ngày | Nguồn | Số xe sửa | Bước sửa | Dự kiến TC2 ngày sau | Thực đạt |',
            '|---|---:|---|---:|---:|---:|---:|']
    for row in runs['C']['edits']:
        out.append('| ' + ' | '.join(map(str, row)) + ' |')
    return '\n'.join(out) + '\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('report', type=Path)
    args = parser.parse_args()
    result = build(args.folder)
    args.report.write_text(tables(result, args.folder))
    print(json.dumps(result, indent=2, ensure_ascii=False))

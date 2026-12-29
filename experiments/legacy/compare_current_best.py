"""Replay archived complete matches and report best recorded scores per game ID.

This is retrospective selection, not a deployable portfolio or a new solver.
"""
from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return json.loads(Path(path).read_text())


def score_key(score):
    if not isinstance(score, list) or len(score) != 3 or any(type(x) is not int or x < 0 for x in score):
        raise ValueError('Expected three non-negative integer score components')
    return tuple(score)


def choose_best(candidates):
    if not candidates:
        return None
    # Prefer a frozen, newer solver when all actual score components tie.
    priority = {'coordinated-v2': 3, 'hybrid-v1': 2, 'baseline-v1': 1}
    return max(candidates, key=lambda c: (score_key(c['score']),
                                         c['scope'] == 'frozen', priority.get(c['solver'], 0)))


def reference_best_by_id(matches):
    result = {}
    for row in matches:
        if not row.get('complete_match', False):
            continue
        key = score_key(row['score'])
        if row['game'] not in result or key > score_key(result[row['game']]['score']):
            result[row['game']] = row
    return result


def engine():
    alias = 'best_report_frozen_engine'
    folder = ROOT / 'versions/coordinated-v2/source/hexudon'
    if alias not in sys.modules:
        spec = importlib.util.spec_from_file_location(alias, folder / '__init__.py',
                                                       submodule_search_locations=[str(folder)])
        package = importlib.util.module_from_spec(spec)
        sys.modules[alias] = package
        spec.loader.exec_module(package)
    return (importlib.import_module(alias + '.models'), importlib.import_module(alias + '.simulator'))


def replay(config, days, kinds, *, final, full_record, opponent_traffic=None):
    models, physics = engine()
    board = models.Board.from_json(config)
    agents = board.initial_agents(kinds)
    if [r['day'] for r in days] != list(range(len(board.day_steps))):
        raise ValueError('Not a complete match from day zero')
    if opponent_traffic is not None and len(opponent_traffic) != len(days):
        raise ValueError('Opponent traffic must cover every day')
    brands, history, types, parts, trace = set(), [], 0, 0, []
    for day, row in enumerate(days):
        roads = physics.next_roads(board, history)
        if full_record:
            obs = row['observation']
            assert [models.Agent.from_json(a) for a in obs['agents']] == agents
            assert models.road_statuses(obs) == roads
            actions = row['plan']['actions']
            saved = row['result']
            assert saved is not None and saved['valid']
        else:
            actions, saved = row['actions'], row
        result = physics.simulate_day(board, agents, roads, actions, board.day_steps[day])
        brands.update(result.brands)
        parts += result.servings
        types += len(result.brands)
        actual = [len(brands), types, parts]
        assert actual == saved['score']
        if full_record:
            assert saved['parts_today'] == result.servings
            assert saved['daily_brands'] == sorted(result.brands)
            assert [models.Agent.from_json(a) for a in saved['agents']] == result.agents
            assert {int(p): n for p, n in saved['traffic_counts'].items()} == dict(result.traffic)
            assert {int(p): n for p, n in saved['stock_remaining'].items()} == result.stock
        trace.append({'day': day, 'initial': [vars(a) for a in agents], 'actions': actions,
                      'end': [vars(a) for a in result.agents], 'score': actual,
                      'traffic': sorted(result.traffic.items())})
        agents = result.agents
        if opponent_traffic is not None:
            result.traffic.update({int(p): count for p, count in opponent_traffic[day].items()})
        history.append(result.traffic)
    assert final == [len(brands), types, parts]
    return {'days': len(days), 'valid': True,
            'trajectory_sha256': hashlib.sha256(json.dumps(trace, sort_keys=True,
                                                           separators=(',', ':')).encode()).hexdigest()}


def main():
    dataset = read(ROOT / 'benchmarks/comparison-v1/dataset.json')
    catalog = {i['game_id']: i for i in dataset}
    configs = {i['game_id']: read(ROOT / 'benchmarks/comparison-v1' / i['input']) for i in dataset}
    sources, candidates, checks = set(), {gid: [] for gid in catalog}, []

    def add(summary_path, row, *, solver, scope, source_snapshot, seed, run=None, manual=None):
        sources.add(summary_path)
        gid = row['game_id']
        if gid not in catalog:
            return
        score = row.get('score', row.get('final'))
        score_key(score)
        if run:
            path = ROOT / run / 'result.json'
            data = read(path)
            assert data['complete_match'] and data['mode'] == 'offline' and data['status'] == 'finished'
            assert data['config'] == configs[gid]
            assert data['game'] == gid and data['final'] == score
            kinds = data.get('agent_types', [1] + [0] * (len(data['config']['agents']) - 1))
            proof = replay(data['config'], data['rows'], kinds, final=score, full_record=True)
            sources.add(str(path.relative_to(ROOT)))
        else:
            assert manual is not None and manual['config'] == configs[gid]
            kinds = [1] + [0] * (len(manual['config']['agents']) - 1)
            proof = replay(manual['config'], manual['days'], kinds, final=score, full_record=False)
        assert kinds == [1] + [0] * (len(configs[gid]['agents']) - 1)
        if source_snapshot is not None:
            for name in ('models.py', 'simulator.py'):
                a = ROOT / source_snapshot / 'hexudon' / name
                b = ROOT / 'versions/coordinated-v2/source/hexudon' / name
                assert a.read_bytes() == b.read_bytes(), ('Physics differs', str(a))
        candidate = {'solver': solver, 'scope': scope, 'score': score, 'seed': seed,
                     'run': run, 'summary': summary_path, 'source_snapshot': source_snapshot,
                     'rerunnable_solver_snapshot': source_snapshot is not None, 'verification': proof}
        candidates[gid].append(candidate)
        checks.append({'game_id': gid, **candidate})

    paired_path = 'benchmarks/comparison-v1/summary.json'
    paired = read(ROOT / paired_path)
    for row in paired['rows']:
        for name in ('baseline', 'hybrid'):
            entry = row[name]
            add(paired_path, entry, solver=entry['version'], scope='frozen',
                source_snapshot='versions/' + entry['version'] + '/source', seed=entry['seed'], run=entry['run'])
    for rel in ('benchmarks/coordinated-v2/summary.json', 'benchmarks/coordinated-v2-mock/summary.json'):
        summary = read(ROOT / rel)
        for row in summary['rows']:
            add(rel, row, solver='coordinated-v2', scope='frozen',
                source_snapshot='versions/coordinated-v2/source', seed=summary['seed'], run=row['run'])
    for path in sorted((ROOT / 'artifacts/coordinated-dev').glob('*/summary.json')):
        summary = read(path)
        rel = str(path.relative_to(ROOT))
        for row in summary.get('rows', []):
            add(rel, row, solver=path.parent.name, scope='experimental',
                source_snapshot=str((path.parent / 'source').relative_to(ROOT)),
                seed=summary['seed'], run=row['run'])
    first_path = 'artifacts/coordinated-dev/attempt01.json'
    for row in read(ROOT / first_path):
        add(first_path, row, solver='attempt01', scope='experimental', source_snapshot=None,
            seed=row['seed'], manual=row)

    ref_path = 'refer/summary.json'
    sources.add(ref_path)
    refs = reference_best_by_id(read(ROOT / ref_path)['matches'])
    rows = []
    version_counts = {label: {group: {k: 0 for k in ('wins', 'ties', 'losses')}
                             for group in ('overall', 'practice', 'mock_test')}
                      for label in ('baseline-v1', 'hybrid-v1')}
    counts = {scope: {k: 0 for k in ('wins', 'ties', 'losses', 'unavailable')}
              for scope in ('best_frozen', 'best_recorded')}
    for item in dataset:
        gid = item['game_id']
        frozen = [c for c in candidates[gid] if c['scope'] == 'frozen']
        assert {c['solver'] for c in frozen} == {'baseline-v1', 'hybrid-v1', 'coordinated-v2'}
        best, recorded = choose_best(frozen), choose_best(candidates[gid])
        reference = refs.get(gid)
        if reference is not None:
            expected = {'players': configs[gid]['players'], 'agents': len(configs[gid]['agents']),
                        'days': len(configs[gid]['daySteps'])}
            assert all(reference[k] == v for k, v in expected.items()), ('Reference conditions differ', gid)
        outcomes = {}
        for label, candidate in [('best_frozen', best), ('best_recorded', recorded)]:
            outcomes[label] = ('unavailable' if reference is None else
                               'wins' if score_key(candidate['score']) > score_key(reference['score']) else
                               'losses' if score_key(candidate['score']) < score_key(reference['score']) else 'ties')
            counts[label][outcomes[label]] += 1
        coordinated = next(c for c in frozen if c['solver'] == 'coordinated-v2')
        for version in version_counts:
            previous = next(c for c in frozen if c['solver'] == version)
            key, other = score_key(coordinated['score']), score_key(previous['score'])
            outcome = 'wins' if key > other else 'losses' if key < other else 'ties'
            version_counts[version]['overall'][outcome] += 1
            version_counts[version][item['group']][outcome] += 1
        rows.append({**item, 'players': configs[gid]['players'], 'days': len(configs[gid]['daySteps']),
                     'coordinated_v2': coordinated, 'best_frozen': best, 'best_recorded': recorded,
                     'reference_best': reference, 'outcomes': outcomes})
    result = {'score_order': ['match_types', 'sum_daily_types', 'servings'], 'games': len(rows),
              'seed': 20261108, 'counts': counts, 'rows': rows,
              'coordinated_v2_vs_previous': version_counts,
              'coordinated_v2_reproducibility': {'matches': 34, 'days': 328, 'repetitions': 2,
                                                'practice_bundle': 'benchmarks/coordinated-v2',
                                                'mock_and_Q02_bundle': 'benchmarks/coordinated-v2-mock'},
              'candidate_runs_replayed': len(checks), 'candidate_days_replayed': sum(c['verification']['days'] for c in checks),
              'definition_best_frozen': 'Retrospective best of baseline-v1, hybrid-v1 and coordinated-v2; one actual complete-match score per ID.',
              'definition_best_recorded': 'Retrospective best including development variants and the replayable attempt01 actions without an archived solver snapshot.',
              'mode': 'offline closed-loop, zero opponent contribution, configured players divisor',
              'limitations': ['Best-of scores are not the result of one deployable solver.',
                              'Reference has no matching Mock IDs or Practice Q02; missing references are not wins.',
                              'Synthetic reference cases and matching Practice/Mock question numbers are not substituted.',
                              'Hardware, CPU budget, number of variants and seeds differ; no equal-budget claim.']}
    folder = ROOT / 'artifacts/current-best'
    folder.mkdir(exist_ok=True)
    (folder / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    (folder / 'verification.json').write_text(json.dumps({'checks': checks}, ensure_ascii=False, indent=2) + '\n')

    def fmt(score):
        return '(' + ','.join(map(str, score)) + ')'

    doc = ['# Kết quả tốt nhất hiện tại so với Reference tốt nhất', '',
           'Ngày lập bảng: 09/11/2026. Điểm so theo thứ tự loại toàn trận → tổng loại theo ngày → tổng phần.', '',
           '“Bản chốt tốt nhất” chọn một bộ điểm trọn trận thực tế giữa baseline-v1, hybrid-v1 và coordinated-v2. '
           '“Mọi thử nghiệm” tính thêm các biến thể phát triển đã phát lại kiểm tra. Hai cột là lựa chọn sau khi thấy kết quả; '
           'không đại diện cho một solver duy nhất tự biết chọn trước trận. Reference chọn bộ điểm tốt nhất trong các lượt đầy đủ cùng game ID.', '']
    for group, title in [('practice', 'Practice'), ('mock_test', 'Mock Test — offline')]:
        doc += ['## ' + title, '', '| Bài | Coordinated-v2 | Bản chốt tốt nhất | Mọi thử nghiệm tốt nhất | Reference tốt nhất | So Reference |',
                '| --- | --- | --- | --- | --- | --- |']
        for row in rows:
            if row['group'] != group:
                continue
            ref = fmt(row['reference_best']['score']) if row['reference_best'] else 'Chưa có'
            outcome = {'wins': 'Thắng', 'ties': 'Hòa', 'losses': 'Thua', 'unavailable': 'Chưa đối chiếu'}[row['outcomes']['best_recorded']]
            doc.append(f"| {row['question']} | {fmt(row['coordinated_v2']['score'])} | {fmt(row['best_frozen']['score'])} | {fmt(row['best_recorded']['score'])} | {ref} | {outcome} |")
        doc.append('')
    doc += ['## Nguồn của điểm cao nhất', '', '| Nhóm | Bài | Solver/biến thể | Hồ sơ phương án |', '| --- | --- | --- | --- |']
    for row in rows:
        best = row['best_recorded']
        link = best['run'] + '/result.json' if best['run'] else best['summary']
        doc.append(f"| {row['group']} | {row['question']} | {best['solver']} | [result]({ROOT / link}) |")
    totals = counts['best_recorded']
    available = totals['wins'] + totals['ties'] + totals['losses']
    losses = ', '.join(f"{r['group']}/{r['question']}" for r in rows if r['outcomes']['best_recorded'] == 'losses')
    source_ids = [i for i in read(ROOT / 'benchmarks/coordinated-v2-mock/dataset.json') if i['group'] == 'mock_test']
    mock_days = 2 * sum(len(configs[i['game_id']]['daySteps']) for i in source_ids)
    doc += ['', '## Kiểm chứng và giới hạn', '',
            f"- Đã phát lại {len(checks)} hồ sơ trận, {result['candidate_days_replayed']} phương án ngày trước khi chọn điểm tốt nhất.",
            '- Coordinated-v2 giữ nguyên nguồn và cấu hình đã chốt, seed 20261108. Mỗi ID có hai lần lặp độc lập, cùng phương án/diễn tiến; tám bài Practice cũ được dùng lại, Mock và Practice Q02 được chạy bổ sung.',
            f"- So với Reference trên {available} ID có đối chứng: {totals['wins']} thắng, {totals['ties']} hòa, {totals['losses']} thua; {totals['unavailable']} ID chưa có Reference. Các ca còn thua: {losses or 'không có'}.",
            f"- Coordinated-v2 trên Mock: {len(source_ids)} ID × 2 lần lặp, {mock_days} phương án ngày hợp lệ. Tổng cả Practice và Mock là 34 trận / 328 ngày, tính hai lần lặp.",
            f"- Coordinated-v2 so với hybrid-v1 trên 17 bài: {version_counts['hybrid-v1']['overall']['wins']} thắng, {version_counts['hybrid-v1']['overall']['ties']} hòa, {version_counts['hybrid-v1']['overall']['losses']} thua.",
            '- Reference đối chiếu đúng game ID. Những ID chưa có nằm trong cột “Chưa có”; không thay bằng câu cùng số hoặc các case synthetic. Số đội/giao thông có thể khác giữa Practice và Mock.',
            '- Mock chạy offline với đóng góp lưu lượng đối thủ bằng 0, vẫn chia lưu lượng theo số đội trong cấu hình. Chưa phải điểm nộp Mock online hoặc xếp hạng thi đấu.',
            '- Không dùng trạng thái tương lai đã lưu trong lúc giải; mỗi solver tự tạo diễn tiến sau từ hành động của mình. Không huấn luyện hoặc rollout ngày tương lai trong planner.',
            '- Trial attempt01 có đủ bản đồ và phương án để phát lại điểm, nhưng không có snapshot nguồn solver. Nhãn nguồn từng điểm nằm trong bảng trên và JSON; dùng cột bản chốt nếu cần nguồn đã khóa.',
            '- Không cộng từng thành phần tối đa từ nhiều trận. Số lần thử và ngân sách khác Reference, nên đây là bảng thành tích đã ghi nhận, không phải thử nghiệm bằng CPU hoặc kiểm định trên dữ liệu chưa nhìn thấy.',
            '', '## Tệp và cách tái lập', '',
            '- `benchmarks/coordinated-v2-mock/`: đầu vào, cấu hình, manifest và hai lượt chạy bổ sung đã khóa.',
            '- `artifacts/current-best/summary.json`: toàn bộ điểm, solver, ID, nguồn và trạng thái đối chiếu.',
            '- `artifacts/current-best/verification.json`: kết quả phát lại từng ứng viên.',
            '', '```bash',
            'PYTHONHASHSEED=0 .venv/bin/python benchmarks/coordinated-v2-mock/reproduce.py',
            'PYTHONHASHSEED=0 .venv/bin/python benchmarks/coordinated-v2-mock/reproduce.py --verify-only',
            '.venv/bin/python experiments/legacy/compare_current_best.py', '```', '']
    (ROOT / 'docs/history/CURRENT_BEST_VS_REFERENCE.md').write_text('\n'.join(doc))
    sources.add('experiments/legacy/compare_current_best.py')
    sources.add('benchmarks/comparison-v1/dataset.json')
    sources.add('versions/coordinated-v2/manifest.json')
    for item in dataset:
        sources.add('benchmarks/comparison-v1/' + item['input'])
    for name in ('models.py', 'simulator.py'):
        sources.add('versions/coordinated-v2/source/hexudon/' + name)
    manifest = {'files': {rel: hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() for rel in sorted(sources)}}
    (folder / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps({'games': len(rows), 'counts': counts, 'candidate_runs_replayed': len(checks),
                      'candidate_days_replayed': result['candidate_days_replayed']}, indent=2))


if __name__ == '__main__':
    main()

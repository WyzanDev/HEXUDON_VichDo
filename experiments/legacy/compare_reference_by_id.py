"""Compare replayed best recorded scores with the latest user-supplied ID table."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from experiments.legacy.compare_current_best import replay, score_key
from hexudon.core.records import now, read, save


REFERENCE = ROOT / 'refer/benchmark-by-id-20261110.json'
OUTPUT = ROOT / 'artifacts/reference-by-id-20261110'


def outcome(score, reference):
    return 'wins' if score_key(score) > score_key(reference) else 'losses' if score_key(score) < score_key(reference) else 'ties'


def main():
    reference = read(REFERENCE)
    image = ROOT / reference['source_image']
    assert hashlib.sha256(image.read_bytes()).hexdigest() == reference['source_image_sha256']
    refs = {row['game_id']: row['score'] for row in reference['rows']}
    assert len(refs) == len(reference['rows']), 'Duplicate Reference game ID'
    dataset = read(ROOT / 'benchmarks/comparison-v1/dataset.json')
    catalog = {row['game_id']: row for row in dataset}
    assert set(refs) == set(read(ROOT / 'configs/games.json')['practice'].values())
    for score in refs.values():
        score_key(score)
    sources = {str(REFERENCE.relative_to(ROOT)), reference['source_image'],
               'configs/games.json', 'benchmarks/comparison-v1/dataset.json',
               'experiments/legacy/compare_reference_by_id.py', 'experiments/legacy/compare_current_best.py'}
    configs = {}
    for gid in refs:
        relative = 'benchmarks/comparison-v1/' + catalog[gid]['input']
        configs[gid] = read(ROOT / relative)
        sources.add(relative)

    candidates = {gid: [] for gid in refs}
    excluded = []
    paths = sorted((ROOT / 'runs').glob('*/*/result.json'))
    paths += sorted((ROOT / 'artifacts/coordinated-dev').glob('*/runs/*/*/result.json'))
    for path in paths:
        data = read(path)
        gid = data.get('game')
        if gid not in refs or not data.get('complete_match') or data.get('status') != 'finished':
            continue
        if data.get('mode') != 'offline':
            continue
        assert data['config'] == configs[gid], ('Different input', str(path))
        score_key(data['final'])
        over_budget = []
        for row in data['rows']:
            runtime = row['runtime']
            measured = runtime.get('planning_seconds')
            limits = data['config'].get('daySeconds')
            if runtime.get('within_measured_budget') is False or (
                measured is not None and limits and
                measured + (runtime.get('validation_seconds') or 0) > limits[row['day']] - 3
            ):
                over_budget.append(row['day'])
        relative = str(path.relative_to(ROOT))
        sources.add(relative)
        if over_budget:
            excluded.append({'record': relative, 'reason': 'measured day budget exceeded', 'days': over_budget})
            continue
        candidates[gid].append({
            'record': relative, 'score': data['final'], 'solver': data['solver'],
            'run_name': data['run_name'], 'seed': data.get('seed'),
            'seed_derivation': data.get('seed_derivation', 'legacy game-ID seed; see source snapshot'),
            'seed_config_sha256': data.get('seed_config_sha256'),
            'source_snapshot': data.get('provenance', {}).get('source_snapshot'),
        })

    verified = {}

    def verify(candidate):
        if candidate['record'] in verified:
            return verified[candidate['record']]
        data = read(ROOT / candidate['record'])
        proof = replay(data['config'], data['rows'], data['agent_types'],
                       final=data['final'], full_record=True)
        if candidate['source_snapshot']:
            for name in ('models.py', 'simulator.py'):
                source = ROOT / candidate['source_snapshot'] / 'hexudon' / name
                frozen = ROOT / 'versions/coordinated-v2/source/hexudon' / name
                assert source.read_bytes() == frozen.read_bytes(), ('Physics differs', str(source))
                sources.add(str(source.relative_to(ROOT)))
        verified[candidate['record']] = {**candidate, **proof}
        return verified[candidate['record']]

    counts = {scope: {label: 0 for label in ('wins', 'ties', 'losses')}
              for scope in ('best_recorded', 'portfolio_v3_historical')}
    rows = []
    for gid, reference_score in refs.items():
        available = candidates[gid]
        assert available, ('Missing local matches', gid)
        # Stable path order resolves ties; every selected score is one actual match.
        best = max(available, key=lambda row: score_key(row['score']))
        portfolio = next(row for row in available
                         if row['run_name'] == 'research-v3-portfolio-v3-all01-seed20261108')
        verify(best)
        verify(portfolio)
        common_seed = next((row for row in available if row['run_name'] == 'portfolio-v3-board-seed-v2'), None)
        if common_seed:
            verify(common_seed)
        outcomes = {'best_recorded': outcome(best['score'], reference_score),
                    'portfolio_v3_historical': outcome(portfolio['score'], reference_score)}
        for scope, label in outcomes.items():
            counts[scope][label] += 1
        rows.append({**catalog[gid], 'reference_score': reference_score,
                     'best_recorded': best, 'portfolio_v3_historical': portfolio,
                     'board_seed_v2': common_seed, 'outcomes': outcomes,
                     'servings_difference': best['score'][2] - reference_score[2],
                     'first_two_components_equal': best['score'][:2] == reference_score[:2],
                     'candidate_count': len(available)})
    assert all(row['first_two_components_equal'] for row in rows)
    for name in ('models.py', 'simulator.py'):
        sources.add('versions/coordinated-v2/source/hexudon/' + name)
    total = lambda key: sum(row[key]['score'][2] for row in rows)
    reference_total = sum(row['reference_score'][2] for row in rows)
    summary = {
        'verified_at': now(), 'reference': str(REFERENCE.relative_to(ROOT)),
        'reference_evidence': 'Scores transcribed from the supplied image; Reference replay, configuration and CPU budget were not provided.',
        'selection': 'Retrospective per-ID best among complete offline recorded matches within any recorded day budget; includes historical game-ID seeds and solver variants.',
        'new_solver_search_performed': False, 'counts': counts, 'rows': rows,
        'totals': {'reference_servings': reference_total,
                   'best_recorded_servings': total('best_recorded'),
                   'best_recorded_difference': total('best_recorded') - reference_total,
                   'portfolio_v3_historical_servings': total('portfolio_v3_historical'),
                   'portfolio_v3_historical_difference': total('portfolio_v3_historical') - reference_total},
        'eligible_recorded_matches': sum(len(v) for v in candidates.values()),
        'selected_matches_replayed': len(verified),
        'selected_days_replayed': sum(proof['days'] for proof in verified.values()),
        'excluded_candidates': excluded,
    }
    save(OUTPUT / 'summary.json', summary)
    save(OUTPUT / 'verification.json', {'checks': list(verified.values())})
    save(OUTPUT / 'manifest.json', {'files': {
        relative: hashlib.sha256((ROOT / relative).read_bytes()).hexdigest()
        for relative in sorted(sources)}})

    fmt = lambda score: '(' + ', '.join(map(str, score)) + ')'
    labels = {'wins': 'Thắng', 'ties': 'Hòa', 'losses': 'Thua'}
    best_counts = counts['best_recorded']
    portfolio_counts = counts['portfolio_v3_historical']
    losses = ', '.join(row['question'] for row in rows if row['outcomes']['best_recorded'] == 'losses')
    portfolio_losses = ', '.join(
        f"{row['question']} {row['portfolio_v3_historical']['score'][2]} < {row['reference_score'][2]}"
        for row in rows if row['outcomes']['portfolio_v3_historical'] == 'losses')
    common = [row for row in rows if row['board_seed_v2'] is not None]
    assert {row['question'] for row in common} == {'Q01', 'Q02'}
    assert common[0]['board_seed_v2']['score'] == common[1]['board_seed_v2']['score']
    common_score = common[0]['board_seed_v2']['score']
    common_difference = common_score[2] - common[0]['reference_score'][2]
    assert common_difference == common_score[2] - common[1]['reference_score'][2]
    doc = [
        '# Kết quả tốt nhất so với Reference theo ID — 10/11/2026', '',
        f"Kiểm tra lúc {summary['verified_at']}. Đã ghép đủ 9/9 game ID trong [ảnh Reference]({image}). "
        'Điểm so theo thứ tự loại toàn trận → tổng loại theo ngày → tổng phần.', '',
        f"Kết quả tốt nhất đã ghi nhận: **{best_counts['wins']} thắng, {best_counts['ties']} hòa, "
        f"{best_counts['losses']} thua**; còn thua {losses or 'không có'}. "
        'Hai thành phần loại bằng nhau ở cả chín bài, nên chênh lệch dưới đây là chênh lệch phần.', '',
        '| Bài Practice | Game ID | Ta tốt nhất đã ghi nhận | Reference trong ảnh | Chênh phần | So sánh |',
        '| --- | --- | --- | --- | ---: | --- |',
    ]
    for row in rows:
        doc.append(f"| {row['question']} | `{row['game_id']}` | {fmt(row['best_recorded']['score'])} | "
                   f"{fmt(row['reference_score'])} | {row['servings_difference']:+d} | {labels[row['outcomes']['best_recorded']]} |")
    doc += ['',
        f"Tổng phần trên chín ID: **{total('best_recorded'):,} so {reference_total:,}**, hơn **{total('best_recorded') - reference_total} phần**. "
        'Q01/Q02 là cùng cấu hình nên tổng này đếm hai ID, không phải chín bài độc lập.', '',
        '## Nguồn điểm tốt nhất', '',
        '| Bài | Lượt chạy được chọn | Hồ sơ đã phát lại |', '| --- | --- | --- |',
    ]
    for row in rows:
        best = row['best_recorded']
        doc.append(f"| {row['question']} | {best['run_name']} | [result.json]({ROOT / best['record']}) |")
    doc += ['', '## Phân biệt với một cấu hình solver', '',
        'Cột tốt nhất chọn một lượt đầy đủ cho mỗi ID trong lịch sử; nguồn từng lượt nằm trong bảng trên. '
        'Đây là chọn sau khi xem kết quả, chưa phải một solver/cấu hình/seed chung tự đạt toàn bộ bảng.', '',
        'Portfolio-v3 với một cấu hình lịch sử đã khóa (`portfolio-v3-all01`, seed theo game ID) '
        f"so ảnh mới có **{portfolio_counts['wins']} thắng, {portfolio_counts['ties']} hòa, "
        f"{portfolio_counts['losses']} thua**: {portfolio_losses}. "
        'Q01 đạt 617 và Q02 đạt 619 trong lượt lịch sử này.', '',
        'Quy tắc seed theo cấu hình vừa sửa mới được chạy đầy đủ cho Q01/Q02: cả hai đạt '
        f"**{fmt(common_score)}**, chênh Reference **{common_difference:+d} phần mỗi ID**. Các giá trị 619 trong bảng tốt nhất "
        'thuộc các lượt lịch sử. Chưa chạy lại đủ chín bài với quy tắc seed mới. '
        f"[Kiểm chứng seed mới]({ROOT / 'artifacts/config-seed-v2-20261110/REPORT.md'}).", '',
        '## Kiểm chứng và phạm vi', '',
        f"Đã rà {summary['eligible_recorded_matches']} hồ sơ offline đầy đủ, phát lại độc lập "
        f"{summary['selected_matches_replayed']} hồ sơ được chọn ({summary['selected_days_replayed']} ngày) "
        'bằng simulator trong snapshot đã khóa. Kiểm tra trạng thái đầu ngày, hành động hợp lệ, '
        'vị trí/nhiên liệu cuối ngày, loại/phần, tồn kho và traffic. Không tìm kiếm solver mới trong lần so sánh này.', '',
        'Reference được đọc từ ảnh người dùng gửi; chưa có replay/cấu hình/máy/ngân sách CPU của Reference '
        'để xác nhận điều kiện thực nghiệm bằng nhau. Điểm của ta trong bảng là các lượt offline có thể phát lại; '
        'không gắn nhãn đã nộp server cho các trial chỉ chạy offline.', '',
        'Ảnh mới chỉ cung cấp chín ID Practice. Không ghép điểm sang Mock Test dù có cùng số câu.', '',
        '## Dữ liệu và tái lập', '',
        f"- [Reference nhập từ ảnh]({REFERENCE})",
        f"- [Bảng điểm và nguồn]({OUTPUT / 'summary.json'})",
        f"- [Kết quả phát lại]({OUTPUT / 'verification.json'})", '',
        '```bash', '.venv/bin/python experiments/legacy/compare_reference_by_id.py', '```', '',
    ]
    (ROOT / 'docs/history/BEST_VS_REFERENCE_20261110.md').write_text('\n'.join(doc))
    print(json.dumps({'counts': counts, 'totals': summary['totals'],
                      'replayed_matches': len(verified), 'report': 'docs/history/BEST_VS_REFERENCE_20261110.md'},
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

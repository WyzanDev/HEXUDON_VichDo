"""Build a comparison for one research solver, without per-ID best-of selection."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return json.loads(path.read_text())


def outcome(score, other):
    if other is None:
        return 'unavailable'
    return 'wins' if score > other else 'losses' if score < other else 'ties'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', required=True)
    parser.add_argument('--repeat')
    args = parser.parse_args()
    base = ROOT / 'artifacts/research-v3'
    candidate = read(base / args.candidate / 'summary.json')
    audit = read(base / args.candidate / 'audit.json')
    catalog = read(ROOT / 'benchmarks/comparison-v1/dataset.json')
    old = read(ROOT / 'artifacts/current-best/summary.json')
    old = {row['game_id']: row for row in old['rows']}
    cases = {row['game_id']: row for row in candidate['rows']}
    assert len(cases) == len(audit['checks']) and audit['eligible_complete_rows']
    repeated = None
    if args.repeat:
        repeat = read(base / args.repeat / 'summary.json')
        other_audit = read(base / args.repeat / 'audit.json')
        assert repeat['seed'] == candidate['seed'] and repeat['settings']['planner'] == candidate['settings']['planner']
        other = {row['game_id']: row for row in repeat['rows']}
        assert cases.keys() == other.keys() and len(other_audit['checks']) == len(other)
        repeated = all(row['semantic_sha256'] == other[gid]['semantic_sha256'] for gid, row in cases.items())
        assert repeated, 'Same-configuration reproducibility failed'
    counters = {k: {o: 0 for o in ('wins', 'ties', 'losses', 'unavailable')}
                for k in ('coordinated_v2', 'best_recorded_before_research', 'reference')}
    rows, walls, cpus, checked_wall, times_by_limit = [], [], [], [], {}
    for item in catalog:
        gid = item['game_id']
        if gid not in cases:
            continue
        entry, previous = cases[gid], old[gid]
        before = previous['best_recorded']['score']
        v2 = previous['coordinated_v2']['score']
        ref = entry['reference_best']
        results = {k: outcome(entry['score'], value) for k, value in
                   [('coordinated_v2', v2), ('best_recorded_before_research', before), ('reference', ref)]}
        for k, value in results.items():
            counters[k][value] += 1
        measured_runs = [read(ROOT / entry['run'] / 'result.json')]
        if args.repeat:
            measured_runs.append(read(ROOT / other[gid]['run'] / 'result.json'))
        for run in measured_runs:
            for day in run['rows']:
                runtime = day['runtime']
                walls.append(runtime['planning_seconds'])
                cpus.append(runtime['cpu_seconds'])
                measured = runtime['planning_seconds'] + runtime['validation_seconds']
                checked_wall.append(measured)
                limit = run['config']['daySeconds'][day['day']]
                times_by_limit.setdefault(str(limit), []).append(measured)
        rows.append({**item, 'score': entry['score'], 'coordinated_v2': v2,
                     'best_recorded_before_research': before, 'reference_best': ref,
                     'outcomes': results, 'run': entry['run'], 'semantic_sha256': entry['semantic_sha256']})
    refs = [r for r in rows if r['reference_best'] is not None]
    candidate_parts = sum(r['score'][2] for r in refs)
    ref_parts = sum(r['reference_best'][2] for r in refs)
    summary = {'candidate': args.candidate, 'repeat': args.repeat,
               'seed': candidate['seed'], 'same_trajectories_in_new_process': repeated,
               'complete_cases': len(rows), 'expected_cases': len(catalog), 'full_catalog_complete': len(rows) == len(catalog),
               'verified_matches': len(rows)*(2 if repeated else 1), 'repetitions': 2 if repeated else 1,
               'source_audit': str((base / args.candidate / 'audit.json').relative_to(ROOT)),
               'comparisons': counters, 'rows': rows, 'runtime': {
                   'days': len(walls), 'planning_mean_seconds': mean(walls), 'planning_max_seconds': max(walls),
                   'planning_validation_max_seconds': max(checked_wall), 'cpu_mean_seconds': mean(cpus),
                   'cpu_scope': candidate['settings'].get('cpu_scope', 'parent Python process only'),
                   'planning_validation_by_day_limit': {k: {'samples': len(v), 'mean': mean(v), 'max': max(v),
                                                           'reserve_seconds': float(k)-max(v)}
                                                       for k, v in sorted(times_by_limit.items())}},
               'matching_reference_parts': {'candidate': candidate_parts, 'reference': ref_parts,
                                             'difference': candidate_parts-ref_parts,
                                             'percent': 100*(candidate_parts/ref_parts-1) if ref_parts else None,
                                             'lexicographic_heads_equal_in_every_case': all(r['score'][:2] == r['reference_best'][:2] for r in refs)},
               'mode': 'offline closed-loop; fixed inputs/seed; zero opponent traffic; per-solver own state trajectory',
               'selection': 'One configuration for every ID; not retrospective per-ID selection.',
               'limitations': ['Reference is best of its recorded complete matches; machines, seeds and CPU budgets differ.',
                               'Mock and Practice Q02 have no matching Reference.',
                               'These cases were used for development, not a held-out generalization test.',
                               'No global optimality certificate or claim of highest possible contest score.']}
    best_path = base / 'best-recorded.json'
    retrospective = read(best_path) if best_path.exists() else None
    if retrospective:
        summary['retrospective_best'] = {
            'source': str(best_path.relative_to(ROOT)), 'definition': retrospective['definition'],
            'different_from_common_configuration': [r for r in retrospective['rows']
                                                   if r['best_recorded']['score'] != r['single_configuration']]}
    (base / 'comparison.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2)+'\n')
    fmt = lambda score: '—' if score is None else '('+','.join(map(str, score))+')'
    lines = ['# Kết quả nghiên cứu portfolio-v3', '',
             f"Cấu hình `{args.candidate}`, seed `{candidate['seed']}`, hoàn thành {len(rows)}/{len(catalog)} ID, "
             f"{summary['repetitions']} lượt / {summary['verified_matches']} trận được kiểm tra. "
             'Một cấu hình chung; không chọn biến thể sau khi thấy điểm riêng từng ID.', '',
             'Điểm so theo loại toàn trận → tổng loại theo ngày → tổng phần. Simulator kiểm tra phương án hiện tại; '
             'benchmark cả trận là offline closed-loop với traffic đối thủ bằng 0.', '',
             '| Nhóm | Bài | V2 chốt | Tốt nhất trước nghiên cứu¹ | Cấu hình mới | Reference tốt nhất | So Reference |',
             '| --- | --- | --- | --- | --- | --- | --- |']
    for row in rows:
        label = {'wins': 'Thắng', 'ties': 'Hòa', 'losses': 'Thua', 'unavailable': 'Chưa có'}[row['outcomes']['reference']]
        lines.append(f"| {row['group']} | {row['question']} | {fmt(row['coordinated_v2'])} | "
                     f"{fmt(row['best_recorded_before_research'])} | {fmt(row['score'])} | {fmt(row['reference_best'])} | {label} |")
    lines += ['', '¹ Cột lịch sử là best-of sau khi quan sát kết quả các trial cũ; không phải một solver tự chọn trước trận.', '',
              '## Chất lượng, ngân sách và tái lập', '',
              f"- So v2: {counters['coordinated_v2']}; so lịch sử: {counters['best_recorded_before_research']}; so Reference: {counters['reference']}.",
              f"- Trên {len(refs)} bài có Reference: {candidate_parts} so {ref_parts} phần, chênh {candidate_parts-ref_parts:+d} "
              f"({summary['matching_reference_parts']['percent']:.3f}%). Chỉ diễn giải tổng phần cùng với các tiêu chí loại ở bảng.",
              f"- {len(walls)} ngày: lập kế hoạch trung bình {mean(walls):.3f}s, lớn nhất {max(walls):.3f}s; "
              f"planning + validation lớn nhất {max(checked_wall):.3f}s. CPU: {summary['runtime']['cpu_scope']}."]
    for limit, times in sorted(times_by_limit.items()):
        lines.append(f"- Giới hạn {limit}s: {len(times)} ngày, planning + validation lớn nhất {max(times):.3f}s; "
                     f"còn {float(limit)-max(times):.3f}s trước deadline theo phép đo offline.")
    lines += [f"- Tái lập từ tiến trình mới: {'chưa kiểm chứng' if repeated is None else 'khớp toàn bộ quan sát, hành động và kết quả ngày'}. "
              'Hash không bao gồm thời gian chạy hoặc diagnostics.', '',
              'Nguồn baseline/v1/v2 và fixture khóa giữ nguyên. Các bundle mới lưu source, config, search, native source/hash và lệnh tái lập. '
              'Audit phát lại với simulator trong snapshot v2; không chỉ tin điểm planner tự báo.', '',
              '## Các phép thử thành phần', '',
              '| Trial | Phạm vi hoàn thành | Q01 | Q08 | Ghi chú |', '| --- | --- | --- | --- | --- |']
    labels = [('swapco-smoke01', 'SWAP* + cluster DP'), ('route-master-smoke01', 'Master đầu; mất loại Q01'),
              ('enriched-master-smoke01', 'Tiền tố cứu loại'), ('bounded-master-reference01', 'Đủ 8 Reference'),
              ('patrol-dp-smoke01', 'DP cả tuyến'), ('fragment-dp-smoke01', 'DP đoạn cố định lịch'),
              ('multistart-master-smoke01', 'Ba điểm khởi đầu'), ('route-beam-smoke01', 'Beam thưởng/tài nguyên'),
              ('terminal-access-smoke01', 'Tiêu chí tiếp cận cuối ngày'), ('portfolio-v3-smoke01', 'Bản kết hợp')]
    labels.append(('coordinated-budget-control01', 'V2: 768 vòng ALNS, 36 phương án khởi tạo phủ loại'))
    for label, note in labels:
        path = base / label / 'summary.json'
        if not path.exists():
            continue
        trial = read(path)
        selected = {r['question']: r['score'] for r in trial['rows'] if r['group'] == 'practice'}
        lines.append(f"| {label} | {len(trial['rows'])} trận | {fmt(selected.get('Q01'))} | {fmt(selected.get('Q08'))} | {note} |")
    lines += ['', 'Lượt `priced-master-reference01` chỉ hoàn thành ba bài rồi lỗi watchdog tại Q06; không tính là lượt đủ tám bài. '
              'Các lượt helper cũ trước khi có work cap không có bảo đảm chặn khối lượng tương tự bản mới. '
              'Không suy ra đóng góp riêng từng thành phần chỉ từ smoke hai bài; chúng có tương tác và làm quỹ đạo ngày sau thay đổi.', '',
              'Đối chứng v2 tăng ngân sách dùng cùng seed 20261108, fixture, vai trò và threshold; chỉ tăng vòng ALNS/khởi tạo. '
              'Q01 bằng bản kết hợp ở 617 phần, Q08 đạt 675 so 697. Đây là đối chứng trên hai bài, chưa phải kết luận '
              'về mọi cách cấp ngân sách cho v2 hoặc đóng góp nhân quả riêng của từng paper. Không coi số vòng là ngân sách CPU bằng nhau.', '',
              '## Giới hạn của kết luận', '',
              'Chưa có đối chứng Reference cho Mock/Q02. Reference dùng máy, seed, số biến thể và ngân sách CPU khác; '
              'đây là so điểm với kết quả tốt nhất đã cung cấp, không phải đối chứng cùng CPU. Ngân sách đo chưa gồm latency mạng '
              'hoặc traffic thực tế của đối thủ. Các bài đã được dùng phát triển; không khẳng định tổng quát hóa trên bài chưa thấy.', '',
              'Mọi mức tăng đều là số đo, không phải bảo đảm tối ưu hoặc cam kết điểm thi. '
              'Phương pháp/DOI và mức đã đọc: [nghiên cứu](/home/ubuntu/Documents/PROCON/docs/history/RESEARCH_FOR_REFERENCE_BREAKTHROUGH.md). '
              'Cấu hình chi tiết: [thuật toán](/home/ubuntu/Documents/PROCON/docs/PORTFOLIO_V3_ALGORITHM.md).', '']
    if retrospective:
        lines += ['## Điểm tốt nhất đã ghi nhận khi tính cả trial', '',
                  'Các trường hợp dưới đây có một nguồn khác tốt hơn cấu hình chung. Đây là lựa chọn sau khi đã biết kết quả, '
                  'không phải kết quả của một bộ chọn solver tự biết trước trận. Chọn nguyên bộ điểm của một trận hợp lệ, '
                  'không trộn các thành phần điểm.', '',
                  '| Nhóm | Bài | Cấu hình chung | Tốt nhất đã ghi nhận | Nguồn |',
                  '| --- | --- | --- | --- | --- |']
        for row in summary['retrospective_best']['different_from_common_configuration']:
            selected_best = row['best_recorded']
            run_link = ROOT / selected_best['run'] / 'result.json'
            lines.append(f"| {row['group']} | {row['question']} | {fmt(row['single_configuration'])} | "
                         f"{fmt(selected_best['score'])} | [{selected_best['label']}]({run_link}) |")
        lines += ['', 'Chi tiết đủ 17 ID và nguồn/config tương ứng: '
                  '[best-recorded.json](/home/ubuntu/Documents/PROCON/artifacts/research-v3/best-recorded.json). '
                  'V2 vẫn là lựa chọn tốt nhất đã đo cho đúng fixture Mock Q18; không suy kết quả đó sang traffic đối thủ thực tế.', '']
    (ROOT / 'docs/history/RESEARCH_V3_RESULTS.md').write_text('\n'.join(lines))
    print('Saved', len(rows), 'cases;', counters, 'repeat:', repeated)


if __name__ == '__main__':
    main()

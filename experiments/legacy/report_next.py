"""Create a full-suite report without best-per-ID selection across algorithms."""
import argparse
from collections import Counter
import json
from pathlib import Path

from audit_next import audit, compare

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT/'artifacts/research-next'


def read(p):
    return json.loads(p.read_text())


def outcomes(counts):
    text = f"{counts.get('win',0)} thắng / {counts.get('tie',0)} hòa / {counts.get('loss',0)} thua"
    if counts.get('unavailable'):
        text += f"; {counts['unavailable']} không có đối chứng"
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate', required=True)
    parser.add_argument('--control', default='control-v3-configseed')
    parser.add_argument('--repeat')
    args = parser.parse_args()
    labels = [p.parent.name for p in BASE.glob('*/summary.json')
              if (p.parent/'config.json').exists() and (p.parent/'manifest.json').exists()]
    results = {label: audit(label) for label in labels}
    control = read(BASE/args.control/'summary.json')
    chosen = read(BASE/args.candidate/'summary.json')
    assert len(control['rows']) == len(chosen['rows']) == 17
    assert {r['game_id'] for r in control['rows']} == {r['game_id'] for r in chosen['rows']}
    assert chosen['seed'] == control['seed']
    assert chosen['settings']['seed_derivation'] == control['settings']['seed_derivation']
    assert all(row['complete_match'] for row in chosen['rows'])
    output = compare(labels,args.control)
    comparison = next(x for x in output['experiments'] if x['label'] == args.candidate)
    rows = comparison['rows']
    ref_rows = [r for r in rows if r['reference'] is not None]
    assert len(ref_rows) == 9
    equal_heads = all(r['score'][:2] == r['reference'][:2] for r in ref_rows)
    mine, target = sum(r['score'][2] for r in ref_rows), sum(r['reference'][2] for r in ref_rows)
    options = chosen['settings']['planner']['search']
    features = []
    if options.get('native_search'):
        features.append('- Vòng regret repair của ALNS chạy bằng C++17; seed và quy tắc chọn tuyến giữ nguyên trong đối chứng ngôn ngữ.')
    if options.get('refuel_points'):
        features.append(f"- Điểm hẹn nạp nhiên liệu được mở rộng bằng các ô trên đường tiếp cận và tối đa {options['refuel_points']} điểm ăn gần.")
    if options.get('beam_all_refuel_prefixes'):
        features.append('- Beam thử các đuôi tuyến sau nhiều lần nạp đã quan sát, rồi kiểm tra lại cả đội.')
    if options.get('patrol_local_iterations'):
        features.append(f"- Thêm {options['patrol_local_iterations']} lượt sửa tuyến từng patrol bằng ruin/repair và 2-opt, dưới lịch tanker cố định.")
    repeat_note = 'Chưa có lượt lặp độc lập cho cấu hình được chọn.'
    repeat_timing = ''
    if args.repeat:
        repeated = read(BASE/args.repeat/'summary.json')
        assert chosen['settings']['planner'] == repeated['settings']['planner'] and chosen['seed'] == repeated['seed']
        hashes = {r['game_id']:r['semantic_sha256'] for r in chosen['rows']}
        assert all(hashes[r['game_id']] == r['semantic_sha256'] for r in repeated['rows'])
        repeat_note = f"Lượt `{args.repeat}` tìm kiếm lại độc lập {len(repeated['rows'])} trận; toàn bộ hash quan sát/hành động/kết quả khớp với lượt chính trên các ID đó."
        repeat_days = [day for row in repeated['rows'] for day in read(ROOT/row['run']/'result.json')['rows']]
        repeat_times = [day['runtime']['planning_seconds']+day['runtime']['validation_seconds'] for day in repeat_days]
        repeat_timing = (f"Lượt lặp chạy riêng: {len(repeat_days)} ngày, planning + validation trung bình "
                         f"{sum(repeat_times)/len(repeat_times):.3f}s, lớn nhất {max(repeat_times):.3f}s; "
                         f"{sum(len(row['budget_overruns']) for row in repeated['rows'])} ngày vượt ngân sách đã trừ đệm 3 giây.")
    timings = [read(ROOT/r['run']/'result.json')['rows'] for r in rows]
    times = [d['runtime']['planning_seconds']+d['runtime']['validation_seconds'] for group in timings for d in group]
    audit_result = results[args.candidate]
    lines = ['# Thử nghiệm cải tiến sau portfolio-v3 — 10/11/2026', '',
             f"Cấu hình được chọn để đánh giá đầy đủ: `{args.candidate}`; seed {chosen['seed']}, một cấu hình chung cho cả 17 ID. Reference mới nhất là bảng ảnh người dùng cung cấp ngày 10/11, chín ID Practice.", '',
             f"So Reference: **{outcomes(comparison['versus_reference'])}**. So v3 chạy lại cùng quy tắc seed: **{outcomes(comparison['versus_control'])}**.", '',
             f"Tổng phần trên chín ID: **{mine} so {target}**, chênh {mine-target:+d} ({100*(mine-target)/target:+.3f}%). Hai thành phần loại bằng Reference trên mọi ID: **{'có' if equal_heads else 'không'}**. Q01/Q02 trùng cấu hình, không phải hai bản đồ độc lập.", '',
             '## Các thay đổi được giữ trong cấu hình', '', *features, '',
             '| Bài Practice | V3 chạy lại | Bản thử | Reference mới | Chênh phần |',
             '|---|---|---|---|---:|']
    triple = lambda x: '('+','.join(map(str,x))+')'
    for r in ref_rows:
        lines.append(f"| {r['question']} | {triple(r['control'])} | {triple(r['score'])} | {triple(r['reference'])} | {r['score'][2]-r['reference'][2]:+d} |")
    lines += ['', '## Mock Test — kiểm tra regression', '',
              '| Bài | V3 chạy lại | Bản thử | Chênh phần |','|---|---|---|---:|']
    for r in rows:
        if r['group'] == 'mock_test':
            lines.append(f"| {r['question']} | {triple(r['control'])} | {triple(r['score'])} | {r['score'][2]-r['control'][2]:+d} |")
    regressions = [r for r in rows if r['vs_control'] == 'loss']
    remaining = [r for r in ref_rows if r['vs_reference'] == 'loss']
    lines += ['', 'Điểm còn yếu: '+', '.join(f"{r['group']}/{r['question']} thua Reference {r['reference'][2]-r['score'][2]} phần" for r in remaining)+'.', '',
              'Các regression so v3: '+', '.join(f"{r['group']}/{r['question']} {r['score'][2]-r['control'][2]:+d} phần" for r in regressions)+'.']
    lines += ['', '## Các thử nghiệm đã ghi nhận', '',
              'Các hàng sàng lọc là trận closed-loop đầy đủ nhưng chỉ trên tập ca được ghi. Không ghép điểm tốt nhất từng ID thành kết quả của một solver.', '',
              '| Lượt | Trận hoàn chỉnh | So v3 trên cùng ID | So Reference trên ID có dữ liệu |',
              '|---|---:|---|---|']
    for experiment in output['experiments']:
        lines.append(f"| {experiment['label']} | {len(experiment['rows'])} | {outcomes(experiment['versus_control'])} | {outcomes(experiment['versus_reference'])} |")
    lines += ['', '## Kiểm chứng và thời gian', '',
              f"Đã phát lại độc lập {audit_result['matches_verified']} trận/{audit_result['days_replayed']} ngày của bản được chọn bằng simulator trong snapshot coordinated-v2. Kiểm tra đủ điểm, xe/nhiên liệu, tồn kho, traffic, nguồn và fixture.", '',
              f"Planning + validation trung bình {sum(times)/len(times):.3f}s/ngày, lớn nhất {max(times):.3f}s. Có {audit_result['budget_overruns']} ngày vượt ngân sách đã trừ khoảng đệm 3 giây. Thời gian này chưa gồm API.", '',
              repeat_note, '', repeat_timing, '',
              'Sàng lọc chạy đồng thời trên các lõi vật lý khác nhau; thời gian sàng lọc chỉ phục vụ khám phá. Đọc điều kiện chạy của lượt cuối để phân biệt với đo đơn tiến trình. Work/seed cố định, không âm thầm đổi điểm theo wall clock.', '',
              'Reference không có replay, cấu hình, số seed hoặc ngân sách CPU; chỉ kết luận so điểm với bảng đã cung cấp. Đây là bộ phát triển đã dùng, không chứng minh tổng quát hóa trên bản đồ chưa thấy.', '',
              '## Bài học từ thử nghiệm', '',
              '- Cả 17 fixture có tồn kho đủ cho mọi patrol ghé một lần/điểm. Giới hạn tồn kho không gây tranh chấp trên bộ này; phép ghép lại tuyến sau Beam hòa v3 ở cả năm ca sàng lọc.',
              '- Oracle Pareto sửa được lỗi báo không khả thi ở truy vấn trung gian, nhưng biến thể chỉ thay oracle không tăng điểm trên bốn Practice đã sàng lọc và làm Mock Q18 giảm sáu phần.',
              '- Tăng ngân sách tìm kiếm và thay heuristic trạng thái cuối ngày có thể làm mất loại hoặc vượt thời gian. Chỉ giữ phương án thắng trong ngày chưa bảo đảm điểm cả trận tăng.',
              '- C++ được đo riêng ở cùng state/seed/số vòng. Mức tăng điểm của cấu hình mới đến từ thay đổi thuật toán, được báo tách khỏi mức tăng tốc backend.',
              '- Chưa đổi cách chọn vai trò xe, chưa thử đối thủ tạo traffic và chưa thêm cơ chế ngắt planner theo deadline trong đợt này.', '',
              '## Tệp và tái lập', '',
              f"- Nguồn/config/lệnh tái lập: `artifacts/research-next/{args.candidate}/`.",
              '- Bảng điểm, nguồn của từng lượt: `artifacts/research-next/comparison.json`.',
              '- Audit từng lượt: `artifacts/research-next/LABEL/audit.json`.',
              '- Reference khóa theo mỗi lượt: `reference.json`; ảnh gốc: `refer/benchmark-by-id-20261110.png`.',
              '- Mã phân tích: `experiments/legacy/audit_next.py`, `experiments/legacy/report_next.py`.', '']
    lines += ['- Cấu hình CLI mới: `configs/portfolio-next-native.json`; cấu hình chỉ tăng tốc v3: `configs/archive/portfolio-v3-native.json`.',
              '- Đo ngôn ngữ và kiểm chứng giữ nguyên policy: `docs/history/NATIVE_SEARCH_OPTIMIZATION.md`.', '']
    (ROOT/'docs/history/RESEARCH_NEXT_RESULTS.md').write_text('\n'.join(lines))
    output['selected'] = args.candidate
    output['repeat'] = args.repeat
    (BASE/'comparison.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n')
    print('wrote docs/history/RESEARCH_NEXT_RESULTS.md')


if __name__ == '__main__':
    main()

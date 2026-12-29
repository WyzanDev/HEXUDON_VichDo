"""Write the verified stage-two score tables and preserve all regressions."""
from collections import Counter
import json
from pathlib import Path
import statistics

from audit_next import audit
from report_stage2 import main as refresh_comparison

ROOT=Path(__file__).resolve().parents[2];BASE=ROOT/'artifacts/research-next';OUT=ROOT/'artifacts/research-stage2'


def read(path):return json.loads(path.read_text())
def score(x):return '('+','.join(map(str,x))+')'


def main():
    label='r12-sa-forecast-all';summary=read(BASE/label/'summary.json');proof=audit(label)
    assert summary['complete_suite'] and len(summary['rows'])==16 and proof['days_replayed']==154
    assert not proof['budget_overruns']
    assert len({r['sha256'] for r in summary['rows']})==16
    assert not any(r['group']=='practice' and r['question']=='Q02' for r in summary['rows'])
    baseline={r['game_id']:r for r in read(BASE/'r6-native-local16-meetings-all/summary.json')['rows']}
    practice=[r for r in summary['rows'] if r['group']=='practice'];mock=[r for r in summary['rows'] if r['group']=='mock_test']
    assert len(practice)==len(mock)==8
    assert all(r['score']>r['reference_best'] and r['score'][:2]==r['reference_best'][:2] for r in practice)
    historical=read(OUT/'old-mock-best.json')['rows']
    repeat=read(BASE/'r12-sa-forecast-screen/summary.json');index={r['game_id']:r for r in summary['rows']}
    assert all(r['semantic_sha256']==index[r['game_id']]['semantic_sha256'] for r in repeat['rows'])
    parity=read(OUT/'current-source-equivalence.json');assert len(parity['checks'])==4 and all(r['actions_match'] for r in parity['checks'])
    component_proofs=[]
    for component in read(BASE/label/'component_runs.json'):
        verified=audit(component['label']);component_proofs.append({'label':component['label'],'matches':verified['matches_verified'],'days':verified['days_replayed']})
    (OUT/'component-audits.json').write_text(json.dumps(component_proofs,indent=2)+'\n')
    times=[]
    for r in summary['rows']:
        d=read(ROOT/r['run']/'result.json');times.extend(x['runtime']['planning_seconds']+x['runtime']['validation_seconds'] for x in d['rows'])
    mock_outcome=Counter('win' if r['score']>baseline[r['game_id']]['score'] else 'tie' if r['score']==baseline[r['game_id']]['score'] else 'loss' for r in mock)
    historical_outcome=Counter('win' if r['score']>historical[r['question']]['score'] else 'tie' if r['score']==historical[r['question']]['score'] else 'loss' for r in mock)
    refresh_comparison();experiments=read(OUT/'comparison.json')['experiments']
    report=dict(selected=label,seed=summary['seed'],practice_wins=8,practice_tests=8,mock_vs_previous_common=dict(mock_outcome),
        mock_vs_historical_best=dict(historical_outcome),matches=16,days=154,planning_validation_mean=statistics.mean(times),
        planning_validation_max=max(times),budget_overruns=0,reference_parts=sum(r['reference_best'][2] for r in practice),
        selected_practice_parts=sum(r['score'][2] for r in practice),repeat_matches=len(repeat['rows']),repeat_days=30,
        current_source_states_verified=4,completed_experiment_matches=sum(r['completed_matches'] for r in experiments),
        config='configs/portfolio-stage2.json',source_snapshot=str((BASE/label/'source').relative_to(ROOT)))
    (OUT/'final.json').write_text(json.dumps(report,indent=2)+'\n')
    lines=['# Thử nghiệm thuật toán và đối chiếu cuối — 10/11/2026','',
        '**Một cấu hình chung đạt 8/8 bài Practice vượt Reference mới.** Q02 trùng Q01 nên không chạy lại. Đã chạy đủ 16 bài khác nhau/154 ngày, chỉ offline, không gọi API hay nộp server.','',
        f"Cấu hình: `configs/portfolio-stage2.json`; seed `{summary['seed']}`; snapshot `{label}`. So Mock với cấu hình chung cũ: **5 thắng, 2 hòa, 1 thua**. Đây không phải kết quả thắng mọi mốc lịch sử ở Mock.",'',
        '## Practice: so Reference theo đúng ID','',
        '| Bài | Cấu hình chung cũ | Bản mới | Reference mới | Chênh phần so Reference |',
        '|---|---|---|---|---:|']
    for r in practice:lines.append(f"| {r['question']} | {score(baseline[r['game_id']]['score'])} | {score(r['score'])} | {score(r['reference_best'])} | {r['score'][2]-r['reference_best'][2]:+d} |")
    lines+=['',f"Hai tiêu chí loại bằng Reference ở cả tám bài. Tổng phần: **{report['selected_practice_parts']} so {report['reference_parts']}**, hơn **{report['selected_practice_parts']-report['reference_parts']} phần**. Q08 chỉ hơn một phần; đây là kết quả ở seed/cấu hình đã khai báo, không phải bảo đảm thắng trên mọi seed hay traffic đối thủ.",'',
        'So cấu hình chung cũ trên Practice: ba bài tăng phần, năm bài giảm; tổng tăng bốn phần. Tiêu chí lựa chọn chính của đợt này là vượt Reference ở mọi bài có đối chứng, nên không che việc tổng lợi ích phần khá nhỏ và có các regression so bản cũ.','',
        '## Mock: so kết quả cũ đã lưu','',
        'Mốc chung cũ là `r6-native-local16-meetings-all` trước khi bắt đầu đợt này. Cột lịch sử là bộ điểm trọn trận tốt nhất từng ghi nhận trước đợt thử nghiệm, có nguồn và đã phát lại; đó là best-of nhiều biến thể, không phải một solver chung.','',
        '| Bài | Cấu hình chung cũ | Tốt nhất lịch sử cũ | Bản mới | Chênh phần so cấu hình cũ |',
        '|---|---|---|---|---:|']
    for r in mock:lines.append(f"| {r['question']} | {score(baseline[r['game_id']]['score'])} | {score(historical[r['question']]['score'])} | {score(r['score'])} | {r['score'][2]-baseline[r['game_id']]['score'][2]:+d} |")
    lines+=['','Mock tăng tổng 17 phần so cấu hình chung cũ. **Q06 giảm năm phần**; Q05/Q11 hòa. So best-of lịch sử: 3 thắng/1 hòa/4 thua, nên chưa thể nói bản mới tốt hơn mọi phương án cũ trên Mock.','',
        '## Đã thử những hướng nào','',
        '| Hướng / đối chứng | Phạm vi | Kết quả đáng chú ý |',
        '|---|---|---|',
        '| Tăng width Beam lên 4096, giữ 24 tuyến | 4 trận | Q07 847 vượt Reference; Q03 chỉ 649, không giữ. |',
        '| Tăng local lên 64 lượt | 4 trận | Q07 840; không khắc phục bài còn thua. |',
        '| Tăng restart lên 3 | 4 trận; thêm 2 trận hoàn chỉnh ở đợt full dừng sớm | Q07 850, Q18 305; Q01 chỉ 199 loại-ngày nên loại cấu hình này. |',
        '| ALNS simulated annealing + trọng số giảm ảnh hưởng lịch sử + mức phá thích ứng | 4 trận | Q07 859; Q10 708 hòa Reference, chưa đạt mục tiêu thắng tất cả. |',
        '| DP Select chọn dãy con và đổi thứ tự | Q07 đầy đủ | 843, tăng ba phần so mốc cũ nhưng vẫn thua Reference. |',
        '| Beam có dự báo bốn cạnh và quota điểm cuối | 4 trận; thêm 2 trận hoàn chỉnh ở đợt full dừng sớm | Q03 668, Q07 847, Q10 713; Q01 mất một loại-ngày. |',
        '| Rollout mạnh hơn, xét vị trí+nhiên liệu | Q01/Q07/Q18 | Q01 617; Q07 846 hòa; Q18 299. Chưa giữ. |',
        '| Tanker ở vị trí trung tâm / Agent cuối / không tanker | Mỗi chính sách một trận Q07 | 842 / 848 / (15,52,321). Không tanker mất nhiều loại-ngày. |',
        '| Sinh tuyến có nhiều lần nạp mới trên lịch tanker cố định | Mock Q18 | 301 so mốc chung 300; không có ứng viên native bị simulator loại. Chưa thử sửa chung lịch tanker. |',
        '| ALNS mới kết hợp Beam dự báo | 3 trận sàng lọc + đủ 16 trận | Cấu hình được chọn: 8/8 Reference; Mock 5 thắng/2 hòa/1 thua so mốc chung cũ. |',
        '| Giữ thêm ALNS/Beam legacy trong portfolio | 5 trận | Q07 842, Q08 694 hòa; Q18 303, Q11 322. Không chọn vì chưa thắng mọi Reference. |','',
        'Tổng cộng 13 cấu hình/chính sách gồm các đối chứng ngân sách và vai trò; bảng máy đọc được giữ mọi lượt đầy đủ/chưa đủ. Không ghép best-of theo ID thành kết quả một solver. Các thử nghiệm riêng có phạm vi khác nhau, nên bảng này không phải phân tích nhân quả đầy đủ của từng thành phần.','',
        '## Kiểm chứng, thời gian và giới hạn','',
        '- Audit độc lập 16 trận/154 ngày bằng simulator trong snapshot coordinated-v2: điểm, xe/nhiên liệu, tồn kho, traffic và hash diễn tiến khớp; source/config/fixture được khóa và kiểm tra.',
        '- Ba trận Q01/Q07/Q10 được tìm kiếm lại ở tiến trình riêng trong đợt full: hash quan sát/hành động/kết quả khớp toàn bộ 30 ngày với lượt sàng lọc.',
        '- Mã hiện tại với config giao lại khớp hành động snapshot trên bốn trạng thái biên Q01/Q08/Q03/Mock Q06. Full test suite: 109 test pass.',
        f"- Planning + validation: trung bình **{statistics.mean(times):.3f}s/ngày**, lớn nhất **{max(times):.3f}s**, 0 ngày vượt ngân sách đã trừ đệm ba giây. Không tính API. Fixture độc lập chạy trên ba lõi vật lý; các lượt sàng lọc khác có thể chạy trên lõi còn lại.",
        '- Reference chỉ có bảng điểm, không có replay/cấu hình/máy/CPU tương ứng. Bộ 16 bài là tập phát triển đã được dùng để chọn cấu hình; chưa chứng minh tổng quát hóa. Không có model được huấn luyện trong cấu hình được chọn.','',
        '## Dữ liệu và tái lập','',
        '- [Cấu hình](../configs/portfolio-stage2.json)',
        '- [Kết quả cuối và số đo](../artifacts/research-stage2/final.json)',
        '- [Mọi phép thử](../artifacts/research-stage2/comparison.json)',
        '- [Audit đầy đủ](../artifacts/research-next/r12-sa-forecast-all/audit.json)',
        '- [Nguồn của mốc Mock lịch sử](../artifacts/research-stage2/old-mock-best.json)',
        '- [Chi tiết phương pháp](RESEARCH_STAGE2_METHODS.md)','',
        '```bash',
        'PYTHONHASHSEED=0 .venv/bin/python artifacts/research-next/r12-sa-forecast-all/evaluate.py \\',
        '  --label stage2-repeat --all --unique-fixtures --seed 20261108 \\',
        '  --search artifacts/research-next/r12-sa-forecast-all/search.json',
        '```','',
        'Dùng label mới nếu đã tồn tại. Lệnh chạy từ snapshot đã khóa và chỉ offline. CLI hiện tại có thể dùng `configs/portfolio-stage2.json`; chuẩn bị kernel bằng lệnh `prepare` trước khi tính giờ.']
    (ROOT/'docs/history/RESEARCH_STAGE2_RESULTS.md').write_text('\n'.join(lines)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()

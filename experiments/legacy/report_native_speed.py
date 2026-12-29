"""Verify paired native-search timing and full-match policy equivalence."""
import hashlib,json,statistics
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
BASE=ROOT/'artifacts/research-next'


def read(p):return json.loads(p.read_text())


def main():
    rows=[]
    for label,title in [('mock06','Mock Q06, ngày 6'),('mock05','Mock Q05, ngày 2'),
                        ('practice01','Practice Q01, ngày 0'),('practice10','Practice Q10, ngày 3')]:
        python=read(BASE/'paired-native'/f'{label}-python.json')
        native=read(BASE/'paired-native'/f'{label}-native.json')
        assert python['run']==native['run'] and python['day']==native['day'] and python['seed']==native['seed']
        psearch,nsearch=dict(python['search']),dict(native['search'])
        assert not psearch.pop('native_search') and nsearch.pop('native_search')
        assert psearch==nsearch
        assert len(python['results'])==len(native['results'])==2
        hashes={r['actions_sha256'] for d in (python,native) for r in d['results']}
        assert len(hashes)==1 and all(r['same_actions_as_saved'] for d in (python,native) for r in d['results'])
        scores={tuple(r['score']) for d in (python,native) for r in d['results']};assert len(scores)==1
        ptime=statistics.median(r['wall_seconds'] for r in python['results'])
        ntime=statistics.median(r['wall_seconds'] for r in native['results'])
        rows.append(dict(case=title,python_seconds=ptime,native_seconds=ntime,speedup=ptime/ntime,
                         reduction_percent=100*(1-ntime/ptime),same_actions=True,score=list(next(iter(scores))),
                         evidence=[f'paired-native/{label}-python.json',f'paired-native/{label}-native.json']))
    python=read(BASE/'control-v3-configseed/summary.json')
    native=read(BASE/'r6-native-control-all/summary.json')
    assert len(python['rows'])==len(native['rows'])==17
    hashes={r['game_id']:r['semantic_sha256'] for r in python['rows']}
    assert all(r['semantic_sha256']==hashes[r['game_id']] for r in native['rows'])
    report=dict(method='Two repeats per mode/state, serial with identical affinity, fixed policy and no profiler; compilation excluded',
                cases=rows,native_control_matches=17,native_control_days=164,all_control_trajectories_identical=True,
                compilation_flags='-std=c++17 -O3 -DNDEBUG -ffp-contract=off -fPIC -shared',
                limitations=['Timing cases are selected representative states, not a claim of uniform speedup on all days.',
                             'Full-suite search batches ran on separate physical cores; use isolated paired measurements for speedup.'])
    (BASE/'native-speed-comparison.json').write_text(json.dumps(report,indent=2)+'\n')
    p=ROOT/'docs/history/NATIVE_SEARCH_OPTIMIZATION.md';text=p.read_text();marker='## Kết quả đo cặp cuối'
    if marker in text:text=text[:text.index(marker)]
    text+='\n'+marker+'\n\nHai lần đo mỗi chế độ/trạng thái, lấy median; các phép đo chạy nối tiếp sau khi các job so sánh cả trận đã kết thúc. Compilation không tính trong planner.\n\n'
    text+='| Trạng thái | Python | C++ | Tăng tốc | Hành động |\n|---|---:|---:|---:|---|\n'
    for r in rows:text+=f"| {r['case']} | {r['python_seconds']:.3f}s | {r['native_seconds']:.3f}s | {r['speedup']:.2f}× | Khớp |\n"
    text+='\nĐã tìm kiếm lại 17/17 trận, 164 ngày bằng backend C++; toàn bộ hash quan sát/hành động/kết quả khớp bản Python đối chứng, gồm Q01/Q02 có cấu hình giống nhau. Đây là bằng chứng giữ nguyên chất lượng ở cùng seed/work, tách khỏi những thay đổi thuật toán khác.\n\n'
    text+='Các hệ số ở bảng chỉ áp dụng cho những trạng thái đã đo. Dữ liệu/lệnh tái lập: `artifacts/research-next/native-speed-comparison.json`, `artifacts/research-next/run-paired-native-benchmark.sh`.\n'
    p.write_text(text)
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()

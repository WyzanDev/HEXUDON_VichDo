# Tối đa điểm Practice offline — cột orienteering chính xác và vòng lặp tối ưu

Cập nhật 13/11/2026. Mục tiêu là tăng tổng số phần trên 8 bản đồ Practice khác nhau cao nhất có thể, trong khi mọi phương án vẫn hợp lệ theo luật đề. Q01/Q02 trùng byte nên tính một lần. Toàn bộ chạy offline, không nộp server.

## Kết quả

Tổng tăng từ **6.039 lên 6.089 phần (+50)**, và cả 8 bản đồ đều tăng. Hai tiêu chí về loại giữ ở mức tối đa trên mọi bài. [Hồ sơ kiểm chứng](../../artifacts/goal3/summary.json) · [Bảng mọi phương án](../../artifacts/goal3/leaderboard.json)

| Bài | Trước | Sau | Tăng | Phương án |
|---|---:|---:|---:|---|
| Q01/Q02 | 655 | **665** | +10 | [loop14-rollout-exact/q01](../../artifacts/goal3/loop14-rollout-exact/q01.json) |
| Q03 | 735 | **741** | +6 | [loop10-rollout-exact/q03](../../artifacts/goal3/loop10-rollout-exact/q03.json) |
| Q04 | 678 | **683** | +5 | [loop12-rollout-exact/q04](../../artifacts/goal3/loop12-rollout-exact/q04.json) |
| Q06 | 815 | **822** | +7 | [loop6-patrol/q06](../../artifacts/goal3/loop6-patrol/q06.json) |
| Q07 | 892 | **896** | +4 | [loop12-rollout-exact/q07](../../artifacts/goal3/loop12-rollout-exact/q07.json) |
| Q08 | 743 | **750** | +7 | [loop11-rollout-exact/q08](../../artifacts/goal3/loop11-rollout-exact/q08.json) |
| Q09 | 767 | **772** | +5 | [loop11-rollout-exact/q09](../../artifacts/goal3/loop11-rollout-exact/q09.json) |
| Q10 | 754 | **760** | +6 | [loop3-patrol/q10](../../artifacts/goal3/loop3-patrol/q10.json) |
| **Tổng** | **6.039** | **6.089** | **+50** | |

Mọi phương án được [audit.py](../../experiments/goal3/audit.py) phát lại độc lập từ ngày đầu bằng simulator đã khóa của coordinated-v2. Bước này kiểm tra mã băm fixture, hành động, nhiên liệu, giao thông và điểm của đủ 10 ngày. Phương án Q01 cũng được phát lại trên fixture Q02 và đạt cùng `(20, 200, 665)`.

## Phương pháp

**Cột orienteering chính xác** ([exactcols.py](../../experiments/goal3/exactcols.py), [orienteer_paths.cpp](../../experiments/goal3/native/orienteer_paths.cpp)):
- Tồn kho mọi quán ≥ số patrol, nên mỗi patrol là một bài orienteering độc lập ([phân tích](RESEARCH_PLUS100_PER_MAP.md)).
- Với ngày ≤ 140 (hoặc 150) bước, mỗi patrol nhận thêm tuyến tốt nhất cho **từng quán kết thúc**. Các tuyến này tìm bằng branch-and-bound có cận knapsack trên metric thời gian của đường ngày đó.
- `slack` cho phép giữ các nhánh kém tối ưu toàn cục tối đa `slack` phần, để có tuyến cho nhiều điểm bàn giao hơn.
- Các cột này được nạp vào `candidate_states` của beam xuyên ngày ([rollout_exact.py](../../experiments/goal3/rollout_exact.py), bản của `practice_rollout.py`). Beam vì thế có sẵn biên Pareto giữa số phần hôm nay và vị trí bàn giao cho ngày mai.
- Mọi tổ hợp vẫn qua lịch tanker và simulator như trước.

**Vòng lặp** ([optimize_round.py](../../experiments/goal3/optimize_round.py), [loop.sh](../../experiments/goal3/loop.sh), [loop2.sh](../../experiments/goal3/loop2.sh)):
- Mỗi vòng lấy tối đa 3 phương án tốt nhất và khác nhau của mỗi bản đồ làm elite.
- Chạy một công cụ với seed mới, song song 8 bản đồ, rồi phát lại kiểm chứng và cập nhật bảng.
- Luân phiên giữa rollout có cột chính xác, rollout thường, `practice_patrol_beam` và `practice_window --handoff`.
- Dừng khi ba vòng liên tiếp không tăng.

## Tiến trình

| Vòng | Công cụ | Tổng sau vòng | Tăng |
|---|---|---:|---:|
| A | rollout | 6.044 | +5 |
| B | rollout + cột chính xác | 6.050 | +6 |
| C | patrol beam | 6.053 | +3 |
| 1 | rollout + cột chính xác | 6.057 | +4 |
| 2 | window, đổi điểm bàn giao | 6.058 | +1 |
| 3 | patrol beam | 6.059 | +1 |
| 4 | rollout + cột chính xác | 6.070 | +11 |
| 5 | rollout | 6.070 | 0 |
| 6 | patrol beam | 6.071 | +1 |
| 7 | window | 6.071 | 0 |
| 8 | rollout + cột chính xác | 6.074 | +3 |
| 9 | patrol beam | 6.074 | 0 |
| 10 | rollout + cột chính xác | 6.078 | +4 |
| 11 | cột chính xác, slack 2, ngày ≤ 150 | 6.080 | +2 |
| 12 | cột chính xác, slack 1 | 6.082 | +2 |
| 13 | patrol beam | 6.082 | 0 |
| 14 | cột chính xác, slack 2 | 6.089 | +7 |
| 15–17 | cột chính xác và patrol beam | 6.089 | 0 |

Rollout có cột chính xác đóng góp **39/50 phần**. Phần còn lại: rollout thường +5, patrol beam +5, window +1. Toàn bộ đợt tốn khoảng 7 giờ trên 8 lõi.

## Đợt thử sau 6.089: chẩn đoán, ủ nhiệt và hàm giá trị ADP

**Chẩn đoán.** [long_day_gap.py](../../experiments/goal3/long_day_gap.py) so số phần mỗi patrol thực thu với tuyến orienteering tốt nhất xuất phát từ cùng vị trí, trên cùng tình trạng đường, cho mọi ngày. Tổng chênh của cả trận:

| Bài | Q01 | Q03 | Q04 | Q06 | Q07 | Q08 | Q09 | Q10 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Chênh (phần) | 3 | 8 | 11 | 4 | −3 | 6 | 8 | 0 |

Giá trị âm nghĩa là tuyến của phương án tốt hơn tuyến mà bộ giải giới hạn node tìm được. Kết luận:
- Với trạng thái đầu ngày và tình trạng đường của chính nó, phương án đã gần tối ưu ở mọi ngày, kể cả ngày dài. Nhiên liệu và tanker gần như không làm mất phần.
- Muốn tăng nữa thì phải đổi quỹ đạo tắc đường và vị trí bàn giao qua nhiều ngày.
- [long_day_bounds.py](../../experiments/goal3/long_day_bounds.py) cho thấy tắc đường kéo dài tuyến qua mọi quán từ 204–256 bước khi đường thông lên 250–340 bước với đường của phương án.

**Ủ nhiệt LNS trên phần đuôi trận** ([anneal.py](../../experiments/goal3/anneal.py), [traj3.py](../../experiments/goal3/traj3.py)):
- Mỗi bước dựng lại phần trận từ một ngày ngẫu nhiên, bằng beam có cột chính xác, không giữ quỹ đạo cũ, với phí "cho đường nghỉ" ngẫu nhiên.
- Chấp nhận theo Metropolis; đối chứng T=0 so với T=3, 75 phút mỗi chuỗi, trên Q03, Q08, Q09, Q10. Tham khảo [parallel tempering](https://arxiv.org/pdf/physics/0508111) và [PALNS](https://backend.orbit.dtu.dk/ws/portalfiles/portal/4129408/PALNS.pdf).
- Kết quả: 33–48 bước mỗi chuỗi, **không chuỗi nào vượt điểm xuất phát**. Phương án dựng lại thường kém 3–40 phần. Chuỗi T=3 có lùi sang lưu vực khác (Q10 xuống 751, Q08 xuống 745) nhưng không tìm được đường lên.

**Rollout với hàm giá trị ADP** ([rollout_adp.py](../../experiments/goal3/rollout_adp.py)):
- Ứng viên được xếp theo điểm sau ngày phát thử cộng với tổng giá trị orienteering của các patrol cho ngày kế tiếp nữa. Giá trị này tính từ vị trí và tình trạng đường thật sinh ra từ giao thông hai ngày trước.
- Ý tưởng theo hướng xấp xỉ quy hoạch động cho bài toán giao thông theo ngày ([dynamic pricing ADP](https://cistup.iisc.ac.in/tarun/papers/2016_Dynamic_Pricing.pdf)).
- A/B với rollout có cột chính xác: cùng elite, seed và ngân sách, chạy đồng thời trên 8 bài ([ab_test.py](../../experiments/goal3/ab_test.py)). **Cả hai giữ nguyên 6.089 trên mọi bài.**

**Ngân sách đường, "không tắc theo thiết kế"** ([traj4.py](../../experiments/goal3/traj4.py) `--budget`):
- Mỗi ô đường chỉ được dùng `ceil(busy) − 1` lượt trong cửa sổ hai ngày, áp cho sinh tuyến, ghép tuyến cả đội và tanker. Phiên bản lọc cứng chỉ giữ phương án ngày vượt ít nhất.
- Q10, chạy từ đầu, cùng seed và tham số (beam rộng 3, 60 vòng ILS, 8 tổ hợp): chế độ thường đạt **707**; ngân sách phạt mềm **667**; lọc cứng **671** và mất tiêu chí loại (146/150).
- Ngân sách vẫn không giữ được: sau ngày 0 vẫn có 31 ô đông và 35 ô tắc. Bốn patrol và tanker xuất phát gần nhau nên mọi tổ hợp tuyến đều phải chia chung các ô đường. Cấm dùng chung lại làm tuyến chậm hơn phần tắc tiết kiệm được.

Cả ba hướng đều không thoát được lưu vực hiện tại. Điều này khớp với nhận xét rằng động học "phản ứng tốt nhất" trong định tuyến tối ưu hệ thống chỉ hội tụ về trạng thái tối ưu cục bộ ([dynamic system optimal, atomic users](https://par.nsf.gov/servlets/purl/10537406)).

## Giới hạn

- Ba vòng cuối không tăng, nên với họ thuật toán này điểm đã gần hội tụ.
- Theo [cận trên](RESEARCH_PLUS100_PER_MAP.md), phần còn lại lớn nhất nằm ở tắc đường do đội tự gây ra. Muốn khai thác phải có bộ lập kế hoạch khác, lập lịch nghỉ cho các trục đường.
- Đây là tối ưu ngoại tuyến trên bản đồ đã biết, mỗi lượt mất hàng trăm giây. Khi thi trong ngân sách 30/45 giây mỗi ngày thì dùng cấu hình `portfolio-stage3-adaptive`.
- Các phương án mới chưa được nộp lên server Practice.

## Tái lập

```bash
g++ -O3 -march=native -std=c++17 -o experiments/goal3/native/orienteer_paths experiments/goal3/native/orienteer_paths.cpp
EXACT_SLACK=2 EXACT_MAX_STEPS=150 .venv/bin/python experiments/goal3/optimize_round.py my-round rollout-exact \
  --seed 20263400 --elites 3 -- --width 12 --probes 24 --iterations 150 --combinations 16 --directed-traffic 2 --toll 5
.venv/bin/python experiments/goal3/audit.py
```

Từng phương án lưu tham số, seed, phương án khởi tạo, SHA-256 mã nguồn và mã băm replay để chạy lại đúng cấu hình.

# Cột orienteering chính xác trong solver thi

Cập nhật 13/11/2026. Đợt này đưa phát hiện từ tối ưu offline vào solver chạy trong ngân sách thi 30/45 giây mỗi ngày. Từ 13/11/2026 đây là **cấu hình mặc định** ([config.json](../config.json), cùng tham số với [portfolio-stage3-exact-unguarded.json](../configs/portfolio-stage3-exact-unguarded.json)); baseline cũ lưu ở [configs/baseline.json](../configs/baseline.json). [portfolio-stage3-exact.json](../configs/archive/portfolio-stage3-exact.json) là bản giữ chốt chặn của Adaptive. Cả hai chỉ khác [Adaptive](../configs/archive/portfolio-stage3-adaptive.json) ở 5 tham số `exact_route_*`. Mặc định bước mới tắt, nên các cấu hình cũ chạy như trước.

## Vì sao

- Tồn kho mọi quán trên 16 bản đồ đều ≥ số patrol, nên các patrol không tranh tồn kho. Số phần trong ngày bị chặn bởi tổng các bài orienteering một xe độc lập.
- Đo trên lượt Adaptive đủ 16 bản đồ ([live_gap.py](../experiments/goal4/live_gap.py)): ở các ngày ≤ 140 bước, solver thu ít hơn tổng tuyến orienteering tốt nhất (xuất phát từ chính trạng thái của nó) khoảng **231 phần**. Hụt nhiều nhất ở Practice Q01 26, Practice Q03 26, Mock Q03 29, Mock Q06 20. Đây là cận chưa tính nhiên liệu và tanker.

## Thuật toán

[hexudon/cover/exact_routes.py](../hexudon/cover/exact_routes.py), lõi C++ [orienteer_paths.cpp](../hexudon/native/src/orienteer_paths.cpp).

1. Với mỗi patrol, branch-and-bound C++ tìm tuyến nhiều quán nhất trên metric thời gian của đường ngày đó, cộng tuyến tốt nhất kết thúc tại từng quán.
   - Cận knapsack: mỗi quán chưa ghé tốn ít nhất cạnh vào rẻ nhất.
   - Khi có ngân sách nhiên liệu, cận áp cho cả thời gian lẫn nhiên liệu.
   - Mỗi patrol giải hai lần, song song: không ràng buộc, và chỉ dùng nhiên liệu hiện có (không cần nạp giữa ngày).
   - **Ràng buộc phủ loại:** tuyến phải ghé ít nhất một quán của mỗi loại mà chỉ patrol đó lấy trong phương án hiện tại.
2. Thử thay tuyến từng patrol theo thứ tự mức hụt, lập lại lịch tanker bằng `TankerScheduler` (C++), rồi kiểm tra cả đội bằng simulator.
3. Chỉ nhận khi khóa xếp hạng tăng: loại toàn trận, loại trong ngày, số phần, rồi nhiên liệu.

| Tham số | Giá trị | Ý nghĩa |
|---|---:|---|
| `exact_route_steps` | 140 | Ngày dài hơn thì bỏ qua |
| `exact_route_nodes` | 1.500.000 | Giới hạn node mỗi lần giải, chặn thời gian |
| `exact_route_slack` | 1 | Giữ tuyến kém tối ưu toàn cục 1 phần cho các điểm kết thúc khác |
| `exact_route_top` | 3 | Số tuyến thử cho mỗi patrol |
| `exact_route_unguarded` | true | Chạy cả ở bản đồ mà Adaptive chỉ đánh bóng ngày cuối |

## Vì sao cần ràng buộc phủ loại

Bản đầu chỉ tối đa số quán của từng patrol. Trên 62 ngày có chạy bước này, tổng cận tuyến cao hơn phương án 207 phần, nhưng chỉ 21/310 lần thay tuyến được nhận.

Tái hiện 6 ngày cụ thể ([why_rejected.py](../experiments/goal4/why_rejected.py)) cho thấy 76/86 lần bị loại là do tuyến mới **bỏ mất loại** mà chỉ patrol đó gánh, làm giảm tiêu chí "loại trong ngày". Chỉ khoảng 10 lần bị loại vì nhiên liệu hoặc lịch tanker. Bộ giải C++ vì thế nhận thêm mặt nạ loại cho từng quán và tập loại bắt buộc.

## Kết quả

Cả trận từ ngày đầu, CLI offline, 16 bản đồ khác nhau (Q02 trùng Q01), 8 trận chạy song song. Điểm không phụ thuộc tải CPU vì solver chạy theo giới hạn công cố định.

| Seed | Adaptive | exact (giữ chốt chặn) | exact-unguarded, bản đầu | exact-unguarded + phủ loại (mặc định) |
|---|---:|---:|---:|---:|
| 20261108 | 11.223 | 11.235 (+12) | 11.241 (+18) | **11.262 (+39)** |
| 20261111 | 11.189 | — | 11.211 (+22) | **11.198 (+9)** |

Cả hai bản exact-unguarded đều giữ 2.674 loại-ngày ở cả hai seed; Adaptive mất 1 loại-ngày ở seed 20261111. Bản có phủ loại trung bình +24 so với Adaptive, bản đầu +20. Chênh lệch giữa hai bản nằm trong biên độ dao động theo seed.

Với bản mặc định, từng bản đồ vẫn lẫn lộn và dao động theo seed (±5–20 phần):
- Mock Q03 tăng ở cả hai seed (+14, +19).
- Mock Q06 +10 và Practice Q06 +13 ở seed đầu.
- Practice Q03 giảm 8 ở seed sau (666 so với 674).

[Seed 1](../artifacts/goal4/g4eval1.json) · [Seed 2](../artifacts/goal4/g4eval2.json) · [Phủ loại, seed 1](../artifacts/goal4/g4eval3.json) · [Phủ loại, seed 2](../artifacts/goal4/g4eval4.json)

### Quét tham số

Hai biến thể được so với mặc định trên cùng 16 bản đồ × 2 seed ([seed 1](../artifacts/goal4/g4sweep1.log), [seed 2](../artifacts/goal4/g4sweep2.log)):

| Seed | Mặc định | Thử nhiều tuyến hơn (top 5, slack 2, 3M node) | Ngày tới 160 bước |
|---|---:|---:|---:|
| 20261108 | 11.262 | 11.260 | 11.261 |
| 20261111 | 11.198 | 11.212 | 11.208 |

Chênh lệch trung bình chỉ +4 đến +6, và gần như toàn bộ đến từ Mock Q06 và Q18, hai bài vốn dao động mạnh theo seed. Tham số của bước mới đã ở vùng phẳng, nên giữ mặc định là bản rẻ hơn.

## Thời gian

Đo **từng trận chạy riêng lẻ** ([solo_timing.py](../experiments/goal4/solo_timing.py)) với cấu hình mặc định cuối cùng, đã có ràng buộc phủ loại. Thời gian là lập kế hoạch + kiểm tra mỗi ngày; ngân sách đã chừa 3 giây. [Bản đồ nặng](../artifacts/goal4/g4solo-final.json) · [Bản đồ 30 giây](../artifacts/goal4/g4solo-30s.json) · [Adaptive đối chứng](../artifacts/goal4/g4solo.log)

| Bản đồ | Ngân sách | Adaptive chậm nhất | Mặc định mới chậm nhất | p95 | Ngày vượt |
|---|---:|---:|---:|---:|---:|
| Practice Q01 | 27 s | — | 10,3 s | 8,2 s | 0 |
| Practice Q03 | 27 s | 11,8 s | 10,1 s | 10,0 s | 0 |
| Practice Q04 | 27 s | — | 9,7 s | 6,7 s | 0 |
| Practice Q06 | 42 s | 15,9 s | 29,0 s | 20,0 s | 0 |
| Practice Q07 | 42 s | 12,1 s | 20,0 s | 16,1 s | 0 |
| Mock Q01 | 27 s | — | 8,8 s | 6,6 s | 0 |
| Mock Q02 | 27 s | — | 8,1 s | 7,4 s | 0 |
| Mock Q03 | 27 s | 13,2 s | 11,8 s | 9,7 s | 0 |

Bước mới thêm khoảng 2–4 giây cho mỗi ngày nó chạy. Ngày chậm nhất (Practice Q06, ngày 8, 193 bước) nằm ngoài phạm vi của bước mới. Handoff gọi solver coordinated cho ngày kế tiếp, không gọi bước này, nên con số 29 giây đến từ phần khác của solver. Nó vẫn còn 13 giây so với ngân sách.

Các con số trong hai bảng 16 bản đồ ở trên được đo khi 8 trận chạy cùng lúc. Ngay cả Adaptive cũng "vượt" ở đó (tới 47 giây), nên các con số đó không dùng để đánh giá ngân sách.

## Kiểm thử

[tests/test_exact_routes.py](../tests/test_exact_routes.py):
- bộ giải C++ khớp vét cạn trên 6 bài ngẫu nhiên, có và không có nhiên liệu;
- bước đánh bóng không bao giờ hạ khóa xếp hạng, và phương án trả về phát lại khớp simulator.

Thêm 6 kiểm thử đối chiếu vét cạn cho ràng buộc phủ loại. Toàn bộ **135 kiểm thử** đạt.

## Giới hạn

- Mức tăng nhỏ, khoảng 0,1–0,35%, và chưa ổn định theo từng bản đồ. Mới thử 2 seed.
- Thời gian đo trên máy phát triển; máy thi và độ trễ API cần đo lại trước giờ thi.
- Benchmark offline chỉ có giao thông của đội mình. Thời gian thật trên máy thi và độ trễ API chưa đo.
- Ngày dài hơn 140 bước chưa dùng bước này. Bộ giải giới hạn node ở ngày dài chỉ cho tuyến tương đương ILS hiện có.

## Dùng

```bash
.venv/bin/python -m hexudon prepare
.venv/bin/python -m hexudon play --mode live --watch --run-name live-exact
```

Tái lập đánh giá: `EVAL_SEED=20261111 .venv/bin/python experiments/goal4/eval_configs.py my-eval configs/archive/portfolio-stage3-adaptive.json configs/portfolio-stage3-exact-unguarded.json`.

# Seed và tái lập kết quả

## CLI Python

Từ 10/11/2026, CLI Python và các script phát triển trong `experiments/legacy/evaluate_coordinated.py`, `experiments/legacy/evaluate_research_v3.py` dùng cùng quy tắc seed theo cấu hình, áp dụng cho hybrid, coordinated và portfolio. Baseline không dùng lựa chọn ngẫu nhiên.

```text
seed_config_sha256 = SHA256(canonical_JSON(Board))
day_seed = first_64_bits(SHA256("hexudon-board-v2|master_seed|seed_config_sha256|day"))
```

`Board` gồm kích thước/địa hình, vị trí/loại/tồn kho điểm udon, thứ tự vị trí xuất phát, giới hạn nhiên liệu, lịch số bước, số đội và các ngưỡng giao thông. Điểm udon được sắp theo vị trí; khóa JSON được sắp và các ngưỡng được chuẩn hóa thành số thực. Game ID, team ID, thời điểm mở trận, thời lượng thực của ngày và thông tin API không tham gia seed. Chúng không thay đổi luật mô phỏng hoặc ngân sách tìm kiếm cố định.

Hồ sơ mới lưu `seed_derivation`, `seed_config_sha256`, seed tổng và `plan.day_seed` từng ngày. `board_sha256` vẫn là hash cấu hình thô để đối chiếu nguồn, có thể khác khi metadata khác. Thay đổi seed tổng hoặc ngày vẫn tạo seed khác. Muốn tái lập phương án còn cần cùng mã solver, tham số, loại xe và toàn bộ trạng thái ngày (xe, nhiên liệu, giao thông, loại đã thu).

Practice Q01 và Q02 có cấu hình giống hệt nên dùng cùng seed từ ngày 0 đến ngày 9. Trong chạy offline từ đầu trận, cùng solver và cấu hình sẽ tạo cùng chuỗi trạng thái/hành động/kết quả; game ID chỉ phân biệt nơi gọi API và lưu hồ sơ. Khi chạy online, giao thông hoặc trạng thái server khác nhau vẫn có thể dẫn đến phương án khác dù seed giống nhau.

Các snapshot trong `versions/`, bundle cũ trong `artifacts/` và script tái lập trong `benchmarks/` giữ quy tắc lịch sử `hexudon-v1|master|game_id|day`. Dùng snapshot/bundle gốc để tái lập các bảng điểm cũ. Điểm mới theo seed cấu hình được lưu trong lượt mới, không ghi đè điểm đã đo hoặc điểm server.

## Kiểm chứng Q01/Q02 với quy tắc mới

Hai tiến trình CLI portfolio-v3 chạy tìm kiếm độc lập đủ 10 ngày, cùng seed tổng `20261108`: cả Q01 và Q02 đạt **`(20, 200, 614)`**. Toàn bộ seed ngày, hành động, diagnostics, trạng thái và kết quả từng ngày khớp nhau. Đây là kết quả offline mới; điểm server và benchmark theo seed cũ vẫn giữ riêng. Bộ kiểm thử có **94 passed**.

## Replay m2 trên btq

Trong runner này, seed lượt `s` được truyền vào `ARENA_SEED=s−1`. Seed ngày của m2 là `day*31 + 7 + (s−1)*1009`, với `day` bắt đầu từ 0. Khóa cùng binary, fixture, vai trò, giao thông đối thủ ghi sẵn và ngân sách planner. Seed giống nhau vẫn có thể cho kết quả khác giữa các lần chạy giới hạn theo thời gian thực. Khi chia máy, lưu máy chạy và giữ cả hai nhánh của mỗi cặp trên cùng máy. [Runner](../artifacts/live-maquy-20261119/runs/goal-20261126/iter5/external_eval/codex-followup/bench_select.py) · [Benchmark, manifest và dấu vân tay](../artifacts/live-maquy-20261119/runs/goal-20261126/iter5/external_eval/codex-followup/khang-rollend-paired/REPORT.md)

Với x10 PvP, gói được duyệt mô tả launcher, ngân sách theo đơn vị công việc và guard theo thời gian thực. [Cấu hình x10](../deliverables/hexudon-pvp-20261201-x10/README.md)


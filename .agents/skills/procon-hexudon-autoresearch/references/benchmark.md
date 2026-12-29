# Benchmark HEXUDON

Chạy từ gốc PROCON. Chọn quy trình theo solver và bộ fixture.

- **PvP Maquy x01–x10.** Dùng `tools/benchmark_pvp.py` theo [TASK.md](../../../../TASK.md). Ghi snapshot, đối thủ, số đội solver nhận và trạng thái guard. Khi đo gói được duyệt, dùng cấu hình và điểm chạy của [x10](../../../../deliverables/hexudon-pvp-20261201-x10/README.md).
- **m2 trên btq01–btq19.** Dùng [runner ghép cặp](../../../../artifacts/live-maquy-20261119/runs/goal-20261126/iter5/external_eval/codex-followup/paired_rollend.py) cho phép so v2 với v2 + v3b đã ghi. Khóa vai trò theo map, seed, giao thông đối thủ và ngân sách ngày. Nếu chia qua nhiều máy, chạy tuần tự hai nhánh của mỗi cặp trên cùng máy và ghi CPU, số luồng, thứ tự chạy. Để kiểm toàn bộ replay bằng `--verify-complete`, dùng bản sao thư mục kết quả vì lệnh tạo lại bảng điểm cơ bản trong `REPORT.md`. [Manifest và kết quả](../../../../artifacts/live-maquy-20261119/runs/goal-20261126/iter5/external_eval/codex-followup/khang-rollend-paired/REPORT.md)
- **CLI Python Practice/Mock.** Chọn snapshot qua `benchmarks/comparison-v1/dataset.json` hoặc `benchmarks/maps-20261114/dataset.json`, rồi dùng đường dẫn fixture và game ID trong manifest tương ứng. Dùng cấu hình mặc định của CLI Python làm đối chứng cho nhánh này khi người dùng chưa chỉ định. Xác định chế độ đo từ câu hỏi.

| Câu hỏi | Cách thử | Điều cần ghi |
| --- | --- | --- |
| Thay đổi quyết định ở một ngày? | Dùng `observation.json` đã lưu cùng fixture, loại đã thu và lịch sử cần thiết. Chạy cùng planner trên đúng trạng thái cho cả hai nhánh. | Ngày, điểm ngày, loại mất/thêm, thời gian, nhiên liệu, tiếp nhiên liệu và bước bị cắt. |
| Tăng điểm cả trận? | Chạy CLI `offline --board` từ ngày 0 cho từng cấu hình. Mỗi lượt tự tạo vị trí, nhiên liệu và giao thông ngày sau. | Cấu hình, seed, bảng theo từng fixture, trạng thái đầy đủ, tổng điểm và replay. |
| Đủ thời gian thi? | Chạy riêng các trận nặng, cùng máy và cùng mức tải. Có thể dùng `experiments/goal4/solo_timing.py` cho các fixture mà script hỗ trợ. | `planning_seconds + validation_seconds`, ngưỡng từng ngày, max, p95 và khoảng dư tối thiểu. Ghi cách đo API riêng nếu có. |

## Ví dụ sàng lọc handoff trên Practice Q01

Chọn seed `20261111`, fixture Practice Q01 và tên mới cho lượt. Hồ sơ `artifacts/goal4/g4eval4.json` trỏ đến lượt Exact có handoff ở ngày 4, đánh số từ 0. Q03 cùng seed là ca đối chứng nhánh tắt. Chạy lệnh dưới với `config.json`, rồi dùng cùng fixture và seed cho cấu hình ứng viên. Nếu chỉ thử một tham số, có thể đặt bản cấu hình thử cùng thư mục với tệp gốc để giữ cách phân giải `output_dir` và `token_file` tương đối.

```bash
game_id=$(.venv/bin/python -c 'import json; print(json.load(open("configs/games.json"))["practice"]["Q01"])')
fixture="benchmarks/comparison-v1/inputs/$game_id.json"
.venv/bin/python -m hexudon --config config.json --seed 20261111 --game-id "$game_id" \
  offline --board "$fixture" --run-name research-handoff-control
```

Lấy đường dẫn chính xác từ trường `output` của CLI. Khâu `verify-replay --run` kiểm tra các khung trên quan sát đã lưu. Khi cần khẳng định cả trận offline, kiểm tra thêm nối trạng thái từ ngày 0, kể cả giao thông, và điểm cuối. Hàm `replay` trong `experiments/legacy/compare_current_best.py` dùng simulator khóa và hỗ trợ hồ sơ trận đầy đủ. Các bundle `artifacts/research-next/<label>` cũ đã được dọn ngày 16/11/2026 (còn trong Thùng rác); `experiments/legacy/audit_next.py` chỉ dùng khi khôi phục hoặc tạo lại bundle đúng định dạng. Chỉ áp lệnh audit trên bundle đúng định dạng. Xem điều kiện xử lý lỗi cùng các trường `status`, `complete_match` và `final_source` của hồ sơ.

Khi so nhiều cấu hình, dùng `experiments/goal5/eval_all.py <nhãn> <config>`: chạy 29 fixture (V1 16 + bộ 14/11 13) với `EVAL_SEED`, `WORKERS`, lọc bằng `FILTER`, ghi báo cáo vào `artifacts/goal5/<nhãn>.json` kèm loại thiếu và thời gian từng ngày. `HOLDOUT=1` chạy bộ niêm phong `benchmarks/holdout-20261115` (chỉ dùng để kiểm tra chuyển giao cuối, không dùng để chỉnh tham số). Bản cũ `experiments/goal4/eval_configs.py` ghi vào `artifacts/goal4/<label>.json`. Chọn một nhãn mới trước khi chạy để tránh ghi đè báo cáo. Dùng số đo tải đồng thời để chẩn đoán. Khi cần giữ thời gian và điểm có thể đối chiếu, ưu tiên lượt đo solo ghép cặp và đọc ngưỡng từng ngày trực tiếp từ fixture.

## Điều kiện quyết định

Chạy `.venv/bin/python experiments/legacy/audit_coverage.py` để phát lại các kết quả đã lưu của V1, bộ 14/11 và Takamatsu, tính trần hai tiêu chí về loại và liệt kê khoảng hụt từng map. Trong nghiên cứu bàn giao, ghi ngày đánh số nhất quán và so cả tuyến, nhiên liệu, vị trí, giao thông qua ngày. [Kết quả và các phép thử phủ loại](../../../../docs/history/RESEARCH_COVERAGE_PRIORITY.md)

- **Fixture ngoài dự án.** Ghi nguồn, phiên bản, mã băm, quy tắc chuyển định dạng và nguồn số đội. Giữ nguyên `daySteps` và `daySeconds` riêng biệt. Trước khi chạy, kiểm tra tồn kho tối thiểu so với số patrol và các điều kiện kích hoạt để biết nhánh nào thực sự được đo. Xem [fixture Takamatsu và điều kiện thử](../../../../docs/history/RESEARCH_HEXUDON_TAKAMATSU.md#2-fixture-đã-chuẩn-bị) cho ca stock thấp và ngân sách khác bộ Việt Nam.
- **Giao thông nhiều đội.** Ghi riêng traffic chỉ do đội mình, lịch replay đóng băng và mô phỏng đối thủ phản ứng qua từng ngày. Số `players` quyết định mẫu số traffic. Muốn thêm hành động đối thủ phải cung cấp chính sách hoặc dữ liệu riêng. Một phép thử dự báo chỉ dùng dữ liệu tới thời điểm ra quyết định. Giữ cùng kho ứng viên khi so quy tắc xếp hạng. Kiểm tra số ứng viên có trạng thái cuối thực sự khác nhau và `lookahead.evaluations[*].future_scores` để xác nhận độ dài rollout.
- **Handoff.** Chọn ngày đủ điều kiện kích hoạt theo solver hiện tại và xem `handoff` cùng `warm_start` trong diagnostics. Báo cả biến động ở ngày phát thử, ngày tái sử dụng và những ngày sau đó. Trên bản đồ nhiều đội, kiểm tra điều kiện kích hoạt trước khi dùng làm ca đo trực tiếp tính năng.
- **Orienteering và tanker.** Giá trị cận tính trên giả định nới lỏng và kết quả tìm kiếm bị cắt nút là bằng chứng khác nhau. Ghi trạng thái chứng nhận và kiểm tra lại cả đội có cùng lịch nạp, độ phủ và tồn kho hợp lệ.
- **Kết luận bản thi.** Xác định trước tiêu chí chấp nhận cho từng bản đồ và cả tập xác nhận. Dùng số liệu mới của chính ứng viên. Một lượt đã lưu có thể làm đối chứng nếu dấu vân tay, seed và điều kiện đo phù hợp. Một thay đổi chỉ có kết quả sàng lọc vẫn đang ở mức ứng viên.
- **Tự động hóa sau này.** Một điểm vô hướng có thể dùng để dẫn đường thử nghiệm khi đã chặn mất độ phủ hoặc chứng minh cách mã hóa bảo toàn thứ tự. Quyết định cuối vẫn đọc bộ ba, replay, ngân sách và chênh lệch mỗi fixture. Nếu dùng phản hồi từ evaluator, chỉ cần các chẩn đoán cần thiết để thiết kế vòng sau.

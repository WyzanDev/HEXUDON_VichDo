# Source snapshots

`baseline-v1` giữ nguyên nguồn trước khi triển khai solver nâng cao. `original-config.json` là cấu hình lịch sử. `hybrid-v1` chứa phiên bản Beam + ALNS và decoder tiếp nhiên liệu đã chốt cho benchmark đầu tiên.

Các snapshot không chứa token hay môi trường ảo. Mỗi bản có manifest SHA-256 và dependency lock. Không sửa file đã khóa để thay đổi kết quả của một phiên bản đã công bố; tạo một phiên bản mới khi thay thuật toán.

Cấu hình có hiệu lực dùng chung cho cả hai solver nằm tại `benchmarks/comparison-v1/config.json`, gồm seed `20261108`, số vòng tìm kiếm và hai lần lặp. Nguồn, fixture và script của phép so sánh được khóa chung trong manifest của bundle.

Tái lập từ thư mục dự án:

```bash
PYTHONHASHSEED=0 .venv/bin/python benchmarks/comparison-v1/reproduce.py
```

Xem `docs/REPRODUCIBLE_COMPARISON.md` để biết cách đo, giới hạn công bằng và ý nghĩa các hash. Mọi kết quả so sánh là offline closed-loop có kiểm soát; không dùng các ngày tương lai của server.

`coordinated-v2` là bản thử cải thiện độ phủ và phân công tuyến, không dùng mô hình học hay rollout ngày tương lai. Cấu hình có hiệu lực nằm tại `benchmarks/coordinated-v2/config.json`. `config-snapshot.json` lưu cấu hình CLI để tham khảo; các đường dẫn trong nó tính theo vị trí bản gốc `configs/coordinated-v2.json`, không dùng trực tiếp từ thư mục snapshot. Chạy tái lập bằng:

```bash
PYTHONHASHSEED=0 .venv/bin/python benchmarks/coordinated-v2/reproduce.py
PYTHONHASHSEED=0 .venv/bin/python benchmarks/coordinated-v2/reproduce.py --verify-only
```

Bundle `coordinated-v2` gồm tám bài Practice có Reference, hai lần lặp. Bundle bổ sung `coordinated-v2-mock` dùng cùng nguồn và cấu hình, gồm tám Mock cùng Practice Q02, cũng hai lần lặp. Tổng hai bundle đã kiểm chứng đủ 17 ID, 34 trận và 328 phương án ngày. Tình trạng đáp ứng yêu cầu vượt Reference được ghi riêng trong `all_reference_cases_beaten`, không suy ra từ việc vượt hybrid-v1; khi chưa có Reference thì trường này là `null`.

```bash
PYTHONHASHSEED=0 .venv/bin/python benchmarks/coordinated-v2-mock/reproduce.py
PYTHONHASHSEED=0 .venv/bin/python benchmarks/coordinated-v2-mock/reproduce.py --verify-only
```

`portfolio-v3` lưu nguồn của cấu hình nghiên cứu mới, gồm các helper C++17 và dependency lock. Seed, số tanker và threshold dùng chung với các bản trước; toàn bộ tham số tìm kiếm được lưu trong `search.json`. Bảng chất lượng, ngân sách và các trường hợp giảm điểm nằm ở `docs/history/RESEARCH_V3_RESULTS.md`.

`config-snapshot.json` giữ bản gốc từ `configs/portfolio-v3.json`: các đường dẫn API/token/output trong đó tính từ vị trí bản gốc, không dùng trực tiếp từ thư mục version. Snapshot không có token. `environment.json` ghi Python/compiler; `reproduce-command.json` lưu argv đầy đủ. Chạy lại offline từ thư mục dự án với label chưa tồn tại:

```bash
PYTHONHASHSEED=0 .venv/bin/python versions/portfolio-v3/evaluate.py \
  --label portfolio-v3-from-frozen-version --all \
  --search versions/portfolio-v3/search.json
.venv/bin/python experiments/audit_research_v3.py portfolio-v3-from-frozen-version
```

Hàm planner và ba nguồn native trong snapshot đã được đối chiếu byte với bản dùng cho benchmark `portfolio-v3-all01`; lớp CLI được kiểm tra riêng. Mặc định dự án vẫn giữ baseline, có thể chọn v3 qua `configs/portfolio-v3.json`.

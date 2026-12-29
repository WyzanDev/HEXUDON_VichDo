# Thử nghiệm Stage 3 — 11/11/2026

Mốc đối chứng là `portfolio-stage2` trên 16 bản đồ khác nhau và 154 ngày. Practice Q02 trùng bản đồ Q01. Reference 11/11 lấy theo ID từ bảng tổng kết dự án. Chấm bộ ba **(loại toàn trận, tổng loại-ngày, số phần)** theo thứ tự từ trái sang phải. Mọi lượt Stage 3 trong báo cáo chạy offline.

## Sàng lọc thuật toán

| Biến thể | Practice Q08 | Practice Q10 | Kết quả khác |
|---|---:|---:|---|
| Stage 2 | 695 | 711 | Mock Q18 đạt 301 |
| Bộ giải ngày ngắn | 696 | 713 | Cùng 15 loại và 150 loại-ngày |
| Ngày ngắn + rollout hai ngày | 701 | 713 | Handoff đổi điểm cuối ngày 4 của Q08 |
| Ngày ngắn + rollout + sửa tuyến ngày dài | **706** | **720** | Cùng một cấu hình và seed trên cả hai bài |
| Nền tìm kiếm cũ + ngày ngắn + rollout | 695 | 723 | Kiểm tra độ nhạy với nguồn ứng viên |
| Reference 11/11 | 695 | 714 | Theo ảnh ghi trong tổng kết dự án |

Tất cả các cột Q08/Q10 trong bảng đều có đủ 15 loại và 150 loại-ngày. Sửa chung tanker và patrol giữ **301 phần** trên Q18 sau khi xét 23 lịch khác. Nhánh này tắt trong cấu hình đang đánh giá chung. [Lượt ngày ngắn](../artifacts/research-next/s3-short-q08-q10/audit.json) · [Lượt ngày dài](../artifacts/research-next/s3-ils-q10-q08/audit.json) · [Lượt nền cũ](../artifacts/research-next/s3-legacy-q10-q08/audit.json) · [Lượt tanker](../artifacts/research-next/s3-joint-q18/audit.json)

- Bộ giải ngày ngắn liệt kê tập quán và điểm cuối cho từng patrol trên đồ thị thời gian ngắn nhất. Master ghép các tuyến bằng mặt nạ loại. Tồn kho tại mỗi quán dương phải đủ cho mọi patrol để số phần cộng được độc lập. Nhiên liệu dùng để lọc tuyến thay thế, và simulator xác nhận lại điểm.
- Bộ giải ngày dài lặp phá/sửa tuyến bằng C++. Mỗi cạnh mang cả tập quán đi ngang. Giữ prefix đã chạy tới các lần nạp quan sát được, tạo các đuôi tuyến mới và ghép lại dưới cùng lịch tanker.
- Rollout mô phỏng các phương án hợp lệ của hôm nay và giải một ngày ngắn tiếp theo. Khi tái sử dụng tuyến dự báo, solver chạy lại với quan sát thực tế và chỉ nhận tuyến có điểm ngày cao hơn. Họ đối chứng dùng cùng seed, cùng fixture và giới hạn công cố định.

## Đối chứng đủ 16 bản đồ

Biến thể đầu tiên gồm ngày ngắn, rollout và sửa tanker tăng **12 phần Practice** và giảm **21 phần Mock** so với Stage 2. Có 2/154 ngày vượt ngân sách lập kế hoạch và kiểm tra sau khi chừa 3 giây. Audit độc lập phát lại đủ 154 ngày. Mock Q06 giảm **862 → 837** sau khi rollout chọn trạng thái bàn giao mới ngày 3. [Kết quả đầy đủ](../artifacts/research-next/s3-combined-all/summary.json) · [Audit](../artifacts/research-next/s3-combined-all/audit.json)

Cấu hình với tìm kiếm ngày dài trên lượt đầy đủ đầu tiên phát hiện Q01 mất một loại ở ngày 5. Thử trực tiếp trên trạng thái đầu ngày đã lưu, master ưu tiên loại khôi phục điểm ngày từ **(19 loại, 28 phần)** thành **(20 loại, 22 phần)**, cùng lịch tanker. Nhánh cứu loại dùng bảng truy vấn tập bao và bỏ các tuyến bị trội về số phần lẫn tập loại trong mô hình tồn kho dư. Đây là phép đo từ cùng trạng thái đầu ngày. [Hồ sơ Q01](../artifacts/research-next/s3-portfolio-all-practice-Q01/summary.json) · [Mã ghép tuyến](../hexudon/native/src/short_routes.cpp)

[Cấu hình Stage 3 v2](../configs/archive/portfolio-stage3.json) bật cứu loại, rollout chỉ trên bài một đội, và giữ mức phần hôm nay khi chọn trạng thái bàn giao. [Benchmark đủ 16 bản đồ](../artifacts/research-next/s3-v2-all/summary.json)

Lượt đầy đủ Q01 của cấu hình sửa đạt **(20, 200, 625)**, hơn Stage 2 bốn phần và giữ đủ 200 loại-ngày. Cùng bộ giải ngày ngắn đã chọn tuyến đủ loại ở ngày 5. [Hồ sơ Q01 đã sửa](../artifacts/research-next/s3-v2-all-practice-Q01/summary.json)

## Đối chứng chỉ sửa ngày cuối

Từ trạng thái cuối cùng của 16 lượt Stage 2, thử ghép tuyến ngày ngắn và 480 lượt phá/sửa tuyến có chuyển cụm một hoặc hai quán. Kết quả **10 thắng, 6 hòa, +16 phần** so Stage 2, giữ hai tiêu chí về loại ở cả 16 trận. Audit dùng simulator độc lập để phát lại toàn bộ trận sau khi thay phương án ngày cuối. Q08 tăng từ 695 lên 698, Q10 từ 711 lên 713. Lượt này đo thời gian phần sửa thêm. Ngân sách tính cả bộ giải cơ sở cần chạy lại trên cấu hình hoàn chỉnh. [Dữ liệu phát lại](../artifacts/research-stage3/endgame-stage2.json) · [Cấu hình chỉ sửa ngày cuối](../configs/archive/portfolio-stage3-endgame.json)

## Độ nhạy với seed và traffic

| Thử nghiệm | Stage 2 | Biến thể Stage 3 |
|---|---:|---:|
| Q08, seed 20261111 | 694 | **714** |
| Q10, seed 20261111 | 709 | **710** |
| Mock Q18, 3 nhóm đối thủ mô phỏng | 280 | **282** |

Cả hai solver giữ đủ loại trong ba đối chứng. Q10 ở seed thứ hai còn kém Reference 4 phần. Kịch bản Q18 lấy lượt dùng đường của ba chính sách Greedy có vị trí tanker và ngưỡng nạp khác nhau, nhân trọng số để khớp số đội rồi tính traffic theo hai ngày trước. Đây là phép thử tải giao thông mô phỏng trên một bản đồ. [Seed thứ hai Stage 2](../artifacts/research-next/s3-seed11-stage2/audit.json) · [Seed thứ hai Stage 3](../artifacts/research-next/s3-seed11-stage3/audit.json) · [Traffic Stage 2](../artifacts/research-next/s3-traffic-stage2-q18/audit.json) · [Traffic Stage 3](../artifacts/research-next/s3-traffic-stage3-q18/audit.json)

## Kết quả Stage 3 v2 và giới hạn sửa tuyến sớm

Stage 3 v2 đạt **10 thắng, 3 hòa, 3 thua** so Stage 2 trên 16 bản đồ, tăng **92 phần** và giữ nguyên hai chỉ số loại trên cả 16. Cấu hình thắng **8/8 Reference ngày 11/11**. Q10 đạt **727**, tăng 16 phần. Các ca giảm gồm Practice Q03 −10, Mock Q06 −3 và Mock Q11 −4. Audit ghi nhận bốn ngày vượt ngân sách ở Mock Q03. [Điểm](../artifacts/research-next/s3-v2-all/summary.json) · [Audit 154 ngày](../artifacts/research-next/s3-v2-all/audit.json)

Biến thể guarded hoãn sửa tuyến tới ngày cuối nếu chơi nhiều đội hoặc sức chứa nhiên liệu dưới 75% ngày dài nhất. Trên ba ca sàng lọc, Q03 đạt **687**, Q10 **727**, Mock Q06 **863** và 30/30 ngày nằm trong ngân sách đo. Hai thử nghiệm đổi xe làm tanker dùng vị trí do Greedy rollout cả trận đề cử. Kết quả Q03 **677** và Q10 **714** thấp hơn vai trò cũ với cùng cấu hình. [Cấu hình guarded](../configs/archive/portfolio-stage3-guarded.json) · [Audit sàng lọc](../artifacts/research-next/s3-guarded-regressions/audit.json) · [Q03 đổi tanker](../artifacts/research-next/s3-role-q03-agent3/summary.json) · [Q10 đổi tanker](../artifacts/research-next/s3-role-q10-agent4/summary.json)

Chạy guarded từ đầu trên cả 16 bản đồ cho **11 thắng, 5 hòa, +74 phần** so với Stage 2, cùng hai chỉ số loại trên mọi bản đồ. Cấu hình thắng **8/8 Reference 11/11**. Có **0/154 ngày** vượt ngân sách, và ngày sát ngân sách nhất còn **10,14 giây** sau khi đã chừa 3 giây vận hành. [Kết quả guarded](../artifacts/research-next/s3-guarded-all/summary.json) · [Audit đủ trận](../artifacts/research-next/s3-guarded-all/audit.json)

Biến thể adaptive cho phép sửa tuyến sớm trên các bài nhiều đội có tối đa 5 xe, hơn 20 quán và đủ dung lượng nhiên liệu theo ngưỡng trên. Các bài ngoài nhánh guard thử thêm một lượt lập kế hoạch độc lập vào ngày cuối và giữ điểm tốt hơn. Phát lại tiền tố đã lưu rồi lập kế hoạch ngày cuối trên đủ 16 bản đồ tăng **102 phần**, với một ngày cuối quá ngân sách ở Mock Q03. Bản đánh giá từ đầu bỏ lượt tìm kiếm bổ sung trên các bài thuộc nhánh guard. Ở seed thứ hai, Q10 đạt **722** so với **709** của Stage 2. [Phép thử tiền tố](../artifacts/research-stage3/adaptive-tail-replay.json) · [Q10 seed thứ hai](../artifacts/research-next/s3-adaptive-seed11-q10/audit.json) · [Cấu hình adaptive](../configs/archive/portfolio-stage3-adaptive.json)

### Cấu hình được chọn

Adaptive chạy lại từ đầu trên cả 16 bản đồ với seed 20261108. So Stage 2, cấu hình đạt **12 thắng, 4 hòa, +102 phần** gồm **+71 Practice và +31 Mock**. Hai chỉ số về loại giữ nguyên trên cả 16. Cả 8 Practice có Reference 11/11 đều thắng. Audit độc lập phát lại đủ **154/154 ngày** và xác nhận **0 ngày vượt ngân sách** sau khi chừa 3 giây.

| Bài | Stage 2 | Adaptive | Chênh phần |
|---|---:|---:|---:|
| Practice Q03 | 686 | 687 | +1 |
| Practice Q08 | 695 | 706 | +11 |
| Practice Q09 | 705 | 726 | +21 |
| Practice Q10 | 711 | 727 | +16 |
| Mock Q02 | 748 | 760 | +12 |
| Mock Q05 | 940 | 951 | +11 |
| Mock Q06 | 862 | 863 | +1 |

Thời gian lập kế hoạch và kiểm tra có p95 **16,43 giây**, lớn nhất **28,66 giây**. Ngày sát ngân sách nhất còn **10,37 giây** sau khoảng đệm. Lượt chạy qua CLI trên Mock Q18 khớp chuỗi hành động và điểm với evaluator. Trên kịch bản traffic Q18 có ba nhóm đối thủ, phép thử thay ngày cuối giữ điểm **280**. [Kết quả adaptive](../artifacts/research-next/s3-adaptive-all/summary.json) · [Audit](../artifacts/research-next/s3-adaptive-all/audit.json) · [So sánh các cấu hình](../artifacts/research-stage3/final-comparison.json) · [Traffic Q18](../artifacts/research-stage3/adaptive-traffic-q18.json)

### Thời gian và cutoff

Route master lưu một lần các khung vị trí tanker. Mỗi tuyến patrol tra cứu khung nạp trên khoảng thời gian của lệnh, rồi cả đội vẫn chạy qua simulator để kiểm tra. Hai lần đo cặp cho từng trạng thái cho cùng chuỗi hành động đã lưu. Thời gian của khâu master gồm các phần xây pool và chọn cột.

| Trạng thái | Master trước → sau | Planner trước → sau |
|---|---:|---:|
| Practice Q03, ngày 3 | 1,618 → 0,410 giây | 15,599 → 13,912 giây |
| Mock Q06, ngày 6 | 1,958 → 0,364 giây | 16,300 → 15,269 giây |

Chạy live giữ các phương án đã kiểm tra trong lúc tìm kiếm. Khi hết thời gian lập kế hoạch, runner lấy phương án đã lưu, chèn thời gian chờ cho đủ ngày, kiểm tra và gửi trong khoảng đệm deadline cấu hình. Trên trạng thái Q03 ngày 3, cutoff 3 giây trả phương án Greedy với đủ 20 loại và 77 phần. Cutoff 9 giây trả phương án coordinated với đủ 20 loại và 93 phần. Cả hai phương án đã phát lại bằng simulator. Thử nghiệm này chạy offline với giới hạn đặt trước, và luồng gửi dùng server giả lập trong kiểm thử. [Đo tốc độ](../artifacts/research-stage3/tanker-replay-speed.json) · [Đo cutoff](../artifacts/research-stage3/live-budget-probe.json)

## Tái lập

Chạy từ thư mục dự án. Chọn nhãn mới cho mỗi lượt.

```bash
.venv/bin/python experiments/legacy/freeze_study.py stage3-check \
  --config configs/archive/portfolio-stage3-adaptive.json \
  --reference refer/benchmark-by-id-20261111.json

PYTHONHASHSEED=0 .venv/bin/python experiments/legacy/evaluate_parallel.py \
  --implementation artifacts/research-next/implementation-stage3-check \
  --label stage3-check-all --cores 0 1

.venv/bin/python experiments/legacy/audit_next.py stage3-check-all --control r12-sa-forecast-all
```

`--cases practice/Q08 practice/Q10` chạy sàng lọc. Dùng `--traffic-profiles 3` để bật traffic đối thủ mô phỏng. Timing cần báo theo điều kiện tải CPU. Các lượt có tiến trình khác dùng cùng lõi vật lý cần đo lại riêng nếu dùng để đánh giá ngân sách thi.

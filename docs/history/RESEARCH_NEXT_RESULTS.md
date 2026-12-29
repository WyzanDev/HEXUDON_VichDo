# Thử nghiệm cải tiến sau portfolio-v3 — 10/11/2026

Cấu hình được chọn để đánh giá đầy đủ: `r6-native-local16-meetings-all`; seed 20261108, một cấu hình chung cho cả 17 ID. Reference mới nhất là bảng ảnh người dùng cung cấp ngày 10/11, chín ID Practice.

So Reference: **8 thắng / 0 hòa / 1 thua; 8 không có đối chứng**. So v3 chạy lại cùng quy tắc seed: **14 thắng / 0 hòa / 3 thua**.

Tổng phần trên chín ID: **6292 so 6180**, chênh +112 (+1.812%). Hai thành phần loại bằng Reference trên mọi ID: **có**. Q01/Q02 trùng cấu hình, không phải hai bản đồ độc lập.

## Các thay đổi được giữ trong cấu hình

- Vòng regret repair của ALNS chạy bằng C++17; seed và quy tắc chọn tuyến giữ nguyên trong đối chứng ngôn ngữ.
- Điểm hẹn nạp nhiên liệu được mở rộng bằng các ô trên đường tiếp cận và tối đa 6 điểm ăn gần.
- Beam thử các đuôi tuyến sau nhiều lần nạp đã quan sát, rồi kiểm tra lại cả đội.
- Thêm 16 lượt sửa tuyến từng patrol bằng ruin/repair và 2-opt, dưới lịch tanker cố định.

| Bài Practice | V3 chạy lại | Bản thử | Reference mới | Chênh phần |
|---|---|---|---|---:|
| Q01 | (20,200,614) | (20,200,624) | (20,200,605) | +19 |
| Q02 | (20,200,614) | (20,200,624) | (20,200,605) | +19 |
| Q03 | (20,200,646) | (20,200,663) | (20,200,654) | +9 |
| Q04 | (20,200,642) | (20,200,641) | (20,200,626) | +15 |
| Q06 | (15,150,739) | (15,150,768) | (15,150,749) | +19 |
| Q07 | (15,150,825) | (15,150,840) | (15,150,846) | -6 |
| Q08 | (15,150,698) | (15,150,703) | (15,150,694) | +9 |
| Q09 | (15,150,694) | (15,150,706) | (15,150,693) | +13 |
| Q10 | (15,150,706) | (15,150,723) | (15,150,708) | +15 |

## Mock Test — kiểm tra regression

| Bài | V3 chạy lại | Bản thử | Chênh phần |
|---|---|---|---:|
| Q01 | (20,200,721) | (20,200,724) | +3 |
| Q02 | (20,200,731) | (20,200,740) | +9 |
| Q03 | (20,200,810) | (20,200,820) | +10 |
| Q04 | (20,200,712) | (20,200,722) | +10 |
| Q05 | (15,150,923) | (15,150,940) | +17 |
| Q06 | (15,150,860) | (15,150,867) | +7 |
| Q11 | (16,112,323) | (16,112,319) | -4 |
| Q18 | (16,112,302) | (16,112,300) | -2 |

Điểm còn yếu: practice/Q07 thua Reference 6 phần.

Các regression so v3: practice/Q04 -1 phần, mock_test/Q11 -4 phần, mock_test/Q18 -2 phần.

## Các thử nghiệm đã ghi nhận

Các hàng sàng lọc là trận closed-loop đầy đủ nhưng chỉ trên tập ca được ghi. Không ghép điểm tốt nhất từng ID thành kết quả của một solver.

| Lượt | Trận hoàn chỉnh | So v3 trên cùng ID | So Reference trên ID có dữ liệu |
|---|---:|---|---|
| r1-meetings-screen | 5 | 3 thắng / 1 hòa / 1 thua | 3 thắng / 0 hòa / 1 thua; 1 không có đối chứng |
| r1-recycle-screen | 5 | 0 thắng / 5 hòa / 0 thua | 2 thắng / 0 hòa / 2 thua; 1 không có đối chứng |
| r1-pareto-screen | 5 | 0 thắng / 4 hòa / 1 thua | 2 thắng / 0 hòa / 2 thua; 1 không có đối chứng |
| r4-patrol-local-pilot | 3 | 2 thắng / 1 hòa / 0 thua | 1 thắng / 0 hòa / 2 thua |
| r1-wide-beam-screen | 5 | 4 thắng / 0 hòa / 1 thua | 3 thắng / 0 hòa / 1 thua; 1 không có đối chứng |
| r5-rollout-screen | 5 | 4 thắng / 0 hòa / 1 thua | 2 thắng / 0 hòa / 2 thua; 1 không có đối chứng |
| r6-native-local-meetings-all | 17 | 13 thắng / 2 hòa / 2 thua | 7 thắng / 0 hòa / 2 thua; 8 không có đối chứng |
| control-v3-configseed | 17 | 0 thắng / 17 hòa / 0 thua | 5 thắng / 0 hòa / 4 thua; 8 không có đối chứng |
| r1-pareto-beam-screen | 5 | 2 thắng / 0 hòa / 3 thua | 1 thắng / 0 hòa / 3 thua; 1 không có đối chứng |
| r5-tail-rollout-screen | 5 | 2 thắng / 0 hòa / 3 thua | 0 thắng / 1 hòa / 3 thua; 1 không có đối chứng |
| r1-terminal-screen | 5 | 1 thắng / 0 hòa / 4 thua | 1 thắng / 0 hòa / 3 thua; 1 không có đối chứng |
| r1-lean-meetings-screen | 5 | 1 thắng / 0 hòa / 4 thua | 0 thắng / 0 hòa / 4 thua; 1 không có đối chứng |
| final-native-verify | 5 | 5 thắng / 0 hòa / 0 thua | 3 thắng / 0 hòa / 1 thua; 1 không có đối chứng |
| r6-native-meetings-all | 17 | 8 thắng / 4 hòa / 5 thua | 5 thắng / 0 hòa / 4 thua; 8 không có đối chứng |
| r4-local-meetings-screen | 5 | 4 thắng / 0 hòa / 1 thua | 2 thắng / 0 hòa / 2 thua; 1 không có đối chứng |
| r2-boost-screen | 5 | 1 thắng / 0 hòa / 4 thua | 0 thắng / 0 hòa / 4 thua; 1 không có đối chứng |
| r6-native-local16-meetings-all | 17 | 14 thắng / 0 hòa / 3 thua | 8 thắng / 0 hòa / 1 thua; 8 không có đối chứng |
| r6-native-control-all | 17 | 0 thắng / 17 hòa / 0 thua | 5 thắng / 0 hòa / 4 thua; 8 không có đối chứng |
| r2-tail-screen | 5 | 0 thắng / 1 hòa / 4 thua | 0 thắng / 0 hòa / 4 thua; 1 không có đối chứng |
| r1-core-screen | 5 | 1 thắng / 0 hòa / 4 thua | 1 thắng / 0 hòa / 3 thua; 1 không có đối chứng |

## Kiểm chứng và thời gian

Đã phát lại độc lập 17 trận/164 ngày của bản được chọn bằng simulator trong snapshot coordinated-v2. Kiểm tra đủ điểm, xe/nhiên liệu, tồn kho, traffic, nguồn và fixture.

Planning + validation trung bình 9.414s/ngày, lớn nhất 22.812s. Có 0 ngày vượt ngân sách đã trừ khoảng đệm 3 giây. Thời gian này chưa gồm API.

Lượt `final-native-verify` tìm kiếm lại độc lập 5 trận; toàn bộ hash quan sát/hành động/kết quả khớp với lượt chính trên các ID đó.

Lượt lặp chạy riêng: 50 ngày, planning + validation trung bình 4.893s, lớn nhất 12.888s; 0 ngày vượt ngân sách đã trừ đệm 3 giây.

Sàng lọc chạy đồng thời trên các lõi vật lý khác nhau; thời gian sàng lọc chỉ phục vụ khám phá. Đọc điều kiện chạy của lượt cuối để phân biệt với đo đơn tiến trình. Work/seed cố định, không âm thầm đổi điểm theo wall clock.

Reference không có replay, cấu hình, số seed hoặc ngân sách CPU; chỉ kết luận so điểm với bảng đã cung cấp. Đây là bộ phát triển đã dùng, không chứng minh tổng quát hóa trên bản đồ chưa thấy.

## Bài học từ thử nghiệm

- Cả 17 fixture có tồn kho đủ cho mọi patrol ghé một lần/điểm. Giới hạn tồn kho không gây tranh chấp trên bộ này; phép ghép lại tuyến sau Beam hòa v3 ở cả năm ca sàng lọc.
- Oracle Pareto sửa được lỗi báo không khả thi ở truy vấn trung gian, nhưng biến thể chỉ thay oracle không tăng điểm trên bốn Practice đã sàng lọc và làm Mock Q18 giảm sáu phần.
- Tăng ngân sách tìm kiếm và thay heuristic trạng thái cuối ngày có thể làm mất loại hoặc vượt thời gian. Chỉ giữ phương án thắng trong ngày chưa bảo đảm điểm cả trận tăng.
- C++ được đo riêng ở cùng state/seed/số vòng. Mức tăng điểm của cấu hình mới đến từ thay đổi thuật toán, được báo tách khỏi mức tăng tốc backend.
- Chưa đổi cách chọn vai trò xe, chưa thử đối thủ tạo traffic và chưa thêm cơ chế ngắt planner theo deadline trong đợt này.

## Tệp và tái lập

- Nguồn/config/lệnh tái lập: `artifacts/research-next/r6-native-local16-meetings-all/`.
- Bảng điểm, nguồn của từng lượt: `artifacts/research-next/comparison.json`.
- Audit từng lượt: `artifacts/research-next/LABEL/audit.json`.
- Reference khóa theo mỗi lượt: `reference.json`; ảnh gốc: `refer/benchmark-by-id-20261110.png`.
- Mã phân tích: `experiments/legacy/audit_next.py`, `experiments/legacy/report_next.py`.

- Cấu hình CLI mới: `configs/portfolio-next-native.json`; cấu hình chỉ tăng tốc v3: `configs/archive/portfolio-v3-native.json`.
- Đo ngôn ngữ và kiểm chứng giữ nguyên policy: `docs/history/NATIVE_SEARCH_OPTIMIZATION.md`.

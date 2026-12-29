# Mục tiêu tăng hơn 100 phần trên Practice

Mốc đầu đợt là **5.923 phần**, tính từ phương án tốt nhất đã phát lại của từng map. Mục tiêu là **ít nhất 6.024 phần**. Tính Q01/Q02 một lần vì hai fixture trùng byte. Toàn bộ lượt tìm kiếm và replay chạy offline trên fixture Practice. [Mốc cố định](../../artifacts/research-practice-goal/baseline.json) · [Kết quả đã xác minh](../../artifacts/research-practice-goal/summary.json)

## Kết quả

Tổng điểm tăng **116 phần**, từ **5.923 lên 6.039**. Cả tám map khác nhau đều tăng điểm.

| Practice | Mốc đầu đợt | Tốt nhất đã phát lại | Tăng |
|---|---:|---:|---:|
| Q01/Q02 | 645 | 655 | +10 |
| Q03 | 722 | 735 | +13 |
| Q04 | 655 | 678 | +23 |
| Q06 | 806 | 815 | +9 |
| Q07 | 889 | 892 | +3 |
| Q08 | 731 | 743 | +12 |
| Q09 | 747 | 767 | +20 |
| Q10 | 728 | 754 | +26 |

## Các phép thử

- **Đổi đường giữa các điểm ghé đã có.** Tìm đường thay thế theo ngân sách thời gian và nhiên liệu, định giá mỗi lần đi vào đoạn có thể làm chậm các tuyến hai ngày sau. Thử đổi đường nhiều xe trong một ngày rồi phát lại tới cuối trận. Trên tám map, bước này giữ nguyên điểm và giảm số bước di chuyển bị mất do tắc nghẽn từ 3.522 xuống 3.111. Tổng thời gian di chuyển thực tế giảm 166 bước sau khi tính cả đường vòng. [Mã thử nghiệm](../../experiments/legacy/practice_traffic.py)
- **Tìm xuyên trận cho từng patrol.** Beam giữ nhiều điểm bàn giao cho một xe qua cả trận, phát lại các xe còn lại và lập lịch tanker khi cần. Từng xe có thể chọn lại cụm điểm ghé ở nhiều ngày liên tiếp. Giữ các phương án có điểm toàn trận cao hơn. [Mã thử nghiệm](../../experiments/legacy/practice_patrol_beam.py)
- **Phát thử ngày kế tiếp trước khi giữ ứng viên.** Từ mỗi phương án vào danh sách ngắn, chạy một lượt tìm kiếm nhẹ cho ngày sau trên giao thông sinh bởi chính phương án đó. Dùng điểm hai ngày để chọn nhánh và dùng lại phương án ngày kế tiếp đã mô phỏng. Khi có nhiều phương án đã lưu, beam có thể khởi tạo từ các tiền tố khác nhau. [Mã thử nghiệm](../../experiments/legacy/practice_rollout.py)
- **Tính tác động của cả đội lên ngưỡng tắc nghẽn.** Khi ghép tuyến, tính số lần các patrol dự kiến sẽ đi qua những ô bị đẩy qua ngưỡng đông hoặc tắc. Dùng số bước trễ này để chọn tổ hợp tuyến, rồi phát thử ngày tiếp theo với giao thông thật của tổ hợp. Lượt đầu đạt 677 trên Q04, 815 trên Q06 và 753 trên Q10. [Mã tính tác động](../../experiments/legacy/practice_forecast.py) · [Q04](../../artifacts/research-practice-goal/q04-directed.json) · [Q06](../../artifacts/research-practice-goal/q06-directed.json) · [Q10](../../artifacts/research-practice-goal/q10-directed.json)
- **Dùng thời gian dư để đợi tanker.** Với tuyến cần nạp giữa ngày, cho phép chèn một khoảng chờ tại biên lệnh còn đủ nhiên liệu. Trong 75 lần gọi bổ sung trên Q03, Q04, Q06 và Q09, 9 lần tìm được phương án khả thi. Cả bốn lượt hòa điểm khởi tạo. [Mã thử nghiệm](../../hexudon/tanker/tanker_elastic.py)

Phép đối chứng Q10 dùng cùng seed, độ rộng và số vòng. Beam từ phương án 728 ban đầu đạt **729**, beam từ phương án 728 đã giảm tắc nghẽn đạt **740**. Lượt phát thử ngày kế tiếp sau đó đạt **743**. [Đối chứng 729](../../artifacts/research-practice-goal/q10-traffic-control.json) · [Beam 740](../../artifacts/research-practice-goal/q10-traffic-beam.json) · [Replay 743](../../artifacts/research-practice-goal/q10-rollout.json)

Hàm tìm đường có trọng số bằng C++ cho cùng đường đi, thời gian, nhiên liệu và tập điểm nhặt trên các ma trận đã thử của tám map. Trên 25.512 cặp điểm, thời gian CPU của riêng giai đoạn xây ma trận giảm từ 1,59 giây xuống 0,48 giây. [Mã C++](../../hexudon/native/src/metric_paths.cpp) · [Test đối chiếu](../../tests/test_native_metric.py) · [Kết quả đo](../../artifacts/research-practice-goal/native-metric-parity.json)

Lượt chạy lại với cùng cấu hình trên Q03 và Q09, khởi tạo từ các phương án đã lưu tương ứng, đạt 735 và 767 phần. Bước tối ưu từng patrol tiếp tục đưa Q10 lên 754. [Replay Q03](../../artifacts/research-practice-goal/q03-directed-restart.json) · [Replay Q09](../../artifacts/research-practice-goal/q09-directed-restart.json) · [Replay Q10](../../artifacts/research-practice-goal/q10-polish-directed.json)

## Xác minh

Chạy từ thư mục dự án. Script kiểm tra SHA-256 của fixture, phát lại toàn bộ ngày của từng phương án bằng bộ mô phỏng coordinated-v2 đã khóa, rồi kiểm tra mã băm replay. Bộ mô phỏng xác minh đủ 90 ngày trên chín fixture, gồm Q02. Tất cả lựa chọn giữ nguyên hai tiêu chí về loại. Tổng điểm lấy phương án đã xác minh tốt nhất trên từng map và đo phần tăng so với mốc cố định.

Mỗi tệp kết quả lưu tham số, đường dẫn các phương án khởi tạo và SHA-256 của mã nguồn để chạy lại đúng cấu hình.

```bash
.venv/bin/python experiments/legacy/audit_practice_goal.py
.venv/bin/python -m pytest -q
```

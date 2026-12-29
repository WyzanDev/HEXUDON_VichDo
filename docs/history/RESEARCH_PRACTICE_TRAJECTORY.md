# Tối ưu xuyên ngày trên Practice

Q07 đạt **(15, 150, 888)**, hơn mốc 883 do người dùng báo **5 phần** và hơn lượt tốt nhất từng lưu trước thử nghiệm **29 phần**. Bộ mô phỏng đã khóa của coordinated-v2 phát lại đủ 10 ngày và khớp cả ba thành phần điểm. Các thử nghiệm trong báo cáo chạy Practice offline. [Phương án 888 và mã băm replay](/home/ubuntu/Documents/PROCON/artifacts/research-practice/q07-wide.json)

## So với Reference

Điểm xếp theo số loại toàn trận, tổng số loại theo ngày rồi đến số phần. Hai tiêu chí về loại đạt tối đa ở tất cả lượt trong bảng. Các cột số là phần. Cột cấu hình chung dùng beam rộng 6, 120 vòng ILS, 12 lần ghép đội, seed 20261111 và khởi tạo từ Adaptive. Cột tốt nhất lấy kết quả sau cả các lần tinh chỉnh từng bài. [Audit và dữ liệu từng lượt](/home/ubuntu/Documents/PROCON/artifacts/research-practice/summary.json) · [Reference 11/11 theo ID](/home/ubuntu/Documents/PROCON/refer/benchmark-by-id-20261111.json)

| Practice | Reference | Tốt nhất từng lưu trước thử nghiệm | Cấu hình chung | Tốt nhất đợt này | Δ mốc cũ | Δ Reference |
|---|---:|---:|---:|---:|---:|---:|
| Q01 | 599 | 625 | 644 | **644** | +19 | +45 |
| Q02 | — | 624 | 644 | **644** | +20 | — |
| Q03 | 624 | 687 | 722 | **722** | +35 | +98 |
| Q04 | 632 | 655 | 655 | **655** | 0 | +23 |
| Q06 | 721 | 768 | 805 | **805** | +37 | +84 |
| Q07 | 883 | 859 | 876 | **888** | +29 | +5 |
| Q08 | 695 | 714 | 728 | **728** | +14 | +33 |
| Q09 | 690 | 726 | 740 | **740** | +14 | +50 |
| Q10 | 714 | 727 | 727 | **727** | 0 | +13 |

Q02 có đầu vào trùng byte với Q01 và đã được phát lại với fixture Q02. Bảng Reference 11/11 thiếu dòng Q02. Tổng trên tám fixture khác nhau là **+148 phần** so với các mốc lịch sử và **+351 phần** so với Reference trong bảng. Cấu hình chung tăng **154 phần** so với Stage 3 Adaptive. [Các điểm đối chứng](/home/ubuntu/Documents/PROCON/artifacts/research-next/s3-adaptive-all/summary.json)

## Cơ chế và đối chứng

- Nếu giữ vị trí đầu ngày và giao thông của lượt Adaptive 852, tổng cận trên theo thời gian của Q07 là **865**. Cận đã nới ràng buộc nhiên liệu và loại. Trạng thái bàn giao quyết định khả năng vượt 883. [Chứng chỉ cận có điều kiện](/home/ubuntu/Documents/PROCON/artifacts/research-stage3/q07-conditional-bounds-20261111.json)
- Beam giữ nhiều trạng thái giữa các ngày. Mỗi trạng thái mang vị trí, nhiên liệu, lịch sử giao thông hai ngày và điểm tích lũy. Bộ tạo tuyến thử thêm đường đi có phụ phí tại các ô sát ngưỡng tắc. Giá phụ phí chỉ tác động thứ tự tìm đường. Bộ mô phỏng kiểm tra hành động theo chi phí thật. Mô hình mạng không gian–thời gian có tắc nghẽn nội sinh của Liu, Mirchandani và Zhou gợi ý cách đưa ảnh hưởng của tuyến hiện tại vào chi phí tương lai. [Mã beam](/home/ubuntu/Documents/PROCON/experiments/legacy/practice_trajectory.py) · [Nghiên cứu giao thông nội sinh](https://doi.org/10.1016/j.trc.2020.102675)
- Với tuyến patrol cố định, DP tìm lịch tanker trên trạng thái gồm bước thời gian, ô và tập patrol đã được tính một lần nạp. Lượt kiểm tra Q07 dùng bộ mô phỏng đầy đủ để xử lý nạp tự động và xác nhận tính khả thi. Thay riêng tanker trong planner theo ngày cho 854 với Adaptive và 845 với r9. Paper về rendezvous giữa UAV và xe sạc cung cấp tiền lệ cho việc giải bài toán hẹn bằng DP. [DP tanker](/home/ubuntu/Documents/PROCON/hexudon/native/src/tanker_timeline.cpp) · [Nghiên cứu lịch rendezvous](https://doi.org/10.1109/TAES.2025.3582746)
- Q07 từ khởi tạo trống đạt **877**. Cấu hình chung từ Adaptive đạt **876** ở cả hai mức phụ phí 0 và 3. Cấu hình khởi tạo từ lượt r9 đạt **885** và tái lập cùng mã băm. Tối ưu lại từ ngày 5 đạt **886**, rồi mở rộng beam với seed 20261114 đạt **888**. Lượt 888 dùng khoảng 223 giây tìm kiếm cả trận trong loạt chạy song song, sau khi đã có phương án khởi tạo. [Chuỗi thử nghiệm Q07](/home/ubuntu/Documents/PROCON/artifacts/research-practice/summary.json)

## Bước tiếp theo

Ưu tiên tối ưu lại cửa sổ hai hoặc ba ngày quanh các ngày ít bước. Chọn tuyến từ kho ứng viên bằng một bài toán nguyên giữ đủ loại và kiểm tra tanker, rồi tính giá mỗi ô đường theo số bước mà các tuyến ngày sau thực sự mất khi vượt ngưỡng tắc. Giữ nhiều điểm kết thúc có chi phí gần nhau để tìm trạng thái đầu ngày tốt. Đo riêng từng thay đổi trên Q04, Q10 và nhiều seed của Q07. [Phân rã tuyến bằng branch-cut-and-price cho Team Orienteering](https://doi.org/10.4230/OASIcs.ATMOS.2010.142)

## Tái lập Q07

Chạy từ thư mục dự án. Mỗi lệnh ghi điểm, chuỗi hành động, hash đầu vào và kết quả replay. So sánh `replay.trajectory_sha256` với các tệp trong audit.

```bash
fixture=benchmarks/comparison-v1/inputs/66bb1d31-0e5e-44b7-a5db-88cb20e31775.json
warm=runs/66bb1d31-0e5e-44b7-a5db-88cb20e31775/next-r9-sa-screen-seed20261108/result.json
out=artifacts/research-practice/reproduce

.venv/bin/python experiments/legacy/practice_trajectory.py --fixture "$fixture" --warm-run "$warm" \
  --output "$out/q07-885.json" --width 6 --iterations 120 --combinations 12 --toll 3 --seed 20261111
.venv/bin/python experiments/legacy/practice_trajectory.py --fixture "$fixture" --warm-run "$out/q07-885.json" \
  --output "$out/q07-886.json" --start-day 4 --width 12 --iterations 200 --combinations 18 \
  --toll 3 --diversity 1 --seed 20261113
.venv/bin/python experiments/legacy/practice_trajectory.py --fixture "$fixture" --warm-run "$out/q07-886.json" \
  --output "$out/q07-888.json" --width 18 --iterations 240 --combinations 24 \
  --toll 2 --diversity 2 --seed 20261114
```

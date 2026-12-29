# Sửa tuyến xuyên ngày trên Practice

Các phép thử dùng fixture Practice đã lưu và bắt đầu từ phương án offline tốt nhất của đợt trước cho từng map. Q01 và Q02 trùng đầu vào theo SHA-256. Lượt tìm kiếm tính Q01 một lần và phát lại phương án trên cả hai fixture. Mỗi kết quả được kiểm tra lại từ ngày đầu bằng bộ mô phỏng đã khóa của coordinated-v2. [Mốc trước đợt thử](RESEARCH_PRACTICE_TRAJECTORY.md) · [Dữ liệu và mã băm replay](../../artifacts/research-practice-window/summary.json)

## Kết quả

Hai tiêu chí về loại đạt tối đa trong tất cả các lượt. Các cột dưới đây ghi tổng số phần. Cột ghép dùng cùng quy trình trên cả tám map, chạy beam đối chứng rồi sửa tuyến giữ điểm kết thúc. Cột tốt nhất lấy điểm cao nhất từng map qua mọi lượt.

| Practice | Mốc cũ | Beam đối chứng | Giữ điểm cuối | Đổi điểm bàn giao | Ghép beam và sửa tuyến | Tốt nhất | Tăng |
|---|---:|---:|---:|---:|---:|---:|---:|
| Q01 | 644 | 645 | 644 | 644 | 645 | **645** | +1 |
| Q03 | 722 | 722 | 722 | 722 | 722 | 722 | 0 |
| Q04 | 655 | 655 | 655 | 655 | 655 | 655 | 0 |
| Q06 | 805 | 806 | 805 | 805 | 806 | **806** | +1 |
| Q07 | 888 | 888 | 888 | 888 | 888 | **889** | +1 |
| Q08 | 728 | 731 | 728 | 728 | 731 | **731** | +3 |
| Q09 | 740 | 742 | 746 | 747 | 745 | **747** | +7 |
| Q10 | 727 | 727 | 728 | 728 | 728 | **728** | +1 |
| **Tổng tăng** | | **+7** | **+7** | **+8** | **+11** | **+14** | |

- **Q09 đạt `(15, 150, 747)`.** Hai ngày cuối lần lượt tăng từ 39 lên 44 và từ 59 lên 61 phần. Chạy lại với cùng seed cho cùng mã băm replay. Bản giữ điểm cuối chỉ dùng đường ngắn nhất đạt 745 phần, so với 746 khi thêm đường có phụ phí. Bản có phụ phí cũng sinh thêm ứng viên. [Replay 747](../../artifacts/research-practice-window/q09-handoff.json) · [Lượt lặp](../../artifacts/research-practice-window/q09-repeat.json)
- **Q07 đạt `(15, 150, 889)`.** Beam rộng 16 giữ nguyên phương án hai ngày đầu. Ngày 7 tăng từ 48 lên 52 phần, bù mức giảm ở ngày 6 và 9. Hai lượt sửa tuyến bắt đầu từ phương án 889 đều hòa điểm. [Replay 889](../../artifacts/research-practice-window/q07-wide-b.json)
- **Q10 đạt `(15, 150, 728)`.** Sửa tuyến giữ điểm cuối tăng một phần ở ngày 4. Bản chỉ dùng đường ngắn nhất đạt 727. Q04 hòa 655 sau cả lượt beam rộng 12. [Replay 728](../../artifacts/research-practice-window/q10-window.json) · [Lượt Q04](../../artifacts/research-practice-window/q04-wide.json)

Đây là tối ưu ngoại tuyến từ phương án đã có. Bước sửa tuyến dùng khoảng 15–69 giây cho các lượt giữ điểm cuối ban đầu. Lượt đổi điểm bàn giao đạt 747 trên Q09 mất 167 giây. Thời gian thực đo chịu ảnh hưởng của tải chạy song song và từng cấu hình có ngân sách tìm kiếm riêng.

## Thuật toán

- **Giữ điểm kết thúc.** ILS sinh tuyến cho từng patrol, tính cả thời gian, nhiên liệu và các điểm ghé trên đoạn tới ô kết thúc đã lưu. Một lượt dùng thời gian di chuyển thật, lượt còn lại tăng giá tìm đường tại các ô có thể làm chậm tuyến của hai ngày tiếp theo. Tanker có thể được lập lịch lại với điểm kết thúc cố định.
- **Đổi điểm bàn giao.** ILS có thể chọn điểm kết thúc mới cho patrol. Ngày kế tiếp thử nối từ ô mới vào các vị trí đầu tuyến đã lưu, rồi giữ đuôi tuyến tới điểm kết thúc của ngày đó. Từng đề xuất được phát lại với nhiên liệu và tắc nghẽn thực tế. [Mã thử nghiệm](../../experiments/legacy/practice_window.py)
- **Chọn theo điểm toàn trận.** Sau mỗi thay đổi, mô phỏng lại từ ngày sửa đến hết trận. Khi tắc nghẽn làm một tuyến cũ vượt số bước, thử bỏ đoạn chờ hoặc rút ngắn giữa các điểm ghé. Chỉ nhận phương án có vector điểm toàn trận cao hơn theo thứ tự loại toàn trận, tổng loại từng ngày và tổng phần.

## Tái lập

Chạy từ thư mục dự án. Hai lệnh đầu dùng seed `20261115`, 90 vòng ILS, tối đa 8 lần thử phần trận còn lại mỗi xe và tối đa 2 lượt quét ngày.

```bash
.venv/bin/python experiments/legacy/practice_window.py \
  --fixture benchmarks/comparison-v1/inputs/aedebf80-4659-4b77-ae06-0aa2e272baa5.json \
  --warm-run artifacts/research-practice/suite-q09.json \
  --handoff --output /tmp/procon-q09-handoff.json

.venv/bin/python experiments/legacy/practice_window.py \
  --fixture benchmarks/comparison-v1/inputs/483dd871-8ccf-402d-971b-9f17c4615a8a.json \
  --warm-run artifacts/research-practice/suite-q10.json \
  --output /tmp/procon-q10-window.json

.venv/bin/python experiments/legacy/practice_trajectory.py \
  --fixture benchmarks/comparison-v1/inputs/66bb1d31-0e5e-44b7-a5db-88cb20e31775.json \
  --warm-run artifacts/research-practice/q07-wide.json \
  --start-day 2 --width 16 --iterations 260 --combinations 24 --toll 2 --diversity 2 \
  --seed 20261117 --output /tmp/procon-q07-wide-b.json
```

Dùng `--scale 0` để chạy biến thể chỉ dùng đường ngắn nhất. Đối chứng beam dùng `practice_trajectory.py` với `--width 5 --iterations 90 --combinations 10 --toll 3 --diversity 2 --seed 20261115` và cùng phương án khởi tạo. Các tệp kết quả ghi thời gian thực đo khi chạy song song và lưu tham số từng lượt.

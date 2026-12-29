# Hybrid-v1 so với portfolio-v15 trong refer/summary.json

Đây là đối chiếu kết quả đã lưu, không phải lượt benchmark mới với điều kiện bằng nhau. Trên 8 bài Practice trùng ID, hybrid thắng cả ba seed reference ở Q06, Q07, Q10; thua cả ba ở Q01, Q03, Q08; thắng một, thua hai ở Q04 và Q09.

## Phạm vi và cách đọc

- Reference là `portfolio-v15`: 13 case × 3 seed = 39 trận, gồm 8 Practice và 5 case synthetic.
- Hybrid-v1 có 17 ID, master seed `20261108`, lặp lại hai lần với cùng quỹ đạo. Hai lần lặp không phải hai seed độc lập.
- Seed reference: `0`, `1000003`, `2000006`. Các bộ ba số phần trong bảng theo thứ tự này.
- Điểm `(A,B,C)` ưu tiên từ trái sang phải: số loại toàn trận, tổng số loại theo ngày, tổng số phần. C tăng không bù được B giảm.
- Chỉ ghép theo ID có mặt trong cả hai bộ; không dùng Q02 thay thế Q01 dù chúng chia sẻ cấu trúc bản đồ.

## Điểm đã ghi nhận

| Practice | Hybrid-v1 (A,B,C) | Reference A,B | Reference C ở 3 seed | Hybrid thắng/hòa/thua |
| --- | --- | --- | --- | --- |
| Q01 | (20,198,578) | (20,200) | 601 / 602 / 568 | 0/0/3 |
| Q03 | (20,199,599) | (20,200) | 494 / 562 / 525 | 0/0/3 |
| Q04 | (20,200,591) | (20,200) | 604 / 603 / 573 | 1/0/2 |
| Q06 | (15,150,701) | (15,150) | 604 / 604 / 577 | 3/0/0 |
| Q07 | (15,150,781) | (15,150) | 639 / 639 / 637 | 3/0/0 |
| Q08 | (15,150,642) | (15,150) | 694 / 694 / 694 | 0/0/3 |
| Q09 | (15,150,646) | (15,150) | 636 / 666 / 663 | 1/0/2 |
| Q10 | (15,150,659) | (15,150) | 632 / 612 / 633 | 3/0/0 |

Tổng đối chiếu với từng seed reference: **11 thắng, 0 hòa, 13 thua**. Đây là 8 quỹ đạo hybrid so với 24 quỹ đạo reference, không phải 24 phép thử độc lập.

So với kết quả tốt nhất trong ba seed reference, hybrid thắng **3/8**, thua **5/8** bài. So với trung vị ba seed reference, kết quả cũng là 3 thắng, 5 thua. Lấy tốt nhất trong ba seed chỉ mô tả mức kết quả reference đã đạt, không phải đối chứng có số lượt tìm kiếm bằng nhau.

## Những điểm cần chú ý

- **Q01:** hybrid mất hai đơn vị ở tiêu chí B, nên thua cả ba seed reference.
- **Q03:** hybrid thu 599 phần, cao hơn cả ba reference 494/562/525, nhưng vẫn thua vì B=199 thay vì 200.
- **Q08:** cùng A/B, hybrid hụt 52 phần so với reference ở cả ba seed, khoảng 7,49%.
- **Q04 và Q09:** hybrid thắng một, thua hai seed; chưa thể gọi là thắng ổn định.
- **Q06, Q07, Q10:** so với reference tốt nhất, hybrid tăng lần lượt 97, 142, 26 phần, tương ứng 16,06%; 22,22%; 4,11%.

Cộng các thành phần trên 8 bài chỉ để chẩn đoán:

| Bộ kết quả | Tổng A | Tổng B | Tổng C |
| --- | ---: | ---: | ---: |
| Hybrid-v1 | 135 | 1347 | 5197 |
| Reference seed 0 | 135 | 1350 | 4904 |
| Reference seed 1000003 | 135 | 1350 | 4982 |
| Reference seed 2000006 | 135 | 1350 | 4870 |

Hybrid tăng số phần khoảng **5,66%** so với trung bình reference, nhưng thiếu ba đơn vị tổng số loại theo ngày. Đây không phải điểm xếp hạng chính thức gộp nhiều trận.

## Đối chiếu đầu vào và mô phỏng

Số đội, số xe và số ngày trong summary trùng nhau trên cả 8 bài: một đội, 10 ngày; 4–6 xe tùy bài. Reference summary không chứa đầy đủ bản đồ/cấu hình của 7 bài ngoài Q01, nên chưa xác nhận mọi tham số đầu vào giống hệt.

Riêng Q01 có `refer/result.json` với phương án từng ngày. Đã chạy lại đủ **10 ngày** bằng bản đồ đã khóa của comparison-v1 và simulator hiện tại. Trạng thái đầu khớp; toàn bộ hành động hợp lệ; trạng thái cuối, nhãn hiệu, số phần, điểm cộng dồn và lưu lượng từng ngày đều khớp reference. Điểm tái hiện là `(20,200,601)`. Đây là kiểm chứng offline, không phải xác nhận nộp server.

| Ngày Q01 | Hybrid: loại / phần | Reference seed 0: loại / phần |
| --- | --- | --- |
| day00 | 20 / 86 | 20 / 91 |
| day01 | 20 / 45 | 20 / 50 |
| day02 | 20 / 49 | 20 / 39 |
| day03 | 20 / 41 | 20 / 42 |
| day04 | 20 / 41 | 20 / 45 |
| day05 | 18 / 28 | 20 / 20 |
| day06 | 20 / 74 | 20 / 82 |
| day07 | 20 / 83 | 20 / 84 |
| day08 | 20 / 66 | 20 / 73 |
| day09 | 20 / 65 | 20 / 75 |

Ở day05, reference lấy đúng 20 phần thuộc đủ 20 loại, còn hybrid lấy 28 phần nhưng chỉ 18 loại. Hai solver đã có vị trí/nhiên liệu/giao thông khác nhau từ các ngày trước; bảng này không phải phép thử trên cùng trạng thái đầu day05.

## Ngân sách tính toán và giới hạn kết luận

- Hybrid trên 8 bài chung: trung bình **0,714s wall và 0,713s CPU/ngày**, 160 mẫu gồm hai lần lặp. Tìm kiếm cố định Beam width 4, depth 6, branch 6, ALNS 32 vòng; một tiến trình tìm kiếm.
- Reference metadata: ngân sách **3s/ngày, 4 thread**, CPU i7-12700H. Runtime trung bình **2,803s wall và 10,561s CPU/ngày** trên toàn bộ 13 case, gồm synthetic. Summary không có thống kê runtime riêng 8 bài chung.
- Máy, triển khai, harness, số luồng, seed, ngân sách và tập lấy trung bình khác nhau. Không thể diễn giải chênh lệch runtime thành mức tăng tốc do thuật toán.
- Log Q01 reference có `--horizon 2`, nhiều candidate lane và bước forecast. Hybrid-v1 hiện đánh giá trong ngày. Đây là hướng đáng đối chứng riêng; các log chưa chứng minh riêng horizon 2 gây ra kết quả tốt hơn.
- Năm case synthetic của reference chưa có lượt hybrid tương ứng; bảng này chưa đánh giá giao thông có đối thủ.
- Để so sánh công bằng hơn, cần chạy hai solver trên cùng input/simulator, cùng loại xe ban đầu, cùng ngân sách CPU hoặc thời gian và số luồng, với nhiều seed; giữ nhóm synthetic nhiều đội riêng.

Với kết quả hiện có, ưu tiên về chất lượng là bảo toàn độ phủ nhãn hiệu qua nhiều ngày ở Q01/Q03, rồi hiệu quả thu thập ở Q08. Chưa có bằng chứng từ phép đối chiếu này rằng cần huấn luyện model để đạt cải thiện đó.

## Nguồn

- `refer/summary.json`: reference portfolio-v15.
- `refer/result.json`: replay Q01 seed 0.
- `benchmarks/comparison-v1/summary.json`: hybrid-v1 đã khóa.
- `artifacts/research/hybrid-v1-vs-reference.json`: kết quả ghép ID, tổng, hash nguồn và kiểm chứng replay.

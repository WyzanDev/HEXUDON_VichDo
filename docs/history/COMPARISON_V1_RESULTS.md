# Kết quả so sánh baseline-v1 và hybrid-v1

**Kết luận:** hybrid-v1 thắng 15, hòa 0, thua 2 trên 17 ID, theo thứ tự chấm điểm lexicographic. Cả hai solver được chạy lại trong tiến trình mới và tái tạo cùng phương án/diễn tiến trên từng bài. Đây là benchmark offline có kiểm soát, chưa phải kết quả nộp server của hybrid-v1.

## Điều kiện chung

- Master seed: `20261108`; seed từng ngày suy ra từ master, game ID và ngày bằng SHA-256.
- Một cấu hình chung: `benchmarks/comparison-v1/config.json`.
- Cùng bản đồ, vị trí/nhiên liệu đầu, loại xe, tồn kho, lịch ngày, ngưỡng giao thông và simulator.
- Một xe tiếp nhiên liệu, ngưỡng 25%; Beam width 4/depth 6/branch factor 6; ALNS 32 vòng, tỷ lệ phá 20%.
- Lưu lượng đối thủ bằng 0; chia lưu lượng đúng số đội trong cấu hình, giống nhau giữa hai solver.
- Hai lần lặp độc lập cho mỗi solver: **68 lượt trọn trận, 656 phương án ngày hợp lệ**.
- Mỗi solver tự sinh các ngày sau từ hành động của mình. Không ép dùng trạng thái/giao thông tương lai của baseline.
- Thời gian tìm kiếm không quyết định số vòng; các hash tái lập không bao gồm thời gian đo và timestamp.

## Bảng điểm

`(A, B, C)` = loại toàn trận, tổng loại theo ngày, tổng phần. So từ trái sang phải.


| Nhóm        | Bài | Baseline       | Hybrid         | Kết luận | Hồ sơ hybrid                                                                            |
| ------------ | ---- | -------------- | -------------- | ---------- | ----------------------------------------------------------------------------------------- |
| Practice     | Q01  | (20, 199, 502) | (20, 198, 578) | Thua       | [result](../../runs/c57bfe4b-55ef-416f-893f-1ccaf86a8b87/hybrid-v1-seed20261108/result.json) |
| Practice     | Q02  | (20, 199, 502) | (20, 199, 581) | Thắng     | [result](../../runs/145bdf65-54f2-41ad-a0e0-29783efdf9b3/hybrid-v1-seed20261108/result.json) |
| Practice     | Q03  | (20, 199, 528) | (20, 199, 599) | Thắng     | [result](../../runs/ca50dfe3-0423-4c4d-be40-7520becda4cf/hybrid-v1-seed20261108/result.json) |
| Practice     | Q04  | (20, 200, 522) | (20, 200, 591) | Thắng     | [result](../../runs/83f54883-4731-472e-bec2-f36f161b1374/hybrid-v1-seed20261108/result.json) |
| Practice     | Q06  | (15, 150, 637) | (15, 150, 701) | Thắng     | [result](../../runs/764f35b8-83d2-45f8-99ef-8561a8ceeed3/hybrid-v1-seed20261108/result.json) |
| Practice     | Q07  | (15, 150, 733) | (15, 150, 781) | Thắng     | [result](../../runs/66bb1d31-0e5e-44b7-a5db-88cb20e31775/hybrid-v1-seed20261108/result.json) |
| Practice     | Q08  | (15, 150, 586) | (15, 150, 642) | Thắng     | [result](../../runs/777d23b7-18c9-498d-a2b0-fb5e6bcfd0d6/hybrid-v1-seed20261108/result.json) |
| Practice     | Q09  | (15, 150, 571) | (15, 150, 646) | Thắng     | [result](../../runs/aedebf80-4659-4b77-ae06-0aa2e272baa5/hybrid-v1-seed20261108/result.json) |
| Practice     | Q10  | (15, 148, 611) | (15, 150, 659) | Thắng     | [result](../../runs/483dd871-8ccf-402d-971b-9f17c4615a8a/hybrid-v1-seed20261108/result.json) |
| Mock offline | Q01  | (20, 200, 598) | (20, 199, 691) | Thua       | [result](../../runs/f06e9b26-9e6e-4401-b058-7bceaddf10cb/hybrid-v1-seed20261108/result.json) |
| Mock offline | Q02  | (20, 199, 604) | (20, 200, 690) | Thắng     | [result](../../runs/ca4f5676-4ee2-4b07-8503-7074e5489757/hybrid-v1-seed20261108/result.json) |
| Mock offline | Q03  | (20, 200, 628) | (20, 200, 752) | Thắng     | [result](../../runs/1addebd7-50bd-4536-8261-b6186b2a9569/hybrid-v1-seed20261108/result.json) |
| Mock offline | Q04  | (20, 200, 561) | (20, 200, 658) | Thắng     | [result](../../runs/087d9b9a-9cf5-4838-9fc1-ad49c36a7190/hybrid-v1-seed20261108/result.json) |
| Mock offline | Q05  | (15, 150, 810) | (15, 150, 865) | Thắng     | [result](../../runs/2dd1ab59-8954-4a8c-8400-2529e47cafa9/hybrid-v1-seed20261108/result.json) |
| Mock offline | Q06  | (15, 150, 676) | (15, 150, 776) | Thắng     | [result](../../runs/de0d6219-87b4-4ecb-ba65-14d640ec31a4/hybrid-v1-seed20261108/result.json) |
| Mock offline | Q11  | (16, 112, 261) | (16, 112, 298) | Thắng     | [result](../../runs/58924333-dcc6-491a-abe4-74b5fe82447f/hybrid-v1-seed20261108/result.json) |
| Mock offline | Q18  | (16, 109, 234) | (16, 112, 283) | Thắng     | [result](../../runs/004df232-875a-4ce9-92dd-81cbf8aa8e3b/hybrid-v1-seed20261108/result.json) |

## Hai ca thua cần giữ trong đánh giá

- Practice Q01: `(20,199,502)` → `(20,198,578)`.
- Mock Q01: `(20,200,598)` → `(20,199,691)`.

Số phần tăng nhưng tổng loại theo ngày giảm nên vẫn thua. Một phương án tốt hơn trên trạng thái đầu ngày hiện tại có thể đưa xe tới vị trí không thuận lợi cho ngày sau. Hybrid-v1 chưa có rollout nhiều ngày. Không thay đổi cấu hình/seed để loại bỏ hai kết quả này sau khi đã xem suite.

Practice Q02 chia sẻ cấu trúc với Q01 nhưng dùng seed con theo ID nên quỹ đạo tìm kiếm khác. 17 ID tương ứng 12 nhóm bản đồ; các con số trên mô tả từng ID được yêu cầu, chưa là kiểm định thống kê trên 17 bản đồ độc lập.

## Thời gian tính toán


| Solver      | Trung bình/ngày, hai lượt lặp | Lớn nhất/ngày | Mẫu |
| ----------- | ---------------------------------: | ---------------: | ---: |
| baseline-v1 |                             0.226s |           0.579s |  328 |
| hybrid-v1   |                             0.711s |           1.601s |  328 |

Thời gian trên chỉ đo solver; ghi file và kiểm chứng bổ sung được đo/lưu riêng. Hybrid sử dụng nhiều CPU hơn baseline. Đây không phải phép so sánh bằng CPU; không trì hoãn baseline để làm bằng thời gian. Mặc định API vẫn là baseline để giữ mốc đối chứng, hybrid có thể chọn qua `--solver hybrid`.

## Mã nguồn và cách tái lập

- [Cơ chế tái lập, cấu hình chung và giới hạn](../REPRODUCIBLE_COMPARISON.md).
- `versions/baseline-v1/` và `versions/hybrid-v1/`: nguồn, dependency lock và manifest riêng.
- `benchmarks/comparison-v1/inputs/`: 17 cấu hình đầu trận đã chụp.
- `benchmarks/comparison-v1/reproduce.py`: harness đã khóa, import mã snapshot bằng namespace riêng.
- `benchmarks/comparison-v1/summary.json`: bảng so sánh máy đọc được.
- `benchmarks/comparison-v1/expected-results.json`: hash và bộ điểm của lượt đầu để đối chiếu các lần tái lập sau.
- `benchmarks/comparison-v1/verification.json`: kiểm tra replay của cả 68 lượt. Đây là kiểm tra offline, không được ghi là server acceptance.

```bash
PYTHONHASHSEED=0 .venv/bin/python benchmarks/comparison-v1/reproduce.py
.venv/bin/python benchmarks/comparison-v1/reproduce.py --verify-only
```

Khi thay thuật toán hoặc cấu hình, tạo phiên bản/bundle mới thay vì sửa snapshot v1. Mỗi lần tái lập mới tạo thư mục lượt chạy mới, giữ nguyên dữ liệu trước đó.

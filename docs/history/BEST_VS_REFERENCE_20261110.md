# Kết quả tốt nhất so với Reference theo ID — 10/11/2026

> Đã có [kết quả thử nghiệm và so sánh mới](RESEARCH_NEXT_RESULTS.md), gồm backend C++. Nội dung bên dưới giữ mốc đánh giá trước đợt thử nghiệm này.

Kiểm tra lúc 2026-11-10T10:30:43.814+07:00. Đã ghép đủ 9/9 game ID trong [ảnh Reference](/home/ubuntu/Documents/PROCON/refer/benchmark-by-id-20261110.png). Điểm so theo thứ tự loại toàn trận → tổng loại theo ngày → tổng phần.

Kết quả tốt nhất đã ghi nhận: **7 thắng, 0 hòa, 2 thua**; còn thua Q07, Q10. Hai thành phần loại bằng nhau ở cả chín bài, nên chênh lệch dưới đây là chênh lệch phần.

| Bài Practice | Game ID | Ta tốt nhất đã ghi nhận | Reference trong ảnh | Chênh phần | So sánh |
| --- | --- | --- | --- | ---: | --- |
| Q01 | `c57bfe4b-55ef-416f-893f-1ccaf86a8b87` | (20, 200, 619) | (20, 200, 605) | +14 | Thắng |
| Q02 | `145bdf65-54f2-41ad-a0e0-29783efdf9b3` | (20, 200, 619) | (20, 200, 605) | +14 | Thắng |
| Q03 | `ca50dfe3-0423-4c4d-be40-7520becda4cf` | (20, 200, 656) | (20, 200, 654) | +2 | Thắng |
| Q04 | `83f54883-4731-472e-bec2-f36f161b1374` | (20, 200, 642) | (20, 200, 626) | +16 | Thắng |
| Q06 | `764f35b8-83d2-45f8-99ef-8561a8ceeed3` | (15, 150, 753) | (15, 150, 749) | +4 | Thắng |
| Q07 | `66bb1d31-0e5e-44b7-a5db-88cb20e31775` | (15, 150, 843) | (15, 150, 846) | -3 | Thua |
| Q08 | `777d23b7-18c9-498d-a2b0-fb5e6bcfd0d6` | (15, 150, 697) | (15, 150, 694) | +3 | Thắng |
| Q09 | `aedebf80-4659-4b77-ae06-0aa2e272baa5` | (15, 150, 700) | (15, 150, 693) | +7 | Thắng |
| Q10 | `483dd871-8ccf-402d-971b-9f17c4615a8a` | (15, 150, 697) | (15, 150, 708) | -11 | Thua |

Tổng phần trên chín ID: **6,226 so 6,180**, hơn **46 phần**. Q01/Q02 là cùng cấu hình nên tổng này đếm hai ID, không phải chín bài độc lập.

## Nguồn điểm tốt nhất

| Bài | Lượt chạy được chọn | Hồ sơ đã phát lại |
| --- | --- | --- |
| Q01 | research-v3-patrol-dp-smoke01-seed20261108 | [result.json](/home/ubuntu/Documents/PROCON/runs/c57bfe4b-55ef-416f-893f-1ccaf86a8b87/research-v3-patrol-dp-smoke01-seed20261108/result.json) |
| Q02 | research-v3-portfolio-v3-all01-seed20261108 | [result.json](/home/ubuntu/Documents/PROCON/runs/145bdf65-54f2-41ad-a0e0-29783efdf9b3/research-v3-portfolio-v3-all01-seed20261108/result.json) |
| Q03 | research-v3-portfolio-v3-all01-seed20261108 | [result.json](/home/ubuntu/Documents/PROCON/runs/ca50dfe3-0423-4c4d-be40-7520becda4cf/research-v3-portfolio-v3-all01-seed20261108/result.json) |
| Q04 | research-v3-portfolio-v3-all01-seed20261108 | [result.json](/home/ubuntu/Documents/PROCON/runs/83f54883-4731-472e-bec2-f36f161b1374/research-v3-portfolio-v3-all01-seed20261108/result.json) |
| Q06 | research-v3-bounded-master-reference01-seed20261108 | [result.json](/home/ubuntu/Documents/PROCON/runs/764f35b8-83d2-45f8-99ef-8561a8ceeed3/research-v3-bounded-master-reference01-seed20261108/result.json) |
| Q07 | research-v3-portfolio-v3-all01-seed20261108 | [result.json](/home/ubuntu/Documents/PROCON/runs/66bb1d31-0e5e-44b7-a5db-88cb20e31775/research-v3-portfolio-v3-all01-seed20261108/result.json) |
| Q08 | research-v3-portfolio-v3-all01-seed20261108 | [result.json](/home/ubuntu/Documents/PROCON/runs/777d23b7-18c9-498d-a2b0-fb5e6bcfd0d6/research-v3-portfolio-v3-all01-seed20261108/result.json) |
| Q09 | research-v3-bounded-master-reference01-seed20261108 | [result.json](/home/ubuntu/Documents/PROCON/runs/aedebf80-4659-4b77-ae06-0aa2e272baa5/research-v3-bounded-master-reference01-seed20261108/result.json) |
| Q10 | research-v3-portfolio-v3-all01-seed20261108 | [result.json](/home/ubuntu/Documents/PROCON/runs/483dd871-8ccf-402d-971b-9f17c4615a8a/research-v3-portfolio-v3-all01-seed20261108/result.json) |

## Phân biệt với một cấu hình solver

Cột tốt nhất chọn một lượt đầy đủ cho mỗi ID trong lịch sử; nguồn từng lượt nằm trong bảng trên. Đây là chọn sau khi xem kết quả, chưa phải một solver/cấu hình/seed chung tự đạt toàn bộ bảng.

Portfolio-v3 với một cấu hình lịch sử đã khóa (`portfolio-v3-all01`, seed theo game ID) so ảnh mới có **6 thắng, 0 hòa, 3 thua**: Q06 746 < 749, Q07 843 < 846, Q10 697 < 708. Q01 đạt 617 và Q02 đạt 619 trong lượt lịch sử này.

Quy tắc seed theo cấu hình vừa sửa mới được chạy đầy đủ cho Q01/Q02: cả hai đạt **(20, 200, 614)**, chênh Reference **+9 phần mỗi ID**. Các giá trị 619 trong bảng tốt nhất thuộc các lượt lịch sử. Chưa chạy lại đủ chín bài với quy tắc seed mới. [Kiểm chứng seed mới](/home/ubuntu/Documents/PROCON/artifacts/config-seed-v2-20261110/REPORT.md).

## Kiểm chứng và phạm vi

Đã rà 146 hồ sơ offline đầy đủ, phát lại độc lập 14 hồ sơ được chọn (140 ngày) bằng simulator trong snapshot đã khóa. Kiểm tra trạng thái đầu ngày, hành động hợp lệ, vị trí/nhiên liệu cuối ngày, loại/phần, tồn kho và traffic. Không tìm kiếm solver mới trong lần so sánh này.

Reference được đọc từ ảnh người dùng gửi; chưa có replay/cấu hình/máy/ngân sách CPU của Reference để xác nhận điều kiện thực nghiệm bằng nhau. Điểm của ta trong bảng là các lượt offline có thể phát lại; không gắn nhãn đã nộp server cho các trial chỉ chạy offline.

Ảnh mới chỉ cung cấp chín ID Practice. Không ghép điểm sang Mock Test dù có cùng số câu.

## Dữ liệu và tái lập

- [Reference nhập từ ảnh](/home/ubuntu/Documents/PROCON/refer/benchmark-by-id-20261110.json)
- [Bảng điểm và nguồn](/home/ubuntu/Documents/PROCON/artifacts/reference-by-id-20261110/summary.json)
- [Kết quả phát lại](/home/ubuntu/Documents/PROCON/artifacts/reference-by-id-20261110/verification.json)

```bash
.venv/bin/python experiments/legacy/compare_reference_by_id.py
```

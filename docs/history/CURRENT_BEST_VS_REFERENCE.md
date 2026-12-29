# Kết quả tốt nhất hiện tại so với Reference tốt nhất

> Đã có [kết quả thử nghiệm và so sánh mới](RESEARCH_NEXT_RESULTS.md), gồm backend C++. Nội dung bên dưới giữ mốc đánh giá trước đợt thử nghiệm này.

**Bảng cập nhật ngày 10/11/2026:** [kết quả tốt nhất gồm portfolio-v3 so với Reference mới theo ID](BEST_VS_REFERENCE_20261110.md). Phần dưới là snapshot lịch sử ngày 09/11, trước nghiên cứu portfolio-v3; dữ liệu gốc được giữ để tái lập các đối chứng cũ.

Ngày lập bảng: 09/11/2026. Điểm so theo thứ tự loại toàn trận → tổng loại theo ngày → tổng phần.

“Bản chốt tốt nhất” chọn một bộ điểm trọn trận thực tế giữa baseline-v1, hybrid-v1 và coordinated-v2. “Mọi thử nghiệm” tính thêm các biến thể phát triển đã phát lại kiểm tra. Hai cột là lựa chọn sau khi thấy kết quả; không đại diện cho một solver duy nhất tự biết chọn trước trận. Reference chọn bộ điểm tốt nhất trong các lượt đầy đủ cùng game ID.

## Practice

| Bài | Coordinated-v2 | Bản chốt tốt nhất | Mọi thử nghiệm tốt nhất | Reference tốt nhất | So Reference |
| --- | --- | --- | --- | --- | --- |
| Q01 | (20,200,609) | (20,200,609) | (20,200,609) | (20,200,602) | Thắng |
| Q02 | (20,200,603) | (20,200,603) | (20,200,603) | Chưa có | Chưa đối chiếu |
| Q03 | (20,200,630) | (20,200,630) | (20,200,643) | (20,200,562) | Thắng |
| Q04 | (20,200,627) | (20,200,627) | (20,200,630) | (20,200,604) | Thắng |
| Q06 | (15,150,717) | (15,150,717) | (15,150,733) | (15,150,604) | Thắng |
| Q07 | (15,150,797) | (15,150,797) | (15,150,808) | (15,150,639) | Thắng |
| Q08 | (15,150,666) | (15,150,666) | (15,150,675) | (15,150,694) | Thua |
| Q09 | (15,150,670) | (15,150,670) | (15,150,678) | (15,150,666) | Thắng |
| Q10 | (15,150,669) | (15,150,669) | (15,150,672) | (15,150,633) | Thắng |

## Mock Test — offline

| Bài | Coordinated-v2 | Bản chốt tốt nhất | Mọi thử nghiệm tốt nhất | Reference tốt nhất | So Reference |
| --- | --- | --- | --- | --- | --- |
| Q01 | (20,200,706) | (20,200,706) | (20,200,706) | Chưa có | Chưa đối chiếu |
| Q02 | (20,200,721) | (20,200,721) | (20,200,721) | Chưa có | Chưa đối chiếu |
| Q03 | (20,200,788) | (20,200,788) | (20,200,788) | Chưa có | Chưa đối chiếu |
| Q04 | (20,200,700) | (20,200,700) | (20,200,700) | Chưa có | Chưa đối chiếu |
| Q05 | (15,150,901) | (15,150,901) | (15,150,901) | Chưa có | Chưa đối chiếu |
| Q06 | (15,150,824) | (15,150,824) | (15,150,824) | Chưa có | Chưa đối chiếu |
| Q11 | (16,112,310) | (16,112,310) | (16,112,310) | Chưa có | Chưa đối chiếu |
| Q18 | (16,112,301) | (16,112,301) | (16,112,301) | Chưa có | Chưa đối chiếu |

## Nguồn của điểm cao nhất

| Nhóm | Bài | Solver/biến thể | Hồ sơ phương án |
| --- | --- | --- | --- |
| practice | Q01 | coordinated-v2 | [result](/home/ubuntu/Documents/PROCON/runs/c57bfe4b-55ef-416f-893f-1ccaf86a8b87/coordinated-v2-seed20261108/result.json) |
| practice | Q02 | coordinated-v2 | [result](/home/ubuntu/Documents/PROCON/runs/145bdf65-54f2-41ad-a0e0-29783efdf9b3/coordinated-v2-seed20261108/result.json) |
| practice | Q03 | attempt04 | [result](/home/ubuntu/Documents/PROCON/artifacts/coordinated-dev/attempt04/runs/ca50dfe3-0423-4c4d-be40-7520becda4cf/coordinated-attempt04/result.json) |
| practice | Q04 | attempt04 | [result](/home/ubuntu/Documents/PROCON/artifacts/coordinated-dev/attempt04/runs/83f54883-4731-472e-bec2-f36f161b1374/coordinated-attempt04/result.json) |
| practice | Q06 | attempt04 | [result](/home/ubuntu/Documents/PROCON/artifacts/coordinated-dev/attempt04/runs/764f35b8-83d2-45f8-99ef-8561a8ceeed3/coordinated-attempt04/result.json) |
| practice | Q07 | attempt04 | [result](/home/ubuntu/Documents/PROCON/artifacts/coordinated-dev/attempt04/runs/66bb1d31-0e5e-44b7-a5db-88cb20e31775/coordinated-attempt04/result.json) |
| practice | Q08 | attempt07 | [result](/home/ubuntu/Documents/PROCON/artifacts/coordinated-dev/attempt07/runs/777d23b7-18c9-498d-a2b0-fb5e6bcfd0d6/coordinated-attempt07/result.json) |
| practice | Q09 | attempt03 | [result](/home/ubuntu/Documents/PROCON/artifacts/coordinated-dev/attempt03/runs/aedebf80-4659-4b77-ae06-0aa2e272baa5/coordinated-attempt03/result.json) |
| practice | Q10 | attempt01 | [result](/home/ubuntu/Documents/PROCON/artifacts/coordinated-dev/attempt01.json) |
| mock_test | Q01 | coordinated-v2 | [result](/home/ubuntu/Documents/PROCON/runs/f06e9b26-9e6e-4401-b058-7bceaddf10cb/coordinated-v2-seed20261108/result.json) |
| mock_test | Q02 | coordinated-v2 | [result](/home/ubuntu/Documents/PROCON/runs/ca4f5676-4ee2-4b07-8503-7074e5489757/coordinated-v2-seed20261108/result.json) |
| mock_test | Q03 | coordinated-v2 | [result](/home/ubuntu/Documents/PROCON/runs/1addebd7-50bd-4536-8261-b6186b2a9569/coordinated-v2-seed20261108/result.json) |
| mock_test | Q04 | coordinated-v2 | [result](/home/ubuntu/Documents/PROCON/runs/087d9b9a-9cf5-4838-9fc1-ad49c36a7190/coordinated-v2-seed20261108/result.json) |
| mock_test | Q05 | coordinated-v2 | [result](/home/ubuntu/Documents/PROCON/runs/2dd1ab59-8954-4a8c-8400-2529e47cafa9/coordinated-v2-seed20261108/result.json) |
| mock_test | Q06 | coordinated-v2 | [result](/home/ubuntu/Documents/PROCON/runs/de0d6219-87b4-4ecb-ba65-14d640ec31a4/coordinated-v2-seed20261108/result.json) |
| mock_test | Q11 | coordinated-v2 | [result](/home/ubuntu/Documents/PROCON/runs/58924333-dcc6-491a-abe4-74b5fe82447f/coordinated-v2-seed20261108/result.json) |
| mock_test | Q18 | coordinated-v2 | [result](/home/ubuntu/Documents/PROCON/runs/004df232-875a-4ce9-92dd-81cbf8aa8e3b/coordinated-v2-seed20261108/result.json) |

## Kiểm chứng và giới hạn

- Đã phát lại 98 hồ sơ trận, 962 phương án ngày trước khi chọn điểm tốt nhất.
- Coordinated-v2 giữ nguyên nguồn và cấu hình đã chốt, seed 20261108. Mỗi ID có hai lần lặp độc lập, cùng phương án/diễn tiến; tám bài Practice cũ được dùng lại, Mock và Practice Q02 được chạy bổ sung.
- So với Reference trên 8 ID có đối chứng: 7 thắng, 0 hòa, 1 thua; 9 ID chưa có Reference. Các ca còn thua: practice/Q08.
- Coordinated-v2 trên Mock: 8 ID × 2 lần lặp, 148 phương án ngày hợp lệ. Tổng cả Practice và Mock là 34 trận / 328 ngày, tính hai lần lặp.
- Coordinated-v2 so với hybrid-v1 trên 17 bài: 17 thắng, 0 hòa, 0 thua.
- Reference đối chiếu đúng game ID. Những ID chưa có nằm trong cột “Chưa có”; không thay bằng câu cùng số hoặc các case synthetic. Số đội/giao thông có thể khác giữa Practice và Mock.
- Mock chạy offline với đóng góp lưu lượng đối thủ bằng 0, vẫn chia lưu lượng theo số đội trong cấu hình. Chưa phải điểm nộp Mock online hoặc xếp hạng thi đấu.
- Không dùng trạng thái tương lai đã lưu trong lúc giải; mỗi solver tự tạo diễn tiến sau từ hành động của mình. Không huấn luyện hoặc rollout ngày tương lai trong planner.
- Trial attempt01 có đủ bản đồ và phương án để phát lại điểm, nhưng không có snapshot nguồn solver. Nhãn nguồn từng điểm nằm trong bảng trên và JSON; dùng cột bản chốt nếu cần nguồn đã khóa.
- Không cộng từng thành phần tối đa từ nhiều trận. Số lần thử và ngân sách khác Reference, nên đây là bảng thành tích đã ghi nhận, không phải thử nghiệm bằng CPU hoặc kiểm định trên dữ liệu chưa nhìn thấy.

## Tệp và cách tái lập

- `benchmarks/coordinated-v2-mock/`: đầu vào, cấu hình, manifest và hai lượt chạy bổ sung đã khóa.
- `artifacts/current-best/summary.json`: toàn bộ điểm, solver, ID, nguồn và trạng thái đối chiếu.
- `artifacts/current-best/verification.json`: kết quả phát lại từng ứng viên.

```bash
PYTHONHASHSEED=0 .venv/bin/python benchmarks/coordinated-v2-mock/reproduce.py
PYTHONHASHSEED=0 .venv/bin/python benchmarks/coordinated-v2-mock/reproduce.py --verify-only
.venv/bin/python experiments/legacy/compare_current_best.py
```

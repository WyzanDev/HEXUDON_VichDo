# Kết quả nghiên cứu portfolio-v3

**Cập nhật Reference ngày 10/11/2026:** [đối chiếu mới theo đúng game ID](BEST_VS_REFERENCE_20261110.md). Portfolio-v3 ở một cấu hình lịch sử thắng 6/9, thua Q06/Q07/Q10; kết quả tốt nhất qua các thử nghiệm thắng 7/9, thua Q07/Q10. Các số liệu và đối chứng Reference bên dưới là kết quả lịch sử trước lần cập nhật này.

Cấu hình `portfolio-v3-all01`, seed `20261108`, hoàn thành 17/17 ID, 2 lượt / 34 trận được kiểm tra. Một cấu hình chung; không chọn biến thể sau khi thấy điểm riêng từng ID.

Điểm so theo loại toàn trận → tổng loại theo ngày → tổng phần. Simulator kiểm tra phương án hiện tại; benchmark cả trận là offline closed-loop với traffic đối thủ bằng 0.

| Nhóm | Bài | V2 chốt | Tốt nhất trước nghiên cứu¹ | Cấu hình mới | Reference tốt nhất | So Reference |
| --- | --- | --- | --- | --- | --- | --- |
| practice | Q01 | (20,200,609) | (20,200,609) | (20,200,617) | (20,200,602) | Thắng |
| practice | Q02 | (20,200,603) | (20,200,603) | (20,200,619) | — | Chưa có |
| practice | Q03 | (20,200,630) | (20,200,643) | (20,200,656) | (20,200,562) | Thắng |
| practice | Q04 | (20,200,627) | (20,200,630) | (20,200,642) | (20,200,604) | Thắng |
| practice | Q06 | (15,150,717) | (15,150,733) | (15,150,746) | (15,150,604) | Thắng |
| practice | Q07 | (15,150,797) | (15,150,808) | (15,150,843) | (15,150,639) | Thắng |
| practice | Q08 | (15,150,666) | (15,150,675) | (15,150,697) | (15,150,694) | Thắng |
| practice | Q09 | (15,150,670) | (15,150,678) | (15,150,697) | (15,150,666) | Thắng |
| practice | Q10 | (15,150,669) | (15,150,672) | (15,150,697) | (15,150,633) | Thắng |
| mock_test | Q01 | (20,200,706) | (20,200,706) | (20,200,714) | — | Chưa có |
| mock_test | Q02 | (20,200,721) | (20,200,721) | (20,200,732) | — | Chưa có |
| mock_test | Q03 | (20,200,788) | (20,200,788) | (20,200,818) | — | Chưa có |
| mock_test | Q04 | (20,200,700) | (20,200,700) | (20,200,725) | — | Chưa có |
| mock_test | Q05 | (15,150,901) | (15,150,901) | (15,150,925) | — | Chưa có |
| mock_test | Q06 | (15,150,824) | (15,150,824) | (15,150,838) | — | Chưa có |
| mock_test | Q11 | (16,112,310) | (16,112,310) | (16,112,322) | — | Chưa có |
| mock_test | Q18 | (16,112,301) | (16,112,301) | (16,112,298) | — | Chưa có |

¹ Cột lịch sử là best-of sau khi quan sát kết quả các trial cũ; không phải một solver tự chọn trước trận.

## Chất lượng, ngân sách và tái lập

- So v2: {'wins': 16, 'ties': 0, 'losses': 1, 'unavailable': 0}; so lịch sử: {'wins': 16, 'ties': 0, 'losses': 1, 'unavailable': 0}; so Reference: {'wins': 8, 'ties': 0, 'losses': 0, 'unavailable': 9}.
- Trên 8 bài có Reference: 5595 so 5004 phần, chênh +591 (11.811%). Chỉ diễn giải tổng phần cùng với các tiêu chí loại ở bảng.
- 328 ngày: lập kế hoạch trung bình 6.742s, lớn nhất 17.316s; planning + validation lớn nhất 17.319s. CPU: parent process plus completed native child processes.
- Giới hạn 30.0s: 160 ngày, planning + validation lớn nhất 17.319s; còn 12.681s trước deadline theo phép đo offline.
- Giới hạn 45.0s: 168 ngày, planning + validation lớn nhất 16.771s; còn 28.229s trước deadline theo phép đo offline.
- Tái lập từ tiến trình mới: khớp toàn bộ quan sát, hành động và kết quả ngày. Hash không bao gồm thời gian chạy hoặc diagnostics.

Nguồn baseline/v1/v2 và fixture khóa giữ nguyên. Các bundle mới lưu source, config, search, native source/hash và lệnh tái lập. Audit phát lại với simulator trong snapshot v2; không chỉ tin điểm planner tự báo.

## Các phép thử thành phần

| Trial | Phạm vi hoàn thành | Q01 | Q08 | Ghi chú |
| --- | --- | --- | --- | --- |
| swapco-smoke01 | 2 trận | (20,200,611) | (15,150,672) | SWAP* + cluster DP |
| route-master-smoke01 | 2 trận | (20,198,611) | (15,150,687) | Master đầu; mất loại Q01 |
| enriched-master-smoke01 | 2 trận | (20,200,615) | (15,150,683) | Tiền tố cứu loại |
| bounded-master-reference01 | 8 trận | (20,200,616) | (15,150,683) | Đủ 8 Reference |
| patrol-dp-smoke01 | 2 trận | (20,200,619) | (15,150,679) | DP cả tuyến |
| fragment-dp-smoke01 | 2 trận | (20,200,612) | (15,150,683) | DP đoạn cố định lịch |
| multistart-master-smoke01 | 2 trận | (20,200,611) | (15,150,688) | Ba điểm khởi đầu |
| route-beam-smoke01 | 2 trận | (20,200,613) | (15,150,685) | Beam thưởng/tài nguyên |
| terminal-access-smoke01 | 2 trận | (20,200,612) | (15,150,691) | Tiêu chí tiếp cận cuối ngày |
| portfolio-v3-smoke01 | 2 trận | (20,200,617) | (15,150,697) | Bản kết hợp |
| coordinated-budget-control01 | 2 trận | (20,200,617) | (15,150,675) | V2: 768 vòng ALNS, 36 phương án khởi tạo phủ loại |

Lượt `priced-master-reference01` chỉ hoàn thành ba bài rồi lỗi watchdog tại Q06; không tính là lượt đủ tám bài. Các lượt helper cũ trước khi có work cap không có bảo đảm chặn khối lượng tương tự bản mới. Không suy ra đóng góp riêng từng thành phần chỉ từ smoke hai bài; chúng có tương tác và làm quỹ đạo ngày sau thay đổi.

Đối chứng v2 tăng ngân sách dùng cùng seed 20261108, fixture, vai trò và threshold; chỉ tăng vòng ALNS/khởi tạo. Q01 bằng bản kết hợp ở 617 phần, Q08 đạt 675 so 697. Đây là đối chứng trên hai bài, chưa phải kết luận về mọi cách cấp ngân sách cho v2 hoặc đóng góp nhân quả riêng của từng paper. Không coi số vòng là ngân sách CPU bằng nhau.

## Giới hạn của kết luận

Chưa có đối chứng Reference cho Mock/Q02. Reference dùng máy, seed, số biến thể và ngân sách CPU khác; đây là so điểm với kết quả tốt nhất đã cung cấp, không phải đối chứng cùng CPU. Ngân sách đo chưa gồm latency mạng hoặc traffic thực tế của đối thủ. Các bài đã được dùng phát triển; không khẳng định tổng quát hóa trên bài chưa thấy.

Mọi mức tăng đều là số đo, không phải bảo đảm tối ưu hoặc cam kết điểm thi. Phương pháp/DOI và mức đã đọc: [nghiên cứu](/home/ubuntu/Documents/PROCON/docs/history/RESEARCH_FOR_REFERENCE_BREAKTHROUGH.md). Cấu hình chi tiết: [thuật toán](/home/ubuntu/Documents/PROCON/docs/PORTFOLIO_V3_ALGORITHM.md).

## Điểm tốt nhất đã ghi nhận khi tính cả trial

Các trường hợp dưới đây có một nguồn khác tốt hơn cấu hình chung. Đây là lựa chọn sau khi đã biết kết quả, không phải kết quả của một bộ chọn solver tự biết trước trận. Chọn nguyên bộ điểm của một trận hợp lệ, không trộn các thành phần điểm.

| Nhóm | Bài | Cấu hình chung | Tốt nhất đã ghi nhận | Nguồn |
| --- | --- | --- | --- | --- |
| practice | Q01 | (20,200,617) | (20,200,619) | [patrol-dp-smoke01](/home/ubuntu/Documents/PROCON/runs/c57bfe4b-55ef-416f-893f-1ccaf86a8b87/research-v3-patrol-dp-smoke01-seed20261108/result.json) |
| practice | Q06 | (15,150,746) | (15,150,753) | [bounded-master-reference01](/home/ubuntu/Documents/PROCON/runs/764f35b8-83d2-45f8-99ef-8561a8ceeed3/research-v3-bounded-master-reference01-seed20261108/result.json) |
| practice | Q09 | (15,150,697) | (15,150,700) | [bounded-master-reference01](/home/ubuntu/Documents/PROCON/runs/aedebf80-4659-4b77-ae06-0aa2e272baa5/research-v3-bounded-master-reference01-seed20261108/result.json) |
| mock_test | Q18 | (16,112,298) | (16,112,301) | [coordinated-v2](/home/ubuntu/Documents/PROCON/runs/004df232-875a-4ce9-92dd-81cbf8aa8e3b/coordinated-v2-seed20261108/result.json) |

Chi tiết đủ 17 ID và nguồn/config tương ứng: [best-recorded.json](/home/ubuntu/Documents/PROCON/artifacts/research-v3/best-recorded.json). V2 vẫn là lựa chọn tốt nhất đã đo cho đúng fixture Mock Q18; không suy kết quả đó sang traffic đối thủ thực tế.

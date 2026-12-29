# Thí nghiệm tiếp theo: thuật toán tìm kiếm và các đối chứng

Phạm vi: chỉ offline, không gọi API/nộp server. Practice Q02 được loại theo hash fixture vì trùng Q01; bộ đầy đủ còn 16 bài, 154 ngày. Practice so Reference ngày 10/11/2026; Mock so cấu hình chung đã lưu trước đợt này (`r6-native-local16-meetings-all`), đồng thời báo thêm mức tốt nhất lịch sử trước đợt nghiên cứu khi cần.

## Những thay đổi đã triển khai để thử

| Nhóm | Cờ | Thay đổi thực tế |
|---|---|---|
| DP Select | `patrol_select_orders`, `patrol_select_width`, `patrol_select_keep` | Dùng DAG theo thứ tự điểm, DP chọn dãy con dưới hai tài nguyên. Tập pickup gồm điểm nhặt dọc đường. Thử các hoán vị, giữ điểm chưa được chọn trong thứ tự và cập nhật thứ tự khi cải thiện. Cắt theo width/work nên là heuristic, không phải chứng nhận tối ưu tổng quát. |
| ALNS | `alns_acceptance`, `alns_temperature` | So chính sách cũ với simulated annealing/threshold/record-to-record. Chế độ mới không nhận trạng thái giảm hai mức phủ brand so current. Best được lưu riêng. |
| ALNS thích ứng | `alns_weight_decay`, `alns_adaptive_destroy` | Giảm ảnh hưởng lịch sử trong trọng số; tăng mức phá khi tìm kiếm lâu không cải thiện. Không có model được huấn luyện. |
| Beam dự báo | `beam_forecast`, `beam_quota` | Trong shortlist tối đa bốn lần width, thử tiếp vài cạnh theo mật độ phần thưởng để xếp tiền tố; quota theo điểm cuối giữ đa dạng. Phần dự báo chỉ dùng tài nguyên và roads hiện tại, không dùng quan sát ngày mai. Work dự báo được ghi riêng. |
| Rollout | `lookahead_strength`, `lookahead_horizon`, `lookahead_state_diversity` | Chính sách tiếp diễn mạnh hơn bằng coordinated/native ALNS; hỗ trợ nhiều ngày và chữ ký vị trí+nhiên liệu. Chỉ dùng trạng thái mô phỏng và lịch step đã biết. |
| Nhiều lần nạp mới | `rendezvous_width`, `rendezvous_keep`, `rendezvous_service_points` | Beam theo thời gian trên lịch tanker cố định, có điểm hẹn mới và chờ tới tanker. Tính nạp trong lúc đang di chuyển theo đúng quy tắc simulator. Chưa sửa chung tuyến tanker. |
| Vai trò | `planner.role_policy`; evaluator `--role-policy`, `--refuelers` | So tanker đầu tiên, tanker cuối, tanker gần trung tâm các vị trí xuất phát; thử không tanker. Không chọn bằng game ID hay điểm Reference. |
| Portfolio đối chứng | `alns_legacy_seed`, `beam_portfolio` | Giữ thêm ứng viên từ ALNS/Beam cũ trước bước mới, đo riêng chi phí tìm kiếm tăng thêm. |

Các phép đổi hậu xử lý đều kiểm tra lại bằng simulator cả đội trước khi nhận. Giữ nguyên fixture, luật di chuyển, nguồn dữ liệu cũ và quy tắc seed theo cấu hình bản đồ. Các cờ mới mặc định tắt; chính sách legacy của ALNS giữ nguyên cách dùng RNG.

## Thiết kế thí nghiệm

1. Các đối chứng tăng width, số lượt local và restart chạy trên cùng tập sàng lọc Q03/Q07/Q10 Practice và Mock Q18. Những phép này thay ngân sách tính toán, không được gọi là cải tiến miễn phí.
2. Các thuật toán mới được thử riêng trước khi kết hợp. DP Select, rollout, vai trò và nhiều lần nạp có phạm vi sàng lọc ghi rõ trong từng `reproduce-command.json`; không suy kết quả một bài thành toàn bộ bộ dữ liệu.
3. Nguồn Python/C++ và search config được khóa bằng `freeze_study.py` trước khi chạy. Tiến trình thử chỉ nhập từ snapshot của mình; thay đổi mã đang phát triển không đổi một lượt đang chạy.
4. `evaluate_parallel.py` chia các fixture độc lập lên các lõi CPU vật lý. Tất cả dùng **cùng cấu hình và seed**; không chọn solver tốt nhất sau khi xem điểm riêng từng ID. Aggregate giữ liên kết đến component, nguồn/hash và lệnh tái lập tuần tự.
5. Thời gian sàng lọc có tải chạy đồng thời. Final cần báo điều kiện này, kiểm tra ngân sách planning+validation, và lặp lại các ca biên để phân biệt tăng điểm với hiệu ứng thời gian máy.
6. Các cấu hình đã lộ mất brand/không đạt mục tiêu được dừng đợt full sớm; các trận hoàn chỉnh vẫn giữ, trận dở có trạng thái failed/interrupted. Không tính chúng là đã chạy đủ 16 bài.

## Kiểm chứng

- DP Select được so với liệt kê toàn bộ dãy con trên bài nhỏ, có phần thưởng nhặt dọc đường.
- Test tổng hợp nhiều lần nạp buộc patrol ghé các cơ hội nạp mới và chờ để lấy đủ ba điểm với bình chỉ đủ hai bước; phương án được phát lại bằng simulator.
- Test chấp nhận ALNS kiểm tra thứ tự phủ brand và ngưỡng mất phần.
- Full test suite hiện có được chạy sau thay đổi; kết quả cuối và số lượng test phải lấy từ lần kiểm tra cuối đợt.
- Audit trận sử dụng simulator trong snapshot coordinated-v2 độc lập với helper tìm kiếm mới, kiểm tra điểm, vị trí/nhiên liệu, tồn kho, traffic, seed và hash toàn diễn tiến.

## Tệp theo dõi

- `artifacts/research-stage2/comparison.json`: bảng đối chứng theo từng cấu hình; các lượt chưa đủ được đánh dấu incomplete.
- `artifacts/research-stage2/old-mock-best.json`: mức tốt nhất trước đợt thử nghiệm ở từng Mock, kèm nguồn và phát lại. Đây là mốc lịch sử best-of, không phải một solver chung.
- `artifacts/research-next/r8-*` đến `r14-*`: snapshot, config, kết quả và lệnh tái lập của từng lượt. Các thư mục component của đợt parallel là các phần của cùng cấu hình, không phải các biến thể riêng.

Tài liệu này mô tả phép thử; không thay báo cáo kết quả cuối và không chứng minh tổng quát hóa trên bản đồ chưa thấy.

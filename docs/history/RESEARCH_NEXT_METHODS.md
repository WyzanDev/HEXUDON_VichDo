# Các biến thể thử nghiệm sau v3

Nguồn/config được chụp riêng theo từng lượt dưới `artifacts/research-next/`. Các cờ mới mặc định tắt; cấu hình portfolio-v3 đã chốt không tự bật những thử nghiệm này.

| Cờ tìm kiếm | Thay đổi thực tế | Giới hạn |
|---|---|---|
| `pareto_routes` | Label-setting chính xác theo thời gian/nhiên liệu, cache từng nguồn; thay oracle khi đường nhanh nhất không đáp ứng nhiên liệu | Không tối ưu phần thưởng dọc đường; giới hạn theo số step hiện tại và dung lượng bình |
| `beam_pareto_edges` | Beam có thể chọn nhiều cạnh Pareto trung gian thay cho hai cực trị | Giữ tối đa số cạnh được cấu hình; Beam vẫn cắt theo width/work |
| `post_beam_master` | Đưa cả các tuyến Beam hợp lệ chưa thắng khi xét riêng vào kho, ghép lại; lặp nếu có cải thiện | Lịch tanker cố định trong từng phép ghép; không phải pricing LP chính xác |
| `master_terminal` | Kernel C++ xét đúng tiêu chí access cuối ngày của bộ chọn ngoài | Tối ưu trong pool giữ lại khi không cutoff, không tối ưu toàn trò chơi |
| `refuel_points` | Bổ sung các ô trên đường tiếp cận và các điểm ăn gần để chọn cuộc hẹn | Vẫn là heuristic cục bộ, chưa tối ưu chung mọi cuộc hẹn |
| `beam_all_refuel_prefixes` | Thử viết lại đuôi sau nhiều lần nạp đã quan sát, thay vì chỉ lần đầu | Không giả định các lần nạp mới; mọi phương án phải qua simulator |
| `tail_reposition_rounds` | Dùng step chờ cuối tuyến để tới điểm ăn/vị trí có access tốt hơn | Có thể làm ngày sau mất loại dù điểm ngày hiện tại không giảm; đã ghi nhận regression |
| `lookahead_candidates`, `lookahead_slack` | Giữ vài kế hoạch có vị trí cuối khác nhau, dùng coordinated rẻ để mô phỏng thêm một ngày | Dự báo own-team traffic hoặc giữ roads nếu thiếu history; không dùng quan sát tương lai thật, không bảo đảm điểm cả trận |
| `patrol_local_iterations` | Ruin/repair và 2-opt riêng từng patrol dưới lịch tanker cố định | Chỉ chấp nhận sau full simulator; chưa phải tối ưu chính xác tuyến orienteering |

Biến thể tăng width/keep/restarts được đo riêng; tăng số vòng không được mô tả là một cải tiến thuật toán miễn phí hoặc ngân sách CPU bằng nhau.

## Các bảo đảm được kiểm tra

- Oracle Pareto được so với Dijkstra trên đồ thị mở rộng `(ô,nhiên liệu)` ở bản đồ ngẫu nhiên nhỏ; có ví dụ thật Q08 `(37 step,40 nhiên liệu)` mà oracle cũ bỏ sót.
- Master có access được so với liệt kê mọi tổ hợp trên các pool ngẫu nhiên nhỏ; điểm access gồm chi phí local cộng min theo brand trên toàn đội, không cộng sai thành các chi phí độc lập.
- Beam chấp nhận số cạnh biến thiên; test chứng minh có thể chọn cạnh trung gian khi hai cực trị đều không khả thi.
- Rollout có test nhiều ngày, vị trí bàn giao khác nhau, dùng lịch step đã biết và trạng thái do mô phỏng tạo ra; ngày cuối không rollout.
- Mọi phép sửa tuyến được kiểm tra lại bằng simulator cả đội. Bộ audit độc lập dùng simulator trong snapshot coordinated-v2 cho các trận hoàn chỉnh.

Không suy từ bảo đảm tính đúng mô phỏng/khả thi sang bảo đảm tăng điểm cả trận. Chấp nhận một phương án tốt hơn trong ngày có thể đổi quỹ đạo và làm giảm điểm những ngày sau.

## Phát hiện từ bộ fixture

Cả 17 fixture đều có tồn kho tối thiểu tại mỗi điểm không nhỏ hơn số patrol khi dùng một tanker. Do mỗi patrol lấy tối đa một phần/điểm/ngày, tồn kho không gây tranh chấp giữa patrol trên bộ này. Tuyến vẫn liên quan qua độ phủ brand, lịch tanker và trạng thái qua ngày. Đây là đặc điểm bộ dữ liệu, không phải giả định chung của đề.

Nguồn số liệu: `artifacts/research-next/stock-structure.json`. Điều này giải thích vì sao phép ghép lại tuyến có thể hữu ích trên bài stock thấp nhưng không tạo lợi ích tương ứng ở nhiều fixture hiện tại; kết quả thử nghiệm vẫn là bằng chứng quyết định.

Nguồn thuật toán liên quan đã đối chiếu trong `docs/history/NEXT_IMPROVEMENT_RESEARCH.md`: BOA*, column generation/branch-and-price cho TOP, ALNS với đồng bộ tiếp nhiên liệu và rollout của Bertsekas. Các điều chỉnh trong kho mã không được gắn bảo đảm tối ưu của paper gốc.

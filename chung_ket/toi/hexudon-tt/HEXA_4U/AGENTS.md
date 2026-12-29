# Quy tắc làm việc

- Nhánh này ưu tiên CLI practice BTC và V5.5 Portfolio. Tính năng tạo host/LAN thuộc giai đoạn sau.
- Mã CLI nằm ở `src/hexudon_cli`; solver mặc định ở `src/hexudon_solver`; kiểm thử ở `tests`.
- Không đưa token, header Authorization, bản đồ/trận riêng hay kết quả thực của người dùng vào Git, log hoặc fixture công khai. Kiểm thử mạng chỉ dùng server giả trên loopback và credential tổng hợp.
- Xác nhận board là practice trước khi chọn xe hoặc nộp. Một kết quả gửi `unknown` phải được giữ trong journal; không tự acknowledge hoặc gửi lại.
- Ngoại lệ: bộ công cụ thủ công `room/` (get/sol/send) dùng được cho cả trận thật vì người dùng tự chạy từng lần gửi. `send.py` luôn replay kiểm tra lời giải và xác nhận ngày trên server ngay trước POST, gửi đúng một lần, không tự thử lại. `config.json`, `state.json`, `answer/`, `logs/` trong `room/` không được commit.
- Giữ replay kiểm tra toàn đội dùng chung; không tin điểm do solver tự khai. So điểm theo thứ tự: brand toàn trận, tổng brand/ngày, servings, rồi thời gian phản hồi.
- Trước khi tuyên bố solver tốt hơn hoặc thay mặc định, làm theo `BENCHMARK_PROTOCOL.md` và cập nhật `PROJECT_STATUS.md`. Giữ lại các kết quả thua và giới hạn.
- Mã sản phẩm được viết bởi GPT-6.1 Sol khi có thể (từ 2026-11-15, không dùng Luna nữa); agent chính thiết kế, review và chạy kiểm thử theo yêu cầu của chủ dự án.

# HEXUDON CLI + solver

Công cụ dòng lệnh gọn để giải và nộp trận **practice** qua API HEXUDON. Nhánh này gồm CLI, solver V5.5 Portfolio, replay dùng chung và kiểm thử; giao diện cũ và các bản nghiên cứu được giữ trong lịch sử các nhánh khác.

## Cài đặt

Cần Python 3.10+:

```powershell
python -m pip install .
hex --help
```

Solver mặc định biên dịch mã C++ khi chạy lần đầu và lưu bản build trong cache của người dùng. Cần `g++` hoặc `clang++` hỗ trợ C++20; Windows cần header `nlohmann/json.hpp`, Linux cần thư viện phát triển `json-c` và `libcurl`. Có thể dùng solver riêng theo giao thức trong [hướng dẫn API](docs/BTC_API_REFERENCE.md).

## Cấu hình một lần

Tạo profile practice cho BTC và trỏ đến **file token văn bản thuần** trên máy. Thay các phần trong `<...>` bằng giá trị của bạn:

```powershell
hex profile add btc --base-url <BTC_URL> --mode practice --game <GAME_ID>
hex auth set -p btc --token-file <TOKEN_FILE>
```

Có thể dùng lại profile `btc` với ID trận khác qua `--game`. Không ghi token vào mã nguồn, lịch sử lệnh hay Git.

## Các lệnh chính

```powershell
hex run --game <GAME_ID> --target btc --types 0,0,0,1
hex score --game <GAME_ID> --target btc
```

`run` tiếp tục từ trạng thái hiện tại: chọn xe nếu cần, gọi solver và nộp từng ngày. `--types` chỉ là ví dụ cho đội có bốn xe; `0` là tuần tra, `1` là tiếp nhiên liệu. CLI sẽ xác nhận trước khi chạy; dùng `--yes` để xác nhận toàn bộ lượt practice trong script không tương tác.

Để nộp file plan một ngày đã có sẵn:

```powershell
hex submit <PLAN.json> --game <GAME_ID> --target btc
```

`--target` cũng nhận URL HTTPS hoặc địa chỉ loopback; khi chưa có profile khớp, truyền thêm `--token-file <TOKEN_FILE>`. Kết nối host LAN sẽ được hoàn thiện ở giai đoạn sau. Token được gắn với đích của nó. `--solver <MANIFEST.json>` chọn solver khác; bỏ tùy chọn này để dùng portfolio đi kèm. `--json` dành cho chương trình hoặc agent.

Sau mỗi lượt gửi, CLI giữ biên nhận. Nếu kết quả không rõ, nó dừng và hiển thị thông tin kiểm tra; không tự gửi lại. CLI chỉ tự chạy/nộp khi server xác nhận trận là practice.

## Phạm vi và bằng chứng

Bộ giải được tách từ V5.5 Portfolio tại commit `51cfb73192f9cd3aa277d58ae5e812883f135510`. V5.5 là một baseline mạnh có bằng chứng thực nghiệm, nhưng chưa thắng V5.4 trên mọi map; xem [kế hoạch kiểm chứng](BENCHMARK_PROTOCOL.md). Luồng CLI mới được kiểm qua API giả lập cục bộ và chưa được xác nhận bằng một lần nộp lên BTC thật.

Tính năng tạo host LAN được để ở giai đoạn sau; xem [danh sách công việc](IMPLEMENTATION_CHECKLIST.md).

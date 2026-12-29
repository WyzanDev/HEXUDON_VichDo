# Snapshot cấu hình HEXUDON ngày 14/11/2026

API `GET /api/game/config` trả HTTP 200 cho cả 13 ID được cung cấp trong khoảng 00:17:03–00:17:07 (UTC+7). [Danh sách ID](games.json) chia theo Practice và Mock. [Manifest](dataset.json) ghi đường dẫn tới JSON cấu hình lưu trong `inputs/`, SHA-256 của từng file và SHA-256 của cấu hình mô phỏng. [Log tải mới](fetch-status.json) và [log lần xác thực hết hạn](fetch-status-expired-token.json) ghi hai lần kiểm tra riêng.

Cả 9 ID Practice cũ (Q01–Q04, Q06–Q10) hiện trả HTTP 404 cho tài khoản đội. Kết quả này xác nhận các ID cũ không còn truy cập được qua endpoint cấu hình. API không cho biết chúng đã bị xóa vĩnh viễn hay chỉ bị gỡ khỏi danh sách của đội. Các cấu hình tải trước đó vẫn có trong [bộ V1](../comparison-v1/dataset.json).

## Khác biệt so với V1

| Nhóm | Map | Thay đổi |
| --- | --- | --- |
| Practice | Q01–Q04 | Đổi cả ID lẫn cấu hình. So với cùng nhãn ở V1, cả bốn đổi ô bản đồ, quán, vị trí Agent, số bước theo ngày, dung tích nhiên liệu và ngưỡng tắc đường. |
| Practice | Q05 | ID và map mới. Bộ V1 không có nhãn Practice Q05. |
| Practice | Q06–Q10 | Vắng trong danh sách mới. Dùng fixture V1 để chạy lại offline. |
| Mock | Q01, Q03–Q06, Q11, Q18 | Giữ nguyên ID và bản đồ. `players` tăng 48 → 59, `startsAt` đổi. |
| Mock | Q02 | Giữ nguyên ID và bản đồ. `players` tăng 47 → 58, `startsAt` đổi. |

Năm map Practice mới đều 32×32, 32 quán, một đội, 10 ngày, 30 giây mỗi ngày và 30 giây chọn Agent. Riêng Q03 và Q04 trước đây có 60 giây chọn Agent. Không tìm thấy cấu hình trùng giữa 5 map Practice mới và toàn bộ V1, kể cả khi bỏ qua số đội. Ở Mock, `players` và `startsAt` là hai trường duy nhất thay đổi. `players` tham gia tính giao thông trong mô phỏng nên hai snapshot Mock cần được giữ riêng.

## Chọn dữ liệu khi chạy offline

Đã chạy Baseline và kiểm lại replay mô phỏng qua CLI offline cho cả 13 file của snapshot 14/11.

| Phiên bản | File cấu hình | Số ca mô phỏng khác nhau |
| --- | ---: | ---: |
| [V1](../comparison-v1/dataset.json) | 17 | 16 |
| [14/11](dataset.json) | 13 | 13 |
| Gộp cả hai phiên bản | 30 | 29 |

Dùng `simulation_sha256` để lọc trùng khi chạy gộp. Với V1, tính cùng trường bằng `hexudon.solvers.planning.seed_fingerprint(Board.from_json(config))`. V1 Practice Q01 và Q02 trùng cấu hình nên chỉ chạy một câu nếu đang đếm ca mô phỏng. Tám cặp Mock cùng nhãn giữa hai bộ là các ca có chung bản đồ và khác số đội. Nếu chia tập chỉnh tham số và tập kiểm tra theo bản đồ, đặt mỗi cặp Mock vào cùng tập.

Dùng đường dẫn `--board` và tên lượt chạy có phiên bản vì hai bộ cùng dùng các ID Mock. Ví dụ chạy cùng Mock Q01 trên hai snapshot từ thư mục gốc dự án.

```bash
.venv/bin/python -m hexudon --solver baseline \
  --game-id f06e9b26-9e6e-4401-b058-7bceaddf10cb offline \
  --board benchmarks/comparison-v1/inputs/f06e9b26-9e6e-4401-b058-7bceaddf10cb.json \
  --run-name comparison-v1-mock-Q01

.venv/bin/python -m hexudon --solver baseline \
  --game-id f06e9b26-9e6e-4401-b058-7bceaddf10cb offline \
  --board benchmarks/maps-20261114/inputs/f06e9b26-9e6e-4401-b058-7bceaddf10cb.json \
  --run-name maps-20261114-mock-Q01
```

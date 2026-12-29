# Ghi chú API BTC

Tài liệu này ghi các hành vi practice đã quan sát trong dự án. `specs/openapi.json` là bản lưu theo thời điểm kiểm tra, không tự chứng minh server hiện tại có cùng hợp đồng.

- Dùng `Authorization: Bearer <JWT>` từ nguồn credential riêng cho đúng đích. Không in hay commit JWT.
- Các lệnh chọn xe và nộp ngày dùng **game ID gốc**: `POST /api/game/agent-types` với `{game_id, types}` và `POST /api/game/practice/actions` với `{game_id, day, actions}`. API dùng day bắt đầu từ 0.
- Trước mọi thao tác ghi tự động, đọc board đã xác thực và yêu cầu `is_practice=true`. Endpoint chọn xe dùng chung cho nhiều chế độ; profile practice tự nó không chứng minh trận là practice.
- Trước khi chọn xe hoặc sau khi kết thúc, `/api/game/day` có thể trả 409; dùng config/state/board để nhận diện giai đoạn.
- Với practice tự chạy, `endsAt` có thể là giá trị lịch sử. Chỉ bỏ qua hạn đó khi đã xác nhận đúng BTC practice; không áp dụng sang live/competitive.
- Endpoint `/api/game/practice/score` từng trả 404 với game ID gốc và thành công với ID có hậu tố đội do chính board đã xác thực trả về. Không tự đoán hậu tố hoặc chọn đội theo vị trí trong danh sách.
- POST có thể đã được áp dụng dù client không nhận được phản hồi. Lưu biên nhận `unknown`, kiểm tra trạng thái/lịch sử và không tự gửi lại hoặc tự acknowledge. History là quan sát, không chứng minh tuyệt đối request cũ đã kết thúc.
- HTTP 200 với JSON object không chứa tín hiệu lỗi được adapter hiện hành phân loại accepted theo hợp đồng OpenAPI đã kiểm; 422 theo validation được tài liệu hóa; phản hồi lạ/mâu thuẫn giữ unknown. Đây không phải cam kết schema response đầy đủ từ BTC.

## Solver bên ngoài

`hex run --solver solver.json` nhận manifest:

```json
{"schema_version":"hexudon.solver/v1","command":["python","adapter.py"],"timeout_seconds":10}
```

CLI gửi JSON `hexudon.solver.input/v1` qua stdin gồm snapshot hiện tại, không kèm token. Solver in đúng một JSON `{game_id, day, actions}` ra stdout; log đi stderr. `game_id` là ID gốc của target. CLI replay và kiểm tra lại trạng thái trước khi nộp. Nếu chương trình có giao thức khác, viết adapter riêng. Bỏ `--solver` để dùng portfolio đi kèm.

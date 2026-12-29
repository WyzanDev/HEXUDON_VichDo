# Tài liệu API tham khảo từ dự án cũ

Bản dưới đây được giữ để tra cứu các quan sát và giải thích chi tiết trước đây. Các lệnh CLI, đường dẫn file và phạm vi tính năng có thể chỉ áp dụng cho dự án cũ; xem `BTC_API_REFERENCE.md` và `../README.md` để dùng nhánh CLI gọn. OpenAPI có thể đã thay đổi, cần đối chiếu server hiện tại.

---

# API HEXUDON của BTC: ghi chú cho người phát triển

Đối chiếu ngày 2026-11-07 với `specs/openapi.json`, OpenAPI đang phục vụ tại `https://hexudon.hairbui76.id.vn/openapi.json`, mã ứng dụng BTC và lần đọc trận practice thật. OpenAPI và hành vi server có thể thay đổi; xem lại nguồn đang chạy trước khi dựa vào chi tiết chưa được kiểm chứng. Không đưa token hoặc dữ liệu trận thật vào fixture công khai.

**Cập nhật kiểm kê host ngày 2026-11-07:** GET OpenAPI công khai mới trả 23 thao tác/22 path, so với 21 thao tác của bản `specs/openapi.json`. Có thêm `POST /api/game/teams/remove`, `POST /api/game/group`, `group_id` trong init và thay ràng buộc thời gian chọn xe. Cả 23 success response schemas vẫn rỗng. Snapshot/hash/diff tại `output/host_h0_2026-11-07`; bản spec cũ được giữ nguyên để không thay nguồn đối chứng. Đây là kiểm kê tài liệu mới, không phải xác minh runtime hai endpoint mới. Phạm vi host và các khác biệt chưa rõ ở [HOST_API_CONTRACT.md](HOST_API_CONTRACT.md).

## Xác thực và định danh

Các endpoint đội yêu cầu `Authorization: Bearer <JWT>`. Profile CLI lưu tham chiếu tới token, không lưu token trong profile. File `.local/api-keys.json` là dữ liệu riêng trên máy, đã được Git bỏ qua; không in nội dung hoặc commit file này. `hex auth set --token-file` hiện đọc **file token dạng văn bản thuần**, không đọc JSON làm token.

Truyền `game_id` gốc vào request của đội. Với practice, OpenAPI `/api/game/board` mô tả server tự xác định đội từ token và dùng game thực dạng `<question_id>:<team_id>`. Board có thể trả composite ID này dù request dùng ID gốc. Không tự ghép suffix vào ID gửi đi hoặc áp dụng quy tắc này cho live/competitive. Không chọn dữ liệu đội từ danh sách nhiều đội theo vị trí phần tử.

## Các thao tác

| Mục đích | Phương thức và đường dẫn | Body/query |
|---|---|---|
| Cấu hình đội, board, ngày, trạng thái | `GET /api/game/config`, `GET /api/game/board`, `GET /api/game/day`, `GET /api/game/state` | Query `game_id` |
| Chọn loại xe | `POST /api/game/agent-types` | `{"game_id":"…","types":[0,0,1]}` |
| Nộp ngày practice tự chạy | `POST /api/game/practice/actions` | `{"game_id":"…","day":0,"actions":[[-1],[-1],[-1]]}` |
| Nộp competitive practice | `POST /api/game/competitive/actions` | Cùng shape submit |
| Nộp trận live | `POST /api/game/actions` | Cùng shape submit |
| Xem lịch sử | `GET /api/game/actions` | Query `game_id`; đây là GET, không phải nộp |
| Reset practice | `POST /api/game/practice/reset` | `{"game_id":"…"}` |

`day` theo API là **0-based**. Mỗi phần tử `actions` là chuỗi lệnh của một xe; thời gian thực hiện phải khớp số bước ngày theo luật. Ví dụ body trên chỉ minh họa shape, không bảo đảm hợp lệ cho một trận cụ thể. `0` trong `types` là tuần tra, `1` là tiếp xăng. `competitive` ở đây là competitive practice, không đồng nghĩa mode `live`.

## Giai đoạn và phản hồi

Lần đọc practice thật trả `/state.status = "selecting_agents"`, `day = -1`, đội `types_selected = false`; `/day` trả 409 vì ngày chưa mở. Đọc được config/board không có nghĩa snapshot đã đủ replay. Khi trạng thái là selecting agents, chọn loại xe trước khi lập kế hoạch ngày; không thay dữ liệu thiếu bằng snapshot bịa.

Sau khi chọn xe trong một trận practice tự chạy, `/day` đã mở nhưng `endsAt` vẫn là mốc lịch sử đã qua và `/state.day_deadline_in` bằng 0. OpenAPI gọi endpoint practice là self-paced. Không áp dụng hạn lịch sử đó như hạn nộp hiện tại khi đã xác định đúng BTC practice với `board.is_practice=true`; không ngoại suy ngoại lệ này sang competitive/live hoặc fixture khác. Khi ngày đã mở, không chọn lại loại xe.

OpenAPI hiện mô tả **HTTP 200 là Successful Response** cho các endpoint POST ở trên nhưng schema JSON thành công để trống. Nó có mô tả 422 validation error; không suy ra một trường `ok`, `success`, `accepted` hoặc cấu trúc body cụ thể là bắt buộc. Nội dung từng loại phản hồi cần được ghi nhận và kiểm chứng riêng. HTTP timeout, kết nối ngắt sau khi gửi hoặc body mâu thuẫn có thể để kết quả **unknown**: không tự động gửi lại, xem receipt và trạng thái server trước khi quyết định.

Lần chọn xe practice thật ngày 2026-11-07 trả HTTP 200 và JSON object có các khóa `ok`, `team_id`; đây là một quan sát cụ thể, không phải schema đầy đủ cho mọi mode hoặc loại mutation. Payload và credential của trận được giữ trên máy người dùng.

Lần nộp Ngày 1 trên cùng practice trả HTTP 200 với JSON object có `ok: true` và `day: 0`; đọc `/state` sau đó cho thấy ngày đã chuyển và `days_submitted = 1`. Điểm server khớp replay cục bộ trong ca này. CLI hiện phân loại HTTP 200 cùng JSON object không có tín hiệu lỗi/chưa hoàn tất là accepted, dựa trên mô tả thành công của OpenAPI; 422 chỉ bị coi rejected khi có shape validation được tài liệu hóa. Phản hồi khác hoặc mâu thuẫn giữ unknown. Đây là chính sách adapter với bằng chứng đã nêu, không phải schema body đã được BTC cam kết.

**Ngoại lệ endpoint điểm practice đã quan sát:** `/api/game/practice/score` trả 404 `game not found` khi dùng question ID gốc, nhưng trả điểm khi dùng composite `<question_id>:<team_id>` lấy từ `/board.game_id` của chính đội. Các endpoint config/day/state, chọn xe và nộp trong ca này dùng question ID gốc. Với CLI có thể dùng `hex fetch practice-score -p PROFILE --game COMPOSITE_ID` để đọc điểm; không thay game ID profile đang dùng cho nộp. Đây là hành vi quan sát ở server hiện tại, cần kiểm lại nếu BTC thay đổi API.

Không suy kết luận từ `fixture-v1`: đó là hợp đồng giả lập loopback. Xem `docs/CLI_DESIGN.md`, `docs/CLI_IMPLEMENTATION_REVIEW.md`, các test CLI và ledger để hiểu tiền kiểm, nhật ký, các chốt live và phạm vi khóa. Khi thay contract hoặc có phản hồi BTC thật đã loại bí mật, thêm regression test và cập nhật tài liệu này kèm nguồn/ngày; không ghi JWT, header Authorization, bản đồ thật hay dữ liệu người dùng vào test được chia sẻ.

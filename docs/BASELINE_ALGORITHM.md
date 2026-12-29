# Giải thuật baseline: Coordinated Greedy

Tài liệu mô tả đúng phiên bản đang chạy trong `hexudon/solvers/greedy.py`, `routing.py`, `simulator.py` và `runner.py`. Tham số mặc định: một xe tiếp nhiên liệu ở Agent 0, các xe còn lại tuần tra; ngưỡng tiếp nhiên liệu chủ động là 25% dung tích. Thuật toán xác định, không dùng số ngẫu nhiên.

## 1. Mục tiêu tối ưu

Điểm của một trận được so sánh lần lượt từ trái sang phải:

```text
(số loại udon toàn trận,
 tổng số loại udon riêng biệt của từng ngày,
 tổng số phần udon,
 -tổng thời gian phản hồi)
```

Greedy dùng ba mức ưu tiên đầu để chọn mục tiêu. Đây là quy tắc chọn từng bước, chưa bảo đảm bộ điểm cuối trận tối ưu. Trong bài 20 loại/10 ngày, mục tiêu phủ tối đa là 20 loại toàn trận và 200 tổng loại theo ngày; số phần tối ưu còn phụ thuộc giới hạn di chuyển.

## 2. Đầu vào và trạng thái

Đầu trận, chương trình đọc bản đồ, các điểm `(pos, brand, stocks)`, vị trí đầu của Agent, dung tích nhiên liệu, số step từng ngày và ngưỡng giao thông.

Đầu mỗi ngày, chương trình sử dụng:

- Vị trí, loại và nhiên liệu hiện tại của các xe.
- Giao thông thực từ server nếu chạy online.
- Tập loại udon đội đã thu thập trong những ngày trước.
- Số step của ngày và deadline khi chạy live.

Mỗi xe có một `Schedule`:

```text
pos       vị trí cuối của tuyến đã lập
fuel      nhiên liệu dự kiến còn ở cuối tuyến
time      step kết thúc tuyến đã lập
actions   chuỗi hành động đã lập
visited   các điểm xe đã được lên lịch ghé trong ngày
```

Các xe dùng chung bảng tồn kho đã đặt chỗ, tập loại udon đã lên lịch lấy trong ngày và tập loại trong cả trận. Việc đặt chỗ diễn ra theo thứ tự lập kế hoạch; thời điểm thu thập thực tế được kiểm tra lại bằng mô phỏng đồng thời.

## 3. Mô hình bản đồ và tìm đường

Mỗi ô đi được là một đỉnh. Hai ô lục giác kề nhau được nối bằng cạnh có hướng. Trọng số cạnh tính theo **ô xuất phát**:

| Địa hình ô xuất phát | Step | Nhiên liệu xe tuần tra |
|---|---:|---:|
| Đồng bằng | 2 | 1 |
| Núi | 3 | 2 |
| Đường thông thoáng | 1 | 2 |
| Đường đông đúc | 2 | 2 |
| Đường ùn tắc | 4 | 2 |
| Ao | Không đi được | — |

Xe tiếp nhiên liệu dùng cùng chi phí thời gian và không tiêu tốn nhiên liệu.

`Router` chạy Dijkstra với trọng số cặp, so theo thứ tự:

1. Tuyến nhanh nhất: `(tổng step, tổng nhiên liệu)`.
2. Tuyến tiết kiệm: `(tổng nhiên liệu, tổng step)`.

Khi tìm tuyến khả thi, thử tuyến nhanh nhất trước. Nếu vượt thời gian hoặc nhiên liệu, thử tuyến tiết kiệm. Nếu cả hai không đạt, loại cặp xe–điểm này. Chưa tìm toàn bộ các tuyến cân bằng trung gian giữa thời gian và nhiên liệu.

Kết quả Dijkstra được cache theo `(ô xuất phát, chế độ nhanh/tiết kiệm)` trong ngày. Sang ngày mới, tạo router mới vì giao thông có thể thay đổi.

## 4. Chọn loại Agent

Với `N` Agent và `refuelers = R`:

```text
Agent 0 … R-1: xe tiếp nhiên liệu
Agent R … N-1: xe tuần tra
```

Mặc định `R = 1`, phải còn ít nhất một xe tuần tra. Baseline chưa tìm cấu hình vai trò tốt nhất theo bản đồ. Nếu tham gia giữa một trận live đã khóa vai trò, chương trình dùng đúng vai trò server trả về; không thể chọn lại Agent giữa trận.

## 5. Chọn mục tiêu Greedy

Đầu ngày, ghi nhận các điểm udon mà xe tuần tra đang đứng sẵn. Sau đó lặp:

1. Với từng xe tuần tra, xét các điểm xe chưa ghé và còn tồn kho chưa được đặt hết.
2. Tìm tuyến không vượt số step còn lại và nhiên liệu dự kiến của xe.
3. Xếp hạng cặp xe `i`–điểm `p` bằng bộ sau, chọn **lớn nhất**:

```text
(
    1 nếu brand(p) chưa có trong cả trận, ngược lại 0,
    1 nếu brand(p) chưa có trong ngày, ngược lại 0,
    -(time[i] + thời_gian_tuyến),
    -thời_gian_tuyến,
    -nhiên_liệu_tuyến,
    -i,
    -p
)
```

Như vậy, ưu tiên loại mới trong trận, rồi loại mới trong ngày, sau đó thời điểm đến sớm hơn. Các thành phần cuối giúp quyết định ổn định khi hòa.

Sau khi chọn, nối tuyến vào lịch xe, cập nhật vị trí/thời gian/nhiên liệu. Mọi điểm udon đi qua trên tuyến cũng được ghi nhận: đánh dấu ghé của xe, trừ tồn kho đặt chỗ và cập nhật tập loại udon.

Một xe có thể ghé nhiều điểm cùng chuỗi để tăng số phần; một điểm chỉ được tính một lần cho mỗi xe trong ngày. Các xe cùng đội chia sẻ tồn kho nhưng không chia sẻ giới hạn ghé riêng của từng xe.

## 6. Phối hợp tiếp nhiên liệu

Trong mỗi vòng lặp, một xe tuần tra được xét cần hỗ trợ nếu:

- Nó không còn mục tiêu khả thi với nhiên liệu hiện tại, nhưng có mục tiêu khả thi khi đầy bình; hoặc
- Vẫn còn mục tiêu và nhiên liệu dưới `refuel_threshold × fuel_limit`.

Các xe cần hỗ trợ được xét theo nhiên liệu tăng dần, sau đó thời gian cuối tuyến và chỉ số xe. Nếu sắp được một lịch tiếp nhiên liệu, xử lý lịch đó trước khi chọn thêm mục tiêu thu thập.

Điểm hẹn là **vị trí cuối tuyến đã lập của xe tuần tra**. Với một xe tiếp nhiên liệu:

```text
finish = max(time_patrol, time_tanker + thời_gian_tới_điểm_hẹn) + 1
```

Chỉ nhận nếu `finish < số_step_trong_ngày`. Chọn xe hỗ trợ có `finish` nhỏ nhất. Xe đến sớm chờ xe còn lại; thêm một step để hai xe chắc chắn cùng ô, rồi cập nhật nhiên liệu dự kiến của xe tuần tra lên đầy bình.

Cuối ngày, xe tiếp nhiên liệu còn thời gian sẽ tìm cách tới vị trí kết thúc của xe tuần tra có ít nhiên liệu nhất trong số các xe có thể phục vụ. Mọi xe được bổ sung lệnh đợi tới hết ngày. Bước này có thể nạp nhiên liệu trước khi bước sang ngày tiếp theo.

Baseline chưa tối ưu điểm hẹn dọc tuyến, chưa đánh giá số phần tăng thêm trên mỗi step phục vụ và chưa cân nhắc nhiều lịch tiếp nhiên liệu thay thế.

## 7. Mã giả

```text
chọn Agent 0 làm xe tiếp nhiên liệu, các Agent khác làm tuần tra
match_brands = tập loại đã có từ các ngày trước

với mỗi ngày:
    đọc vị trí, nhiên liệu, giao thông hiện tại
    khởi tạo router, lịch từng xe và tồn kho đặt chỗ
    ghi nhận điểm các xe tuần tra đang đứng sẵn

    lặp tối đa 4 × số_điểm × max(1, số_xe_tuần_tra) vòng:
        tạo các cặp xe–điểm có tuyến khả thi
        xác định xe cần tiếp nhiên liệu

        nếu lập được một lịch tiếp nhiên liệu:
            cập nhật hai lịch xe
            tiếp tục vòng lặp

        nếu không có cặp khả thi:
            kết thúc vòng lặp

        chọn cặp có bộ ưu tiên lớn nhất
        nối tuyến và đặt chỗ mọi điểm udon đi qua

    điều xe tiếp nhiên liệu còn rảnh để hỗ trợ cuối ngày
    thêm lệnh đợi cho mọi xe tới hết ngày
    mô phỏng đồng thời toàn bộ phương án
    nếu hợp lệ: lưu và nộp phương án
    ngày tiếp theo: đọc trạng thái thật mới từ server
```

Trong code, số vòng lặp có chặn tối thiểu 1 khi không có điểm/xe tuần tra.

## 8. Kiểm tra tính hợp lệ

Mô phỏng chạy từng step với cập nhật di chuyển đồng thời. Nó kiểm tra hướng đi, biên bản đồ, ao, nhiên liệu và giới hạn step; đồng thời tính nạp nhiên liệu, thu thập, tồn kho và giao thông.

Phương án sai bị từ chối trước khi gửi. `runner` kiểm tra lại phương án để tạo replay và chỉ số đánh giá. Server vẫn là nguồn xác nhận cuối cùng: phản hồi được lưu trong `response.json`, kết quả xử lý được đối chiếu với dự đoán khi replay có sẵn.

Mã hành động: `0=NW, 1=NE, 2=E, 3=SE, 4=SW, 5=W`; `-n` là đợi `n` step. `actions[i]` là chuỗi hành động của Agent `i`.

## 9. Chạy online và offline

### Practice

Trên bài luyện tập riêng của đội, có thể lưu trận cũ, reset, chọn Agent và nộp trọn trận. Ngày sau được xử lý khi server nhận phương án ngày trước.

### Mock Test / live

Các ID Mock trong đợt chạy này là trận nhiều đội theo deadline thật, dùng `/api/game/actions`. Đội không có quyền tự reset trận chung. Nếu cửa sổ chọn Agent/ngày trước đã qua, chỉ có thể chạy phần còn lại với trạng thái và vai trò đã được server chốt. Vì vậy cần phân biệt một lượt live tham gia muộn với benchmark đủ ngày từ đầu.

### Offline

Khởi tạo xe từ cấu hình đầu trận và tự sinh toàn bộ lịch sử về sau. Không đọc vị trí, nhiên liệu hay giao thông của các ngày tương lai đã ghi trên server.

Giao thông dự đoán được tính từ hai ngày gần nhất của đội mình và chia cho `players` trong cấu hình. Khi `players > 1`, baseline offline hiện giả sử đối thủ không đóng góp lưu lượng. Nó không mô phỏng các chiến thuật đối thủ và không tương đương một kết quả live nhiều đội. Báo cáo suite ghi rõ nguồn kết quả.

## 10. Chi phí tính toán

Gọi `V` là số ô đi được, `E ≤ 6V` số cạnh, `S` số điểm và `P` số xe tuần tra.

- Một lượt Dijkstra cần khoảng `O((V+E) log V)`.
- Cache có tối đa `2V` khóa nguồn/chế độ trong một ngày; thực tế chỉ tính các nguồn được truy vấn.
- Mỗi vòng Greedy xét tối đa `P × S` cặp. Việc khôi phục tuyến còn phụ thuộc độ dài đường.
- Số vòng bị chặn bởi khoảng `4SP`.
- Mô phỏng cần thời gian tỷ lệ số Agent nhân số step của ngày.

Do cache, không thể coi mỗi truy vấn cặp xe–điểm là một Dijkstra mới. Trong trường hợp xấu, bộ nhớ cây đường đi có thể tăng tới `O(V²)`.

## 11. Giới hạn của phiên bản hiện tại

1. Chọn xe tiếp nhiên liệu theo chỉ số cố định, chưa theo vị trí hoặc nhu cầu bản đồ.
2. Chọn mục tiêu từng bước; có thể bỏ lỡ chuỗi hiếm dù đầu ngày vẫn tới được.
3. Chưa nhìn trước số step của ngày sau để bố trí vị trí kết thúc ngày hiện tại.
4. Chưa có tìm kiếm sửa tuyến, hoán đổi mục tiêu giữa xe hoặc nhiều phương án khởi tạo.
5. Tìm đường chỉ thử nhanh nhất và ít nhiên liệu nhất, chưa tìm toàn bộ đường Pareto.
6. Tồn kho được đặt chỗ khi lập lịch, chưa tối ưu lại theo thứ tự đến thực tế giữa các xe.
7. Dữ liệu đối thủ được lưu để đánh giá; Greedy chưa dùng để dự đoán giao thông tương lai.

## 12. Tái lập và đọc kết quả

Danh sách bài nằm trong `configs/games.json`. Các kết quả và nguồn kiểm chứng của đợt chạy này được tổng hợp trong `docs/history/BASELINE_RESULTS.md`.

```bash
# Một bài Practice, chơi lại từ đầu
.venv/bin/python -m hexudon --game-id GAME_ID play --mode practice --reset --watch --run-name baseline

# Một bản đồ đã lưu trong hồ sơ, benchmark offline
.venv/bin/python -m hexudon --game-id GAME_ID offline --board CONFIG_SNAPSHOT.json --run-name baseline-offline

# Kiểm tra replay của một lượt chạy
.venv/bin/python -m hexudon verify-replay --run runs/GAME_ID/RUN_NAME
```

Để xuất `CONFIG_SNAPSHOT.json`, lấy trường `config` trong `result.json` tổng của một lượt chạy. `final` là bộ điểm; `final_source` xác định server hay mô phỏng; `complete_match` xác định có đủ dữ liệu kết quả mọi ngày; `verification` chỉ rõ phần đã đối chiếu replay.

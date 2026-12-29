# HEXUDON room — bộ CLI mini để thi

Ba script nhỏ để lấy đề, chạy lời giải và nộp bài cho server HEXUDON. Người dùng tự bấm từng lần gửi; script không tự gửi lại.

Thư mục `src/hexudon_cli` đi kèm là bộ replay dùng chung để kiểm tra lời giải trước khi gửi — không cần sửa, nhưng đừng xóa.

Yêu cầu: Python 3.10+ (chỉ dùng thư viện chuẩn). Lời giải có thể viết bằng ngôn ngữ bất kỳ; lời giải mẫu là C++ nên cần `g++` hỗ trợ C++17 nếu muốn dùng nó.

## 1. Bắt đầu nhanh

1. Chép `room/config.example.json` thành `room/config.json`, điền `token` và `game_id`.
2. Bản zip đã kèm sẵn `room/solver/greedy.exe` (Windows 10/11, không cần cài gì thêm). Nếu sửa `greedy.cpp` hoặc dùng máy khác Windows thì biên dịch lại:

   ```bash
   g++ -O2 -std=c++17 -static -o room/solver/greedy.exe room/solver/greedy.cpp
   ```

3. Chạy (Windows: bấm đúp `room/run.bat`):

   ```bash
   python room/sol.py -g -s
   ```

Lệnh trên lấy đề, chạy lời giải trong `solve_seconds` giây rồi gửi. Muốn xem trước khi gửi thì bỏ `-s`, xem kết quả, rồi chạy `python room/send.py`.

> `config.json` chứa token: **không gửi file này cho ai, không commit**. `state.json`, `answer/`, `logs/`, `memory/` là dữ liệu trận của bạn, cũng giữ riêng.

## 2. Các lệnh

| Lệnh | Làm gì |
|---|---|
| `room/run.bat` | (Windows) Chạy `python sol.py -g -s` trong thư mục `room/`, in mã thoát rồi dừng lại để bạn đọc kết quả. Bấm đúp hoặc chạy từ bất kỳ thư mục nào. |
| `python room/get.py` | Gọi `/config`, `/board`, `/day`, `/state` cùng lúc, cập nhật `room/state.json`, in giai đoạn hiện tại (chọn xe / ngày mấy, còn bao giây theo đồng hồ server / đã kết thúc). |
| `python room/sol.py [-g] [-s]` | Bấm giờ ngay khi chạy; `-g` gọi get trước; xóa sạch `room/answer/`; chạy dự phòng → `backup.json`, rồi lời giải theo `select_mode` (`day_main` và/hoặc `day_cover`) → `answer.json`; hết giờ thì dừng lời giải. `-s` gửi ngay bằng đúng code của `send.py`. Không có `-s` thì in kết quả kiểm tra (brands, servings) mà không gửi. |
| `python room/send.py` | Chọn `answer.json`, nếu thiếu hoặc không hợp lệ thì `backup.json`; replay kiểm tra; gọi `/day` xác nhận đúng ngày (hoặc đúng giai đoạn chọn xe); gửi **một lần**. |

Cách `get.py` cập nhật `state.json`: phần nào lấy được thì thay, phần nào lỗi thì giữ nguyên. Nếu đổi `game_id` hoặc `/config` khác map đang lưu thì xóa state cũ để không dùng nhầm đề.

Mã thoát của `send.py` (và `sol.py -s`, `run.bat`): `0` đã gửi · `1` không gửi (không có lời giải hợp lệ, sai ngày, sai giai đoạn) · `2` lỗi config · `3` server từ chối · `4` **không rõ** server đã nhận chưa (kiểm tra lại trước khi gửi tiếp). `get.py`: `0` có cấu hình trận · `1` chưa lấy được · `2` lỗi config.

## 3. `config.json`

| Khóa | Ý nghĩa |
|---|---|
| `base_url` | Địa chỉ server. |
| `token` | JWT của đội (gửi qua `Authorization: Bearer`). |
| `game_id` | ID đề / trận. Đổi khóa này là chuyển sang đề khác. |
| `paths` | Đường dẫn API. Nộp ngày tự chọn theo `board.is_practice`: practice dùng `actions` (`/api/game/practice/actions`), trận tính giờ (mock, thi thật) dùng `actions_match` (`/api/game/actions`). Không cần sửa tay. |
| `user_agent` | Tên chương trình gửi trong header `User-Agent`. Cloudflare chặn tên mặc định của Python; chỉ dùng chữ không dấu. |
| `http_timeout_seconds` | Thời gian chờ mỗi request. |
| `solve_seconds` | Tổng thời gian `sol.py` được chạy (tính từ lúc bấm, gồm cả `-g`) trước khi gửi. |
| `select_mode` | Khi có `day_cover`: `main` chạy cả hai, main lái; `cover` chỉ chạy cover; `auto` (mặc định) chạy như main cho tới khi chuyển sang chỉ chạy cover. Giá trị khác được cảnh báo một dòng và dùng `auto`. |
| `cover_threads_alone` | Số nguyên dương chỉ định số luồng khi chỉ chạy `day_cover` (không nhận boolean). Nếu thiếu hoặc không hợp lệ, dùng `max(1, (os.cpu_count() or 2) * 3 // 8)`. Config mẫu đặt 12. |
| `solvers` | `types_backup`, `types_main` (chọn xe), `day_backup`, `day_main` (từng ngày), và tùy chọn `day_cover`; `select_mode` quyết định chạy hai lời giải hay chỉ cover. Danh sách rỗng = bỏ qua. |
| `debug` | `true` thì ghi phản hồi server vào `room/logs/` (không ghi token). Để `false` khi thi. |

Lời giải có sẵn:
- `solver/fallback.py types|day`: dự phòng tức thì — mọi xe là xe tuần tra / mọi xe đứng chờ cả ngày (luôn hợp lệ, 0 điểm). Mặc định dùng cho hai slot `*_backup`.
- `solver/greedy.cpp`: lời giải tham lam mẫu (C++17, không cần thư viện ngoài), dễ đọc để sao chép và cải thiện:
  - **Chọn xe:** từ 4 xe trở lên thì chọn 1 xe tiếp xăng (xe có tổng quãng đường tới các xe khác ngắn nhất), còn lại là xe tuần tra. `--refuelers 0` để tắt, `--refuelers 1` để bắt buộc.
  - **Mỗi ngày:** in ngay một kế hoạch chờ an toàn, rồi lập kế hoạch tham lam. Mỗi xe tuần tra dùng Dijkstra (theo số bước, rồi xăng) tìm spot đáng đi nhất = giá trị / (số bước + 2): brand chưa có trong cả trận > brand chưa có hôm nay > chỉ thêm serving. Xe cứ đi tiếp khi còn bước và còn xăng. Xe tiếp xăng chạy tới chỗ kết thúc của xe tuần tra còn ít xăng nhất để đổ đầy (ngay trong ngày hoặc đầu ngày sau).
  - Config mẫu dùng nó cho `types_main` và `day_main`.
- **Tiếp Sức** — `solver/tiepsuc.py types|day|prepare`: lời giải lập từng ngày, có bước "bàn giao" chọn kế hoạch để đội kết thúc ngày ở vị trí và mức xăng tốt cho ngày sau. Mã lập kế hoạch nằm nguyên trong `solver/tiepsuc/`, `solver/tiepsuc.py` là bộ ghép vào room (cần Python ≥ 3.11 và `g++` trong PATH):
  - Trước khi thi chạy một lần `python solver/tiepsuc.py prepare` (trong `room/`) để biên dịch các kernel.
  - `day` chạy song song ba mức `quick3,quick1,frozen`, từ nhanh tới mạnh (đổi bằng `--tiers`). Nó in sớm một kế hoạch từ các bước đầu của mức nhanh nhất, rồi mỗi khi một mức mạnh hơn chạy xong thì in kết quả của mức đó. Mức nhanh thường xong trong 1–4 giây; `frozen` cần tới khoảng 15 giây/ngày trên máy đo (một lượt đo cũ tới 27 giây), nên `solve_seconds` càng lớn càng dễ có kết quả mạnh. Đo trên practice Q1–Q5: 5 giây/ngày được 1551, 25 giây/ngày được 1588 (tối đa 1600).
  - Nó ghi trạng thái dự đoán cuối ngày vào `room/memory/` (không commit) để ngày sau dùng lại kế hoạch bàn giao. Phần này chỉ được dùng khi vị trí và xăng xe tuần tra trên server khớp đúng dự đoán. Nếu không khớp hoặc thiếu dự đoán ngày trước, adapter dùng brand và lịch sử ô đường từ game log của các lời giải thực sự được bộ chọn giữ lại; không dùng kế hoạch bàn giao cũ. Không có game log hợp lệ thì lập lại từ đầu.
  - Dùng cho `config.json`: `"types_main": ["python", "solver/tiepsuc.py", "types"]`, `"day_main": ["python", "solver/tiepsuc.py", "day"]`.

Thư mục `room/solver/` dành cho các lời giải (mã nguồn và file chạy). File `.exe` trong đó không được commit.

### Chọn lời giải cho mỗi ngày

`day_cover` là lời giải thứ hai, chỉ chạy trong giai đoạn giải ngày. Biên dịch trước một lần (cần `g++`, chạy từ `room/`):

```bash
python solver/cover.py build
python solver/cover.py types
python solver/cover.py day --seconds 14 --threads 2 --horizon 3
```

Các tùy chọn của lệnh `day`: `--seconds S`, `--threads N`, `--horizon L`; hai tùy chọn sau có thể bỏ qua. Biến môi trường `HEX_COVER_THREADS` là số nguyên dương sẽ ghi đè `--threads`; giá trị không hợp lệ bị bỏ qua. Khi chỉ chạy cover, `sol.py` truyền biến này riêng cho tiến trình cover theo `cover_threads_alone` (hoặc công thức mặc định ở trên). Ví dụ cấu hình:

```json
{
  "solve_seconds": 15,
  "select_mode": "auto",
  "cover_threads_alone": 12,
  "solvers": {
    "types_backup": ["python", "solver/fallback.py", "types"],
    "types_main": ["python", "solver/tiepsuc.py", "types"],
    "day_backup": ["python", "solver/fallback.py", "day"],
    "day_main": ["python", "solver/tiepsuc.py", "day"],
    "day_cover": ["python", "solver/cover.py", "day", "--seconds", "14"]
  }
}
```

`sol.py` chạy dự phòng trước. Khi main lái, `day_main` và `day_cover` chạy đồng thời tới cùng một hạn giờ. Mỗi lời giải hợp lệ mới nhất được giữ riêng trong `answer/main.json` và `answer/cover.json`. Bộ chọn ghi lời giải thắng vào `answer/answer.json`: so số brand chưa thu được ở các ngày trước, rồi so tổng brand của hôm nay; hòa thì chọn main. Cover chỉ thắng khi có điểm lớn hơn theo thứ tự này, hoặc main chưa có lời giải hợp lệ. `servings` được replay và báo để xem, nhưng không dùng để phá hòa trong bộ chọn này. Khi cover lái, chỉ khởi chạy `day_cover`; lời giải hợp lệ vẫn qua cùng bộ chọn, ghi `answer/cover.json`, `answer/answer.json` và game log với `source: "cover"`, `driver: "cover"`, kể cả bước reconciliation cuối lượt. Nếu không có lời giải hợp lệ, `send.py` vẫn có `answer/backup.json` để dùng. Khi `day_cover` rỗng, lời giải chính tiếp tục ghi thẳng `answer/answer.json` như trước, không dùng `select_mode`.

`select_mode: "main"` cố định main lái và luôn chạy cả hai solver; `"cover"` chỉ chạy cover mỗi ngày, không khởi chạy main. Với `"auto"`, ban đầu chạy như chế độ main; từ ngày sau một ngày thiếu brand thì chuyển sang chỉ chạy cover và giữ tới hết trận. Số brand đầy đủ là số brand khác nhau tại các spot có `stocks > 0` (thiếu `stocks` thì dùng `stock`, thiếu cả hai thì coi là 1). Bộ chọn chỉ xét game log của các ngày trước, bỏ qua bản ghi bị server từ chối; một ngày đã ghi `driver: "cover"` cũng giữ chế độ cover dù ngày đó đủ brand. Đầu mỗi ngày in `người lái: main` hoặc `người lái: cover (ngày 3 thiếu brand) · chỉ chạy cover, 12 luồng` (số luồng theo cấu hình hoặc mặc định; ngày hiển thị đếm từ 1, ghi ngày đầu tiên gây chuyển). Nếu ngày gây chuyển đủ brand nhưng đã ghi người lái cover, lý do là `(ngày 3 lái cover)`; chế độ cố định ghi `(cấu hình)`. Dòng `chọn cuối:` cũng báo người lái.

Mỗi lời giải được chọn trong ngày cập nhật một game log ở `room/memory/game-<hash>.json` (`hash` là 16 ký tự đầu của SHA-256 game ID). Log chứa nguồn main/cover/backup, danh sách brand hôm đó, servings, số bước các xe đội mình ở từng ô đường (`road_stay`), và loại/vị trí/xăng cuối ngày đã replay. Khi cấu hình `day_cover`, bản ghi của bộ chọn còn có `driver: "main"|"cover"`; send và E2E giữ lại trường này khi ghi kết quả thực thi. Log cũ thiếu `driver` vẫn dùng được. Các solver chỉ đọc ngày nhỏ hơn ngày hiện tại; log thiếu, hỏng hoặc sai game ID/phiên bản được coi là rỗng. Thư mục này là dữ liệu riêng, không commit. Đặt biến môi trường `HEX_ROOM_MEMORY` để đổi thư mục chung; tham số `--memory DIR` của các adapter chọn thư mục cho adapter đó (cần dùng cùng thư mục với bộ chọn).

### Chơi thử cả trận offline

Từ thư mục gốc repo, dùng một đề tổng hợp `synthetic.json` để replay toàn trận qua đúng `solve_phase`, không gọi mạng:

```bash
python tools/room_e2e.py --question synthetic.json --seconds 15 --main '["python","solver/tiepsuc.py","day"]' --cover '["python","solver/cover.py","day","--seconds","14"]' --seed 1 --out result.json
python tools/room_bench.py --questions synthetic.json --config duo '["python","solver/tiepsuc.py","day"]' '["python","solver/cover.py","day","--seconds","14"]' --seeds 3 --parallel 2 --seconds 15 --outdir bench-results
```

`--main none` hoặc `--cover none` tắt nguồn tương ứng; `--types auto` chọn xe bằng main, rồi cover nếu không có main. Mỗi lượt chơi dùng thư mục answer và memory tạm riêng. E2E lưu điểm từng ngày, nguồn được chọn và tổng điểm vào JSON; bench chạy nhiều đề/config/seed đồng thời và in bảng gọn. Không dùng kết quả này để tuyên bố lời giải tốt hơn hoặc thay mặc định trước khi làm đủ `BENCHMARK_PROTOCOL.md`.

## 4. Viết lời giải riêng (ngôn ngữ nào cũng được)

Lời giải là một chương trình bất kỳ — C++, Python, Java, Rust… `sol.py` chạy nó với thư mục hiện tại là `room/`, đưa nội dung `state.json` vào **stdin**, đọc lời giải từ **stdout**. Chương trình **không tự ghi file**. Các ví dụ dưới đây dùng C++, nhưng quy ước giống hệt cho mọi ngôn ngữ.

**Khai báo trong `config.json`** (đường dẫn tương đối tính từ `room/`; có thể truyền thêm tham số tùy ý, ví dụ số giây):
```json
"day_main": ["solver/greedy.exe", "2.5"]
"day_main": ["python", "solver/my_solver.py"]
"day_main": ["java", "-cp", "solver", "MySolver"]
```
Ngôn ngữ biên dịch (C++, Rust…) thì biên dịch sẵn trước khi thi; `sol.py` không biên dịch.

**Đầu vào** — các trường hay dùng:

| Đường dẫn | Ý nghĩa |
|---|---|
| `game_id` | ID đề — in lại y nguyên trong kết quả |
| `responses.config.data.map.height`, `.width`, `.cells[row][col]` | bản đồ; ô: 0 đồng bằng, 1 đường, 2 núi, 3 ao |
| `responses.config.data.spots[]` | `{pos, brand, stocks}` |
| `responses.config.data.agents[]` | vị trí ban đầu các xe (số xe = độ dài) |
| `responses.config.data.daySteps[]` | số bước từng ngày (số ngày = độ dài) |
| `responses.config.data.fuelLimits` | sức chứa xăng tối đa |
| `responses.day.data.day` | ngày hiện tại, **đếm từ 0** (không có trường này = đang chọn xe) |
| `responses.day.data.endsAt` | hạn nộp ngày này (UNIX time, có thể là số thực) |
| `responses.day.data.agents[]` | `{kind, pos, fuel}` của xe mình; `kind` 0 tuần tra, 1 tiếp xăng |
| `responses.day.data.others[]`, `.traffics[]` | xe đội khác; `{pos, status}` đường: 0 thông, 1 đông, 2 tắc |

Vị trí `pos = row * width + col`.

**Đầu ra** — mỗi lời giải là một JSON trên **một dòng**:
```json
{"game_id":"<game_id>","types":[0,1,0,0,0,0]}
{"game_id":"<game_id>","day":0,"actions":[[-81],[4,3,2,-75]]}
```
- `types`: độ dài = số xe; 0 tuần tra, 1 tiếp xăng.
- `actions`: mỗi xe một danh sách, cùng thứ tự với `agents`. `0..5` là di chuyển: 0 trên-trái, 1 trên-phải, 2 phải, 3 dưới-phải, 4 dưới-trái, 5 trái. `-n` là đứng chờ n bước.
- Mỗi xe phải dùng **đúng** `daySteps[day]` bước; một lần di chuyển tốn nhiều bước tùy địa hình và tình trạng đường (xem đề bài, hoặc phần chú thích đầu `solver/greedy.cpp`). Không đi vào ao hay ra ngoài bản đồ — một xe sai là cả lời giải bị loại.

**Lời giải tốt dần:** mỗi khi tìm được lời giải tốt hơn, in **thêm một dòng** JSON hoàn chỉnh và flush ngay:
```cpp
std::cout << line << '\n' << std::flush;   // C++
```
```python
print(line, flush=True)                    # Python
```
`sol.py` replay kiểm tra từng dòng: hợp lệ thì ghi đè file của lời giải đó (`answer.json`, hoặc `main.json`/`cover.json` khi cấu hình `day_cover`), không hợp lệ thì bỏ qua và giữ lời giải hợp lệ trước đó. Khi cấu hình `day_cover`, bộ chọn cập nhật `answer.json` theo quy tắc ở trên. Hết giờ chương trình bị dừng, lời giải hợp lệ mới nhất của mỗi nguồn được giữ. In một lần lúc kết thúc cũng được. Nếu nhiều dòng đến sát nhau, chỉ dòng mới nhất được kiểm tra. Không cần in mọi cải tiến nhỏ — in khi điểm thật sự tăng là đủ.

**Log/debug in ra stderr** (C++ `std::cerr`, Python `sys.stderr`); log hiện thẳng trên terminal. Đừng in JSON debug ra stdout — nó sẽ bị coi là lời giải. In log quá dày cũng làm chậm lời giải.

**Thời gian:** in lời giải đầu tiên thật sớm rồi cải thiện dần. Muốn tự dừng đúng lúc thì truyền số giây qua tham số.

**Mẫu đầy đủ:** xem [`solver/greedy.cpp`](solver/greedy.cpp) — gồm bộ đọc JSON nhỏ, kế hoạch chờ an toàn và lời giải tham lam có chú thích.

**Thử lời giải mà không gửi:** `python room/sol.py -g` — in từng lần cập nhật và kết quả kiểm tra. Hoặc chạy riêng chương trình trong thư mục `room/`: `solver\greedy.exe < state.json` (cmd) hay `Get-Content state.json | solver\greedy.exe` (PowerShell).

## 5. Sự cố thường gặp

| Hiện tượng | Nguyên nhân / cách xử lý |
|---|---|
| `get.py` báo 403, log có `browser_signature_banned` | Cloudflare chặn `User-Agent`; đổi `user_agent` trong config. |
| `send.py` in `KHÔNG RÕ` | Mạng đứt sau khi gửi; server có thể đã nhận. Chạy `get.py` xem ngày đã chuyển chưa rồi mới quyết định gửi lại. |
| `Ngày trên server là X, lời giải cho ngày Y` | Ngày đã chuyển; chạy lại `sol.py -g`. |
| `Trận đã kết thúc → không giải/không gửi` | Đã qua ngày cuối; `sol.py`/`send.py` dừng, mã thoát `1`. |
| `còn 0.0s` ở trận practice | Practice tự chạy, `endsAt` là mốc cũ; không ảnh hưởng. |
| Map mock/thi thật bị từ chối khi nộp ngày | Bản cũ gửi vào endpoint practice. Cập nhật `send.py`/`common.py` mới, hoặc thêm `"actions_match": "/api/game/actions"` vào `paths`. |
| `day_main: không chạy được` | Chưa biên dịch `solver/greedy.exe` (hoặc sai đường dẫn); `send.py` sẽ dùng `backup.json`. |
| `day_main: không có lời giải hợp lệ` | Lời giải in sai định dạng/lỗi; `send.py` sẽ dùng `backup.json`. Xem log stderr. |

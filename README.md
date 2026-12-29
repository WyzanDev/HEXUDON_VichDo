# PROCON 2026 — HEXUDON

**Sau chung kết 10/12/2026 (IUH.Vichdo top 4):** bản đi thi, solver của Vũ (IUH.Brainiac, vô địch), map và log thi nằm trong [chung_ket/](chung_ket/README.md). Phân tích: [vì sao top 4](reports/chung-ket-20261210/VI_SAO_TOP4.md). CLI Python mặc định dùng Stage 3 Exact. [Phân loại solver và kết quả](docs/SOLUTION_TOT_NHAT_HIEN_TAI.md)

Baseline Python gồm API client, mô phỏng theo step, tìm đường Dijkstra và Greedy phối hợp xe tuần tra với xe tiếp nhiên liệu. Ngày và chỉ số Agent bắt đầu từ **0**.

- [Mô tả giải thuật baseline](docs/BASELINE_ALGORITHM.md)
- [Lời giải tốt nhất hiện tại](docs/SOLUTION_TOT_NHAT_HIEN_TAI.md)
- [Skill nghiên cứu thuật toán HEXUDON](.agents/skills/procon-hexudon-research/SKILL.md) và [skill thử nghiệm solver offline](.agents/skills/procon-hexudon-autoresearch/SKILL.md) có cấu hình dùng trong dự án cho Codex và Claude Code.
- [So sánh thuật toán và cấu hình baseline-v1, hybrid-v1, coordinated-v2](docs/SOLVER_ALGORITHM_AND_CONFIG_COMPARISON.md)
- [Nghiên cứu solver nâng cao và paper liên quan](docs/history/ADVANCED_SOLVER_RESEARCH.md)
- [Nghiên cứu bổ sung để vượt Reference trong ngân sách thi](docs/history/RESEARCH_FOR_REFERENCE_BREAKTHROUGH.md)
- [Thuật toán nghiên cứu portfolio-v3 và cách tái lập](docs/PORTFOLIO_V3_ALGORITHM.md)
- [Kết quả kiểm chứng portfolio-v3](docs/history/RESEARCH_V3_RESULTS.md)
- [Kết quả thử nghiệm mới: cấu hình chung so Reference ngày 10/11](docs/history/RESEARCH_NEXT_RESULTS.md)
- [Các phép thử cải tiến sau v3](docs/history/RESEARCH_NEXT_METHODS.md)
- [Điểm yếu và hướng nghiên cứu sau portfolio-next-native](docs/history/RESEARCH_AFTER_NEXT_NATIVE.md)
- [Kết quả đợt thử tiếp: 8/8 Practice vượt Reference, Mock so mốc cũ](docs/history/RESEARCH_STAGE2_RESULTS.md)
- [Chi tiết các thuật toán và đối chứng trong đợt thử tiếp](docs/history/RESEARCH_STAGE2_METHODS.md)
- [Thử nghiệm Stage 3 trên ngày ngắn, bàn giao hai ngày và tuyến ngày dài](docs/RESEARCH_STAGE3_RESULTS.md)
- [Kết quả sửa tuyến xuyên ngày trên Practice offline](docs/history/RESEARCH_PRACTICE_WINDOW.md)
- [Tiến độ mục tiêu tăng hơn 100 phần trên Practice offline](docs/history/RESEARCH_PRACTICE_GOAL.md)
- [Mục tiêu +100 phần mỗi bài Practice: cận trên, chứng minh Q07 và 6 vòng thử nghiệm](docs/history/RESEARCH_PLUS100_PER_MAP.md)
- [Tối đa Practice offline: cột orienteering chính xác, 6.039 lên 6.089 phần](docs/history/RESEARCH_PRACTICE_MAX.md)
- [Cột orienteering chính xác trong solver thi (cấu hình mặc định): +39/+9 phần trên 16 bản đồ, trong ngân sách](docs/RESEARCH_EXACT_ROUTES_LIVE.md)
- [Takamatsu 2026: chia sẻ của các đội, fixture và kế hoạch thực nghiệm HEXUDON](docs/history/RESEARCH_HEXUDON_TAKAMATSU.md)
- [Tối ưu ALNS bằng C++ và kiểm chứng giữ nguyên phương án](docs/history/NATIVE_SEARCH_OPTIMIZATION.md)
- [So sánh tái lập baseline-v1 và hybrid-v1](docs/REPRODUCIBLE_COMPARISON.md)
- [Kết quả so sánh v1: bảng điểm và thời gian](docs/history/COMPARISON_V1_RESULTS.md)
- [Đánh giá hướng học máy và kế hoạch tạo dữ liệu](docs/history/LEARNING_AUGMENTED_SOLVER.md)
- [Coordinated-v2: khắc phục không huấn luyện, kết quả đối chiếu Reference](docs/history/COORDINATED_V2_RESULTS.md)
- [Kết quả tốt nhất so với Reference mới theo ID — 10/11/2026](docs/history/BEST_VS_REFERENCE_20261110.md)
- [Bảng lịch sử trước portfolio-v3: đủ 17 bài, gồm Mock Test](docs/history/CURRENT_BEST_VS_REFERENCE.md)
- [Kết quả suite Practice và Mock Test](docs/history/BASELINE_RESULTS.md)
- Danh sách 17 bài do người dùng cung cấp: `configs/games.json`.

## Cài đặt

`.venv` trong workspace đã có thư viện và package dự án:

```bash
source .venv/bin/activate
python -m hexudon --help
```

Cài lại trên máy khác với Python 3.11 trở lên:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-lock.txt
```

Chạy `python -m hexudon` từ thư mục dự án. Có thể cài `pip install -e .` để dùng lệnh ngắn `hexudon` ở nơi khác.

Solver `portfolio` dùng thêm `g++` hỗ trợ C++17, đã có trên máy hiện tại. Biên dịch helper trước giờ thi, không gọi API:

```bash
.venv/bin/python -m hexudon --config configs/portfolio-v3.json prepare
```

Cấu hình `configs/archive/portfolio-v3-native.json` chuyển vòng regret repair của ALNS sang extension C++17, giữ seed và ngân sách tìm kiếm của v3. Backend này cần header CPython tương ứng với Python đang chạy; máy hiện tại đã có Python 3.14 và header. Biên dịch trước khi bắt đầu ngày:

```bash
.venv/bin/python -m hexudon --config configs/archive/portfolio-v3-native.json prepare
```

Các phép đo tốc độ dùng cùng trạng thái/seed/số vòng, tách khỏi những biến thể thay đổi thuật toán; xem tài liệu tối ưu C++ ở trên.

Cấu hình nghiên cứu mới `configs/portfolio-next-native.json` kết hợp backend C++, mở rộng điểm hẹn và 16 lượt sửa tuyến patrol. Nó được đánh giá đủ 17 bài, thắng 8/9 Reference mới; các bài giảm điểm và điều kiện đo được giữ trong báo cáo kết quả. Chuẩn bị kernel bằng cùng lệnh `prepare`, thay đường dẫn config bằng file này.

Cấu hình tiếp theo `configs/portfolio-stage2.json` kết hợp ALNS thích ứng với Beam có đánh giá tiềm năng và giữ đa dạng điểm cuối. Đã chạy offline 16 bài khác nhau/154 ngày, bỏ Practice Q02 trùng Q01: thắng 8/8 Reference Practice; Mock so cấu hình chung cũ có 5 thắng, 2 hòa, 1 thua. Q08 chỉ hơn Reference một phần và Mock Q06 giảm năm phần; xem báo cáo đợt thử tiếp để đọc đủ đối chứng, thời gian, nguồn khóa và lệnh tái lập. Không có lượt nộp server trong đợt này.

**Cấu hình mặc định của CLI Python** (`config.json` ở thư mục gốc, cùng tham số với `configs/portfolio-stage3-exact-unguarded.json`) là Stage 3 Adaptive cộng thêm bước cột orienteering chính xác cho ngày ≤ 140 bước. Trên 16 bản đồ ở hai seed, cấu hình này hơn Adaptive +39 và +9 phần, giữ tối đa hai tiêu chí loại. Đo từng trận chạy riêng lẻ trên các bản đồ nặng nhất, không ngày nào vượt ngân sách. Xem [báo cáo](docs/RESEARCH_EXACT_ROUTES_LIVE.md). Biên dịch kernel C++ trước giờ thi:

```bash
.venv/bin/python -m hexudon prepare
```

Cấu hình baseline cũ được giữ ở `configs/baseline.json`.

`configs/archive/portfolio-stage3-adaptive.json` là cấu hình ứng viên trong đợt benchmark Stage 3 Adaptive so với Stage 2. So với Stage 2, bản này cải thiện 12/16 bản đồ, hòa 4, tăng 102 phần và có 154/154 ngày trong ngân sách offline. Dùng `prepare` để biên dịch các kernel, hoặc `offline --board <fixture>` để chạy thử một bản đồ. Chi tiết về sửa tuyến, cutoff khi chơi live và các cấu hình đối chứng nằm trong [báo cáo Stage 3](docs/RESEARCH_STAGE3_RESULTS.md).

## Cấu hình

- `config.json`: URL server, game ID, tên lượt chạy mặc định (`run_name`), timeout, polling, khoảng đệm deadline và tham số planner.
- `solver` chọn `baseline`, `hybrid`, `coordinated` hoặc `portfolio`; `seed` mặc định là số nguyên `20261108`. Cấu hình riêng: `configs/coordinated-v2.json` và `configs/portfolio-v3.json`. Portfolio-v3 kết hợp kho tuyến, nhiều lịch tanker, restricted master, Beam theo tài nguyên và khả năng tiếp cận cuối ngày. Từ 13/11/2026 cấu hình mặc định dùng `portfolio` với cột orienteering chính xác; [bảng kiểm chứng v3](docs/history/RESEARCH_V3_RESULTS.md) ghi rõ phạm vi, điểm tăng và điểm lùi.
- `secrets/token.txt`: một dòng JWT, không có tiền tố `Bearer`; sửa file này khi token hết hạn. File được bỏ qua bởi Git và có quyền `600`.
- `secrets/token.example.txt`: mẫu token file.
- `docs/`: đề thi, OpenAPI và các snapshot mẫu đầu vào.
- `refer/result.json`: kết quả tham khảo do người dùng cung cấp, giữ nguyên làm mẫu lưu dữ liệu và đối chiếu thuật toán.

Từ 10/11/2026, mã hiện tại tạo seed ngày từ **seed tổng + hash cấu hình trò chơi + ngày**, không dùng game ID. Practice Q01/Q02 có cùng cấu hình nên nhận cùng seed và, khi trạng thái đầu vào/solver/tham số giống nhau, tạo cùng phương án. Hồ sơ mới lưu `seed_derivation`, `seed_config_sha256` và `plan.day_seed`. Các snapshot và bảng điểm lịch sử vẫn dùng quy tắc seed theo ID đã khóa; xem [quy tắc tái lập hiện tại](docs/REPRODUCIBILITY.md).

`token_file` và `output_dir` tính tương đối với vị trí file cấu hình. Token được đọc lại mỗi request; kết quả chạy không chứa token. Client dùng HTTPS, không theo redirect và không tự thử lại POST khi timeout.

`min_request_interval` mặc định 0,35 giây, dùng khóa file trong thư mục tạm để chia sẻ nhịp gọi API giữa các tiến trình cùng server/token file trên Linux. GET gặp HTTP 429 được thử lại tối đa hai lần có chờ; POST không tự gửi lại. Khi cùng game ID được server mở vòng mới với `startsAt` khác, client chặn việc trộn kết quả vào lượt cũ.

## Thu thập bảng điểm các đội

`python -m hexudon scoreboard` chỉ đọc server, không nộp, không chọn xe, không reset. Danh sách ID mặc định lấy từ `benchmarks/maps-20261114/games.json`, gồm 5 Practice mới và 8 Mock. Các 9 ID Practice cũ trả 404 và chỉ còn dùng để chạy offline.

- **Mock:** mỗi bài chạy lại vòng mới khoảng 10 phút một lần, cùng game ID, nên bảng điểm vòng cũ mất khi vòng mới bắt đầu. Mỗi lượt đọc `config`, `state`, `result` của từng bài và lưu ảnh chụp đầy đủ nhất của mỗi vòng vào `artifacts/scoreboard/mock_test-QXX/round-<startsAt>.json`.
- **Practice:** mỗi đội có game riêng. `practice/score` với `"{game_id}:{team_id}"` trả điểm hiện tại của đội đó; danh sách đội lấy từ các bài Mock. Điểm cao nhất từng thấy và mọi thay đổi được giữ trong `practice-QXX/teams.json` và `history.jsonl`, vì đội khác có thể reset và chơi lại.
- **Tên đội:** API game chỉ trả ID. Tên lấy từ service quản lý của web (`/manager/api/question/{game_id}` → `match_id`, rồi `/manager/api/match/{match_id}` → `teams: [{id, name}]`). Tên được lưu ở `artifacts/scoreboard/team_names.json` và làm mới mỗi 40 lượt (khoảng 1 giờ). Trận Mock (14) và Practice (28) có cùng 35 đội. Các ID 6–27 và 49–52 có trong state nhưng không thuộc trận nào.
- Mỗi lượt cập nhật `artifacts/scoreboard/summary.md` và `summary.json`: điểm cao nhất của đội khác, của đội mình và hạng. Thứ tự so sánh: loại toàn trận, tổng loại theo ngày, tổng phần, rồi thời gian phản hồi thấp hơn.

```bash
# Một lượt
.venv/bin/python -m hexudon scoreboard
# Xem tổng hợp đã lưu, không gọi API
.venv/bin/python -m hexudon scoreboard --report
```

Thu liên tục (Mock mỗi 90 giây, Practice mỗi 7 lượt) chạy bằng systemd user service `hexudon-scoreboard`, file `~/.config/systemd/user/hexudon-scoreboard.service`. Service tự chạy khi đăng nhập vào máy, tự khởi động lại sau 60 giây nếu bị dừng, chạy ở mức ưu tiên thấp (`Nice=10`, IO idle) và ghi nối vào `artifacts/scoreboard/watch.log`.

```bash
systemctl --user status hexudon-scoreboard      # trạng thái
systemctl --user restart hexudon-scoreboard     # chạy lại, ví dụ sau khi sửa code
systemctl --user stop hexudon-scoreboard        # dừng đến lần đăng nhập sau
systemctl --user disable --now hexudon-scoreboard  # dừng và bỏ tự chạy
tail -f artifacts/scoreboard/watch.log          # xem từng lượt
```

### Nộp bản baseline để giấu điểm thật

Điểm Practice và Mock của mình đội khác đều đọc được. Để chỉ để lộ bản yếu, nộp solver `baseline` ([configs/baseline.json](configs/baseline.json)); run lưu ở `runs/<game-id>/decoy-baseline`, log ở `artifacts/decoy/`. Bộ thu vẫn giữ điểm cao nhất từng thấy của đội mình, nên bảng so sánh local không đổi.

```bash
# Practice: lưu trận cũ, reset rồi chơi lại bằng baseline (mất điểm đang hiện trên server)
.venv/bin/python -m hexudon --config configs/baseline.json --game-id <practice-id> play --mode practice --reset --run-name decoy-baseline --max-days 60
# Mock: chờ cửa sổ chọn xe của từng bài rồi chơi một vòng bằng baseline (bỏ trống = cả 8 bài)
.venv/bin/python -u experiments/decoy/mock_baseline.py Q01 Q05
```

Mỗi lượt Mock gửi 24 request, cách nhau ít nhất 0,35 giây. Lượt Practice hỏi từng đội đã có game; đội trả 404 được hỏi lại sau mỗi 6 lượt Practice.

## Tổ chức kết quả

Mọi lần chạy đầy đủ, online hoặc offline, dùng chung cấu trúc:

```text
runs/
└── c57bfe4b-55ef-416f-893f-1ccaf86a8b87/
    └── baseline/
        ├── result.json
        └── days/
            ├── day00/
            │   ├── observation.json
            │   ├── plan.json
            │   ├── prediction.json
            │   ├── response.json
            │   ├── replay.json
            │   └── result.json
            ├── day01/
            ├── ...
            └── day09/
```

`state.json` cũng được lưu trong thư mục ngày cho các phiên online mới. `response.json` chỉ có khi đã nhận phản hồi nộp. `replay.json` chỉ có khi có kết quả ngày đã xử lý hoặc mô phỏng offline.

Đặt tên bằng `--run-name`, ví dụ `baseline`, `greedy-v2`, `scarcity-v1`. Tên trùng tự chuyển thành `baseline-02`, `baseline-03` để giữ dữ liệu. Không có timestamp/hash trong tên thư mục; timestamp và mã nhận diện nguồn nằm trong metadata. Mỗi bài có thư mục riêng theo game ID.

### `result.json` tổng

Cấu trúc học từ mẫu `refer/result.json`: lưu `game`, `solver`, `seed`, `players`, `agents`, `days`, `complete_match`, `final` và `rows`. Các trường bổ sung:

| Trường | Ý nghĩa |
|---|---|
| `schema_version` | Phiên bản định dạng kết quả |
| `run_name`, `mode`, `team_id` | Danh tính lượt chạy, chế độ và đội |
| `config`, `planner` | Snapshot bản đồ, lịch ngày và tham số thuật toán |
| `provenance`, `board_sha256` | Nguồn dữ liệu, dấu vân tay cấu hình; mã nguồn solver được nhận diện cho lượt mới |
| `status`, `started_at`, `finished_at` | Trạng thái và thời điểm; thời điểm dùng múi giờ Việt Nam |
| `final` | Bộ điểm `[loại toàn trận, tổng loại theo ngày, tổng phần]`, so từ trái sang phải |
| `final_source` | `prediction`, `simulator` hoặc `server`; phân biệt điểm dự đoán với kết quả thực |
| `recorded_days`, `submitted_days`, `resolved_days` | Số ngày có hồ sơ, được chấp nhận và có kết quả xử lý |
| `verification` | Số ngày khớp replay, ngày sai khác, kiểm tra điểm tổng với replay |
| `timing` | Tổng/trung bình/lớn nhất và số mẫu đo cho từng loại thời gian |
| `server`, `server_state` | Phản hồi server gốc để đối chiếu |
| `rows` | Hồ sơ từng ngày gồm observation, plan, runtime, submission, result, opponents và đường dẫn dữ liệu ngày |
| `events` | Chọn Agent, reset, lỗi hoặc thiếu replay |

`submitted_days` do chương trình đếm từ từng phản hồi thực tế; số liệu gốc của server được giữ trong `server`, kể cả khi server trả bộ đếm khác.

### Hồ sơ từng ngày

`days/dayNN/result.json` chứa cùng hồ sơ với phần tử tương ứng trong `rows`:

- `observation`: trạng thái đầu ngày, số step, vị trí/nhiên liệu xe, giao thông, đối thủ và deadline nếu có.
- `plan`: hành động đã chọn, điểm dự đoán, chuỗi đã lấy/còn thiếu, điểm lũy kế, lịch hẹn tiếp nhiên liệu, tồn kho và traffic dự đoán.
- `runtime`: `planning_seconds`, `validation_seconds`, `submit_seconds`, `cpu_seconds`. Thời gian planner được đo riêng, không gộp latency POST. CPU là thời gian CPU của planner.
- `submission`: trạng thái được chấp nhận và phản hồi gốc. Timeout hoặc không nhận được xác nhận để `accepted: null`.
- `result`: kết quả sau xử lý, nguồn kết quả, điểm ngày/lũy kế, xe cuối ngày và chỉ số từng xe: phần thu được, step di chuyển/chờ, nhiên liệu tiêu thụ/được cấp.
- `verification`: đối chiếu dự đoán với replay. Nếu sai khác, replay và điểm thực vẫn được giữ; chỉ số tái dựng chưa khớp được đánh dấu rõ.

`complete_match` chỉ là `true` khi có kết quả đủ tất cả ngày và không có sai khác kiểm chứng. Một lượt bị dừng, nộp lỗi, chỉ dự đoán hoặc thiếu replay có trạng thái rõ ràng; hồ sơ đã ghi không bị mất. Các trường chưa đo được để `null` thay vì điền số 0.

Nếu dùng `--reset`, dữ liệu trận trước được lưu trong trường `before_reset` của file tổng trước khi gọi API reset. Cấu trúc thư mục lượt chạy vẫn chỉ gồm `days` và `result.json`.

Lượt baseline được giữ lại hiện có điểm **(20, 199, 502)**, 10/10 phương án được chấp nhận và toàn bộ replay khớp mô phỏng. Nó được chuyển từ layout cũ: các thời gian planner/API riêng và thời điểm kết thúc lịch sử không có dữ liệu nên để `null`. Mẫu `refer/result.json` giữ độc lập; không dùng điểm hay số liệu tìm kiếm của mẫu làm kết quả baseline.

## Các lệnh chính

```bash
# Xác thực và đọc trạng thái
python -m hexudon auth
python -m hexudon status

# Chọn Agent trong cửa sổ chọn xe: 1 tiếp nhiên liệu, 3 tuần tra
python -m hexudon select --types 1 0 0 0

# Chạy offline; mặc định tạo baseline-offline dưới thư mục game
python -m hexudon offline
python -m hexudon offline --run-name greedy-test

# Bản hybrid; các option chung nằm trước tên lệnh
python -m hexudon --solver hybrid --seed 20261108 offline --run-name hybrid-v1-test

# Bản thử v2; không huấn luyện, không rollout ngày tương lai
python -m hexudon --config configs/coordinated-v2.json offline --board benchmarks/coordinated-v2/inputs/c57bfe4b-55ef-416f-893f-1ccaf86a8b87.json --run-name coordinated-v2-test

# Chạy tiếp bài luyện tập; --reset dùng khi muốn lưu trận cũ và chơi lại
python -m hexudon play --mode practice --watch --run-name baseline
python -m hexudon play --mode practice --reset --watch --run-name baseline

# Trận theo deadline thật hoặc luyện tập cạnh tranh
python -m hexudon play --mode live --watch --run-name live-greedy
python -m hexudon play --mode competitive --watch --run-name competitive-greedy

# Đổi bài; đặt option chung trước tên lệnh
python -m hexudon --game-id NEW_GAME_ID play --mode practice --watch --run-name baseline

# Đối chiếu replay của baseline mặc định hoặc một lượt cụ thể
python -m hexudon --config configs/baseline.json verify-replay
python -m hexudon verify-replay --run runs/GAME_ID/greedy-test

# Lấy kết quả/replay đã xử lý cho một lượt online đã lưu (cùng vòng startsAt)
python -m hexudon refresh --run runs/GAME_ID/RUN_NAME

# Thử một phương án riêng, lưu ngoài runs (đây không phải lượt chạy đầy đủ)
python -m hexudon plan --output artifacts/plan.json
python -m hexudon submit --mode practice --plan artifacts/plan.json
python -m hexudon simulate --state INPUT_DAY.json --plan artifacts/plan.json
```

`--max-days N` giới hạn số ngày nộp trong một lần chạy; `--max-wait SECONDS` giới hạn thời gian chờ giữa hai ngày. Dữ liệu một lượt chạy tiếp từ giữa trận có thể thiếu những ngày trước, khi đó `complete_match` là `false` dù server đã hoàn thành trận.

`--reset` chỉ dùng cho bài luyện tập riêng của đội. CLI không reset live/competitive. Khi POST timeout, đọc trạng thái/lịch sử trước khi nộp lại vì server có thể đã nhận lệnh; client không tự gửi lặp.

## Cấu trúc dự án (từ 18/12/2026)

```
chung_ket/             LƯU TRỮ vòng chung kết 10/12 (chỉ đọc; xem chung_ket/README.md)
  toi/                 bản IUH.Vichdo đã thi: hexudon-tt (HEXA4U + ALNS + trọng tài), host_lan, script 2 máy
  vu/                  IUH.Brainiac: hexthi (M3 + HEXA5duo + opp_model), procon2026-hexa (mã HEXA)
  maps/                vn-2026 (15 cấu hình thi), host (bộ map host), level40-20261207
  logs/                client log 9–10/12, trạng thái trọng tài, log máy 2, 3 game thử 9/12
hexudon/               mã solver nghiên cứu (gói Python)
  core/ app/ solvers/ patrol/ tanker/ cover/ native/   (xem bảng module bên dưới)
config.json            cấu hình mặc định của CLI Python (Stage 3 Exact)
configs/               cấu hình theo từng thế hệ solver; configs/archive/ là biến thể đã loại
tests/                 pytest (chạy bằng .venv/bin/python -m pytest -q tests)
experiments/           mỗi đợt nghiên cứu một thư mục: goal2..goal7, tt_vn26, tt_vn26b, decoy/, legacy/
reports/               báo cáo theo đợt, tên <chủ-đề>-<yyyymmdd>/ (vd. chung-ket-20261210)
artifacts/             kết quả thí nghiệm theo đợt (không đưa vào git); hiện còn tt-vn26*, tạo lại khi chạy
runs/                  hồ sơ trận do CLI tạo khi chạy (không đưa vào git); đã dọn 18/12
benchmarks/            bộ map cố định cho test và so sánh
versions/              bản đóng băng của từng solver chính
external/              mã bên ngoài: kietlucvu-20261201, m2plus-20261202, src_m2csc-20261202
docs/                  tài liệu hiện hành; docs/history/, docs/reference/ (đề, API), docs/papers/
tools/                 script tiện ích một lần
secrets/               token (không đưa vào git)
build/native/          binary C++ build theo hash mã nguồn (không đưa vào git)
```

**Quy ước cho đợt tới:** mã thí nghiệm mới vào `experiments/<tên>-<yyyymmdd>/`, kết quả vào `artifacts/<tên>-<yyyymmdd>/`,
báo cáo vào `reports/<tên>-<yyyymmdd>/`, gói thi mới vào `deliverables/<tên>-<yyyymmdd>/` (tạo lại khi cần).
Không ghi vào `chung_ket/`; nếu cần chạy lại bản thi thì sao chép ra `experiments/`.

Tên module cũ dạng `hexudon.team_cover` vẫn import được (bí danh tới `hexudon.cover.team_cover`).

Lần dọn 18/12/2026 (xóa hẳn, khoảng 14 GB): replay host cục bộ, ổ WSL trong `PROCON.zip`, `artifacts/` cũ (trừ tt-vn26*),
`runs/` cũ, `deliverables/` (hơn 50 gói PvP), `PROCON_AI/`, `PROCON-CODEX/`, `PvP/`, `full_log/`, `refer/`, `.venv-ml/`
và mọi zip đã có bản giải nén. Link trong docs/history, docs/SOLUTION_TOT_NHAT_HIEN_TAI.md và memory tới các thư mục
này sẽ không mở được. Chi tiết: [kế hoạch dọn](reports/chung-ket-20261210/KE_HOACH_DON_DEP.md).

| Module | Vai trò |
|---|---|
| `app/api.py` | Cấu hình, xác thực, đọc/chọn xe/nộp/reset |
| `core/models.py` | Địa hình, Agent, láng giềng lục giác và chi phí |
| `core/simulator.py` | Diễn tiến đồng thời theo step, nhiên liệu, tồn kho, điểm, giao thông |
| `core/routing.py` | Dijkstra theo thời gian và đường ít nhiên liệu |
| `solvers/greedy.py` | Phân chia mục tiêu và hẹn tiếp nhiên liệu |
| `solvers/hybrid.py` | Beam tạo seed, ALNS tái phân công và decoder điểm hẹn di động |
| `solvers/research_v3.py` | Solver portfolio (Stage 2–4) |
| `solvers/planning.py` | Chọn solver và suy ra seed ổn định cho từng game/ngày |
| `core/records.py` | Định dạng kết quả, chỉ số từng xe, lưu an toàn và kiểm chứng replay |
| `app/runner.py` | Chạy trận online/offline, đo thời gian và lưu hồ sơ |
| `app/cli.py` | Tham số dòng lệnh và các thao tác đơn lẻ |

## Quy ước luật và baseline

- Địa hình: `0` đồng bằng, `1` đường, `2` núi, `3` ao. Agent: `0` tuần tra, `1` tiếp nhiên liệu.
- Hướng `0..5`: NW, NE, E, SE, SW, W. Lệnh `-n` đợi `n` step. `actions[i]` là chuỗi lệnh của xe `i`.
- Server yêu cầu chuỗi lệnh của mỗi xe dùng đúng số step của ngày. Các lệnh `play`, `plan` và `submit` tự thêm lệnh chờ cuối ngày khi tuyến kết thúc sớm; quỹ đạo, điểm và giao thông không đổi so với chờ ngầm trong simulator.
- Chi phí tính theo ô xuất phát: đồng bằng 2 step/1 nhiên liệu; núi 3/2; đường 1, 2 hoặc 4 step/2 theo trạng thái 0, 1, 2. Ao không đi được. Xe tiếp nhiên liệu không tiêu tốn nhiên liệu.
- Xe đến đích sau khi đủ step; nạp đầy tự động khi cùng ô với xe tiếp nhiên liệu. Có thể cùng chiếm một ô.
- Mỗi xe lấy tối đa một phần tại mỗi điểm mỗi ngày. Tồn kho dùng chung trong đội và được bổ sung mỗi ngày. Vị trí/nhiên liệu giữ qua ngày.
- Giao thông dùng thời gian chiếm ô đường của tất cả đội trong hai ngày trước, chia số đội. Online đọc giao thông thật; offline chỉ dự báo từ đội mình.

Greedy ưu tiên loại chưa có trong trận, rồi loại chưa có trong ngày, rồi số phần. Trong cùng mức ưu tiên, chọn xe đến sớm nhất. Các xe dùng chung đặt chỗ tồn kho và ghi nhận điểm nằm trên đường. Xe hỗ trợ tới điểm cuối tuyến đã lập của xe thiếu nhiên liệu, chờ một step cùng ô trước khi đi tiếp. Mọi phương án đều được mô phỏng kiểm tra trước khi gửi. Thuật toán chưa thay đổi trong lần tổ chức lại dữ liệu này.

## Kiểm thử

```bash
python -m pytest -q
python -m hexudon --config configs/baseline.json verify-replay
```

Test hồi quy đọc trực tiếp lượt baseline mới, không phụ thuộc các thư mục timestamp/reference cũ. Trên máy chưa có lượt lưu này, test replay thực tế được bỏ qua. Chế độ practice đã được kiểm chứng bằng server; live/competitive có kiểm thử luồng giả lập, chưa có trận thi thật để đo độ trễ deadline.

Thí nghiệm oracle tìm đường, dùng ba trace truy vấn ngày 0 đã lưu:

```bash
python experiments/legacy/benchmark_routing.py --repeats 3
```

Script so Dijkstra cache nguồn, Dijkstra thêm cache cặp và A* cache cặp; kiểm tra các cặp chi phí trả về bằng nhau. Nó không thay solver baseline và không nộp server. Số liệu được lưu ở `artifacts/research/router-benchmark.json`.

Nguồn baseline trước cải tiến nằm trong `versions/baseline-v1/`; nguồn hybrid chốt cho phép so sánh nằm trong `versions/hybrid-v1/`. Tái lập cả hai trên 17 bài bằng cùng cấu hình và seed:

```bash
PYTHONHASHSEED=0 .venv/bin/python benchmarks/comparison-v1/reproduce.py
```

Lệnh dùng fixture và mã đã khóa, không gọi API; mỗi solver được chạy hai lần trong các tiến trình mới và so hash toàn bộ diễn tiến. Xem `benchmarks/comparison-v1/summary.json` và tài liệu so sánh để đọc kết quả.

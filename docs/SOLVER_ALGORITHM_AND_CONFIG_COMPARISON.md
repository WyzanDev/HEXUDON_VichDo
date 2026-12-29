# Thuật toán và cấu hình: baseline-v1, hybrid-v1, coordinated-v2

Ngày cập nhật: **09/11/2026**. Tài liệu đối chiếu mã nguồn đã chụp và cấu hình thực sự dùng trong benchmark.

**Coordinated-v2 là solver tốt nhất trong ba phiên bản đã chốt trên 17 bài hiện có:** thắng baseline-v1 và hybrid-v1 ở 17/17 ID. Bản này thắng Reference tốt nhất ở 7/8 ID có đối chứng; Practice Q08 vẫn thua. Đây là kết quả offline trên các bài đã biết, chưa phải bảo đảm cho bài mới hoặc thi đấu online.

“Tốt nhất từng ghi nhận” trong báo cáo thành tích có thể đến từ nhiều biến thể thử nghiệm khác nhau. Tài liệu này lấy **một solver duy nhất, coordinated-v2**, làm phương pháp hiện tại để so với hai bản cũ. Các biến thể có điểm cao hơn ở một số bài được ghi riêng ở mục 10.

## 1. Bảng đối chiếu tổng quan

| Thành phần | Baseline-v1 | Hybrid-v1 | Coordinated-v2 |
| --- | --- | --- | --- |
| Giá trị `solver` trong CLI/config | `baseline` | `hybrid` | `coordinated` |
| Biểu diễn phương án | Lập trực tiếp lịch di chuyển/chờ | Danh sách mục tiêu của từng xe, giải mã thành lịch | Cùng dạng mục tiêu và decoder của hybrid-v1 |
| Khởi tạo | Một phương án Greedy | Greedy và các tiền tố Beam | Greedy, 12 bộ khung phủ nhãn hiệu; thêm Beam phủ loại khi cần |
| Tìm đường | Dijkstra có cache cây theo nguồn | Dijkstra, thêm cache tuyến theo cặp | Giữ nguyên router của hybrid-v1 |
| Chọn điểm | Ưu tiên loại mới, rồi đến sớm | Greedy trong decoder, có Beam/ALNS sửa mục tiêu | Khởi tạo theo độ hiếm/regret, cứu loại thiếu, tìm kiếm nhiều phân công |
| Beam | Không có | Width 4, depth 6, branch 6 | Beam phủ loại width 96, branch 16, chỉ chạy khi còn thiếu loại |
| ALNS | Không có | 32 vòng | 256 vòng, đổi mức phá tuyến và khởi động lại |
| Sửa tuyến cuối | Không có | Thông qua ALNS | Chuyển đoạn 1–2 điểm, đảo tuyến, đổi điểm và đổi phần cuối tuyến giữa hai xe |
| Điểm hẹn tiếp nhiên liệu | Cuối tuyến đã lập của patrol | Patrol/tanker có thể cùng di chuyển tới điểm hẹn | Giữ decoder tiếp nhiên liệu của hybrid-v1 |
| Học máy / huấn luyện | Không | Không | Không |
| Rollout ngày tương lai trong planner | Không | Không | Không |
| Kiểm tra phương án | Simulator ngày hiện tại | Simulator ngày hiện tại | Simulator ngày hiện tại |

Phần nâng cấp chính của v2 là **tìm kiếm phân công và sửa tuyến phối hợp**. Cả ba bản vẫn dùng Dijkstra; v2 chưa chuyển sang A*, D* hoặc tìm đầy đủ tập đường Pareto thời gian–nhiên liệu.

## 2. Điều kiện và cấu hình chung

| Tham số / điều kiện | Giá trị dùng để so sánh |
| --- | --- |
| Master seed | `20261108` |
| Python tái lập | CPython `3.14.4` |
| Hash seed của Python | `PYTHONHASHSEED=0` |
| Số lần lặp | 2 tiến trình độc lập cho mỗi solver trên mỗi ID |
| Số xe tiếp nhiên liệu | `refuelers = 1` |
| Chọn vai trò ban đầu | Agent 0 là tanker; các Agent còn lại là patrol |
| Ngưỡng nạp dự kiến | `refuel_threshold = 0.25` |
| Bản đồ, tồn kho, nhiên liệu, số đội, lịch ngày | Cùng fixture đầu trận của từng game ID |
| Giao thông đối thủ trong benchmark | Đóng góp bằng 0; vẫn chia lưu lượng theo `players` của bài |
| Diễn tiến trận | Mỗi solver tự tạo trạng thái/giao thông của ngày sau từ hành động của mình |
| Ngân sách tìm kiếm | Số vòng/số nhánh cố định; thời gian được đo, không quyết định dừng tìm kiếm |

Tồn kho được đặt lại mỗi ngày theo luật. Vị trí và nhiên liệu của xe được chuyển tiếp. Các solver phối hợp trên tồn kho chung và lịch tiếp nhiên liệu; luật cho phép các xe cùng ô, nên đây không phải bài tránh va chạm chuẩn.

### Seed từng ngày

Phần này mô tả các bản benchmark đã khóa. Từ 10/11/2026, mã chạy hiện tại dùng [seed theo cấu hình](REPRODUCIBILITY.md), vì vậy đầu vào trùng nhận cùng seed dù khác game ID.

Hybrid-v1 và coordinated-v2 dùng `random.Random(seed_day)` riêng cho mỗi ngày:

```python
seed_day = int.from_bytes(
    sha256(f"hexudon-v1|{master_seed}|{game_id}|{day}".encode()).digest()[:8],
    "big",
)
```

Ngày bắt đầu từ 0. Cùng master seed nhưng khác ID có thể tạo quỹ đạo khác nhau, kể cả khi hai ID có chung bản đồ. Baseline-v1 không dùng lựa chọn ngẫu nhiên; seed vẫn được ghi trong hồ sơ benchmark.

### Mục tiêu và tiêu chí chọn phương án

Điểm trọn trận là bộ `(A,B,C)`, so từ trái sang phải:

1. `A`: số loại udon khác nhau trong cả trận.
2. `B`: tổng số loại khác nhau theo từng ngày.
3. `C`: tổng số phần thu được.

Hybrid-v1 và coordinated-v2 so các phương án của **ngày hiện tại** bằng khóa:

```text
K(plan) = (
    số loại trong hợp của các ngày trước và ngày hiện tại,
    số loại của ngày hiện tại,
    số phần của ngày hiện tại,
    tổng nhiên liệu cuối ngày của các patrol
)
```

Nhiên liệu là tiêu chí phụ của thuật toán khi ba thành phần trước bằng nhau, không phải thành phần điểm chính thức. Các tổng điểm từ ngày trước là hằng số khi so candidate cùng ngày nên không cần cộng vào khóa.

Hai solver nâng cao giữ Greedy làm phương án dự phòng và chỉ thay bằng candidate có `K` tốt hơn. Điều này bảo toàn ba thành phần điểm so với Greedy **trên cùng trạng thái đầu ngày**; không bảo đảm tốt hơn Greedy cho cả trận vì trạng thái các ngày sau sẽ khác nhau.

## 3. Các tham số tìm kiếm có hiệu lực

| Khóa | Baseline-v1 | Hybrid-v1 | Coordinated-v2 |
| --- | ---: | ---: | ---: |
| `refuelers` | 1 | 1 | 1 |
| `refuel_threshold` | 0.25 | 0.25 | 0.25 |
| `beam_width` | Không dùng | 4 | Không dùng |
| `beam_depth` | Không dùng | 6 | Không dùng |
| `branch_factor` | Không dùng | 6 | Không dùng |
| `coverage_seeds` | Không dùng | Không dùng | 12 |
| `coverage_beam_width` | Không dùng | Không dùng | 96 |
| `coverage_beam_branches` | Không dùng | Không dùng | 16 |
| `alns_iterations` | Không dùng | 32 | 256 |
| `destroy_fraction` | Không dùng | 0.20 | 0.20, tăng lên 0.40 mỗi 4 vòng |
| `rescue_candidates` | Không dùng | Không dùng | 48 |
| `local_candidates` | Không dùng | Không dùng | 32 |
| `exchange_candidates` | Không dùng | Không dùng | 48 |
| `exchange_rounds` | Không dùng | Không dùng | Tối đa 3 |

Baseline bỏ qua phần `planner.search`, dù cấu hình benchmark chung v1 có chứa các khóa cho hybrid. Khi chạy v2, cần dùng cấu hình riêng: nếu chỉ thêm `--solver coordinated` vào cấu hình gốc, giá trị `alns_iterations=32` trong file gốc sẽ ghi đè mặc định 256 của v2.

Các điều khiển sau nằm trong mã v2, chưa là khóa cấu hình riêng:

| Cơ chế | Giá trị / cách dùng |
| --- | --- |
| Khoảng khởi động lại ALNS | Mỗi 16 vòng, gồm vòng chỉ số 0 |
| Nhóm dùng để khởi động lại | Luân phiên trong tối đa 6 danh sách mục tiêu có khóa tốt nhất trong archive |
| Chu kỳ cứu loại thiếu | Sau mỗi 32 vòng ALNS |
| Local transfer/reversal | Tối đa 2 lượt, dừng sớm nếu khóa tốt nhất không đổi |
| Nhánh xấu hơn trạng thái hiện tại | Xác suất nhận 0.08; incumbent tốt nhất vẫn được giữ riêng |
| Trọng số 4 toán tử phá tuyến | Khởi đầu bằng 1; cộng 4 nếu cải thiện incumbent theo toàn bộ `K` |
| Candidate trả về từ Beam phủ loại | Tối đa 8 bộ khung |

Tỷ lệ phá 20%/40% là mức yêu cầu cho toán tử. Phá theo cả nhãn hiệu hoặc theo đoạn tuyến có thể lấy số điểm thực tế khác tỷ lệ đó. Trọng số ALNS cập nhật bằng quy tắc viết tay trong lúc giải, không phải huấn luyện mô hình.

## 4. Baseline-v1: Greedy phối hợp tiếp nhiên liệu

### 4.1. Lập tuyến

Với từng cặp patrol–điểm còn tồn kho và xe chưa ghé, router thử đường nhanh nhất, sau đó đường ít nhiên liệu nhất nếu cần. Tuyến phải nằm trong số step và nhiên liệu còn lại.

Greedy chọn cặp theo thứ tự ưu tiên:

```text
loại mới trong cả trận
→ loại mới trong ngày
→ thời điểm tới sớm hơn
→ thời gian đi ngắn hơn
→ nhiên liệu đi ít hơn
→ chỉ số xe/điểm để phá hòa ổn định
```

Khi nối một tuyến, các điểm udon đi qua cũng được ghi nhận và đặt chỗ tồn kho. Baseline không lập nhiều phương án rồi sửa lại các quyết định đã chọn.

### 4.2. Tiếp nhiên liệu

Khi xe cần hỗ trợ, tanker tới vị trí cuối tuyến đã lập của patrol. Hai xe chờ để cùng có mặt tại điểm hẹn; dùng thêm một step đồng bộ, rồi tiếp tục lập tuyến. Cuối ngày, tanker còn thời gian tìm cách hỗ trợ patrol có nhiên liệu thấp trong các xe tới kịp.

Chi tiết baseline được giữ tại [BASELINE_ALGORITHM.md](/home/ubuntu/Documents/PROCON/docs/BASELINE_ALGORITHM.md).

## 5. Hybrid-v1: Beam + ALNS + decoder phối hợp

### 5.1. Biểu diễn và giải mã

Phương án tìm kiếm là `goals[i]`: chuỗi điểm mục tiêu của Agent `i`. Decoder biến các chuỗi này thành lệnh di chuyển/chờ, theo dõi nhiên liệu, tồn kho đặt chỗ, các lần ghé và lịch tanker. Sau khi xử lý mục tiêu, nó có thể điền thêm điểm bằng Greedy.

Khi cần nạp, decoder thử tối đa bốn điểm hẹn gốc: vị trí patrol, vị trí tanker, mục tiêu và một ô giữa trên đường tới mục tiêu. Patrol cũng có thể di chuyển tới điểm hẹn. Cả v1 và v2 dùng decoder này.

Mỗi candidate được kiểm tra bằng simulator của ngày hiện tại. Cơ chế đặt chỗ/lọc tuyến trong decoder là heuristic; điểm và trạng thái cuối được lấy từ simulator.

### 5.2. Beam và ALNS

1. Tạo Greedy làm incumbent.
2. Beam mở các tiền tố danh sách mục tiêu, width 4, tối đa 6 mức, mỗi node mở tối đa 6 nhánh.
3. Giải mã và điền tiếp Greedy cho các tiền tố Beam cùng mục tiêu lấy từ baseline.
4. Chạy 32 vòng ALNS: phá một phần mục tiêu, dựng lại bằng regret-2 insertion, giải mã rồi so khóa `K`.
5. Kiểm tra lại phương án tốt nhất trước khi trả về.

Bốn toán tử phá là ngẫu nhiên, nhóm gần một điểm neo, đoạn liên tiếp của một tuyến và nhóm cùng nhãn hiệu. Regret-2 ưu tiên điểm có chênh lệch chi phí lớn giữa cách chèn tốt nhất và cách chèn tốt thứ hai.

Khi candidate kém trạng thái hiện tại, v1 có xác suất chấp nhận giảm dần theo `0.12 × (1 - iteration / iterations)`. Incumbent tốt nhất được giữ riêng.

## 6. Coordinated-v2: phủ nhãn hiệu và sửa phân công chung

```mermaid
flowchart TD
    I[Trạng thái ngày hiện tại] --> G[Greedy làm phương án dự phòng]
    G --> S[12 bộ khung phủ nhãn hiệu]
    S --> Q{Còn thiếu loại?}
    Q -->|Có| B[Beam phủ loại: width 96, branch 16]
    Q -->|Không| A[ALNS 256 vòng]
    B --> A
    A --> L[Chuyển đoạn và đảo tuyến: tối đa 2 lượt]
    L --> X[Đổi điểm và phần cuối tuyến: tối đa 3 lượt]
    X --> V[Kiểm tra lại incumbent]
    V --> O[Hành động, kết quả ngày, diagnostics]
```

Ở các bước tìm kiếm, candidate đi qua decoder và simulator ngày hiện tại trước khi được xét thay incumbent. Sơ đồ không có rollout sang ngày kế tiếp.

### 6.1. Mười hai bộ khung phủ nhãn hiệu

Nhóm các điểm theo loại udon và tìm một lần ghé đại diện cho mỗi loại. Xét chèn vào các vị trí trên tuyến của mọi patrol, với chi phí tăng thêm:

```text
delta = time(before, point) + time(point, after) - time(before, after)
```

Nếu chèn ở cuối tuyến thì chỉ tính `time(before, point)`.

Các bộ khung luân phiên ưu tiên loại chưa có trong trận, độ hiếm `1 / số_điểm_của_loại`, regret và chi phí chèn. Chi phí còn được điều chỉnh theo tải tuyến; từ mode 3 có hệ số ngẫu nhiên trong `[0.65,1.35]` lấy từ RNG đã đặt seed.

Mục đích là tạo nhiều phân công khác nhau trước khi Greedy điền số phần. Bộ lọc độ dài tuyến chỉ là kiểm tra xây dựng; nhiên liệu, lịch hẹn và phần thu thực tế được kiểm tra khi giải mã/mô phỏng.

### 6.2. Beam chuyên cứu độ phủ

Chỉ chạy khi các seed chưa tìm được phương án lấy đủ mọi loại có tồn kho dương. Trạng thái gồm tập loại đã lấy dạng bitmask, vị trí/thời gian/nhiên liệu của các patrol và danh sách mục tiêu của từng xe.

Mỗi bước gán một điểm thuộc loại còn thiếu cho một patrol. Nếu một loại còn thiếu không thể tới kịp ngay cả theo thời điểm đến sớm nhất của đội hình hiện tại, nhánh bị loại. Xếp hạng còn xét số loại và các thời điểm tới ước tính.

Width là 96, mỗi node giữ tối đa 16 nhánh. Số mức bị chặn bởi số loại, không dùng `beam_depth=6` của v1. Bộ tìm kiếm trả tối đa 8 danh sách mục tiêu để decoder kiểm tra.

Beam này không biểu diễn đầy đủ mọi lịch tanker và có đánh giá lạc quan về nhãn hiệu nhặt dọc đường. Nó là bộ sinh ứng viên có giới hạn, không phải chứng minh tồn tại hoặc tối ưu độ phủ.

### 6.3. ALNS 256 vòng và chèn cứu loại

V2 dùng lại bốn họ toán tử phá/dựng, đồng thời:

- Khởi động lại từ nhóm tối đa 6 phương án đứng đầu mỗi 16 vòng.
- Tăng tỷ lệ phá danh nghĩa từ 20% lên 40% ở các vòng chỉ số chia hết cho 4.
- Sau mỗi 32 vòng, xét tối đa 48 candidate chèn loại còn thiếu. Có thể bỏ một mục tiêu thuộc loại được đại diện nhiều lần để giải phóng thời gian.
- Cho phép nhận candidate kém trạng thái đang đi với xác suất 8%, trong khi luôn giữ incumbent tốt nhất.

Regret repair vẫn dùng chi phí thời gian tuyến làm xấp xỉ; mỗi phép chèn không phải một bài tối ưu đầy đủ lịch nhiên liệu. V2 bổ sung xử lý đường không tồn tại trong các bước sửa, nhưng giữ nguyên cách tìm đường cơ sở.

### 6.4. Sửa tuyến phối hợp sau ALNS

**Local transfer/reversal:** chuyển đoạn 1–2 điểm trong một tuyến hoặc sang xe khác, đảo thứ tự một đoạn. Chọn tối đa 32 candidate có giảm chi phí đi ước tính trong mỗi lượt; chạy tối đa hai lượt.

**Joint exchange:** đổi hai điểm giữa hai xe hoặc đổi cả phần cuối của hai tuyến. Giữ tối đa 48 candidate/lượt, trộn hai cách xếp hạng: giảm tổng thời gian đi và giảm độ dài tuyến lớn nhất trong cặp. Chạy tối đa ba lượt.

Mọi thay đổi đều được giải mã lại, bao gồm lịch nạp và phần tồn kho thực lấy. Candidate có khoảng cách ngắn hơn chưa chắc có điểm tốt hơn; chỉ khi `K` tăng mới thay incumbent.

## 7. Cấu hình chạy hiện tại

File đầy đủ: [configs/coordinated-v2.json](/home/ubuntu/Documents/PROCON/configs/coordinated-v2.json).

```json
{
  "base_url": "https://hexudon.hairbui76.id.vn",
  "game_id": "c57bfe4b-55ef-416f-893f-1ccaf86a8b87",
  "token_file": "../secrets/token.txt",
  "output_dir": "../runs",
  "run_name": "coordinated-v2",
  "solver": "coordinated",
  "seed": 20261108,
  "timeout_seconds": 15,
  "poll_seconds": 1,
  "min_request_interval": 0.35,
  "deadline_margin_seconds": 2,
  "planner": {
    "refuelers": 1,
    "refuel_threshold": 0.25,
    "search": {
      "coverage_seeds": 12,
      "alns_iterations": 256,
      "coverage_beam_width": 96,
      "coverage_beam_branches": 16,
      "destroy_fraction": 0.2,
      "local_candidates": 32,
      "rescue_candidates": 48,
      "exchange_candidates": 48,
      "exchange_rounds": 3
    }
  }
}
```

Đường dẫn token/output được tính theo thư mục chứa file cấu hình. Vì file này ở `configs`, `../secrets/token.txt` trỏ tới token riêng ở thư mục gốc dự án. JWT không nằm trong tài liệu hoặc snapshot nguồn. `game_id` trên là giá trị mặc định của CLI, không phải điều kiện nhận diện bài trong thuật toán.

Cấu hình gốc [config.json](/home/ubuntu/Documents/PROCON/config.json) vẫn chọn `baseline`. Các số liệu benchmark dùng nguồn đã chụp trong `versions`, không phụ thuộc những sửa tiếp theo ở mã workspace.

## 8. Kết quả của ba solver trên cùng bộ đầu vào

Mỗi bộ điểm bên dưới thuộc một trận đầy đủ của đúng solver đó; không ghép thành phần từ nhiều lần chạy. Hai lần lặp cho cùng phương án/diễn tiến. Các cột v2 dùng **bản chốt**, không thay bằng điểm cao hơn của các trial.

### Practice

| Bài | Baseline-v1 | Hybrid-v1 | Coordinated-v2 | Reference tốt nhất |
| --- | --- | --- | --- | --- |
| Q01 | (20,199,502) | (20,198,578) | (20,200,609) | (20,200,602) |
| Q02 | (20,199,502) | (20,199,581) | (20,200,603) | Chưa có |
| Q03 | (20,199,528) | (20,199,599) | (20,200,630) | (20,200,562) |
| Q04 | (20,200,522) | (20,200,591) | (20,200,627) | (20,200,604) |
| Q06 | (15,150,637) | (15,150,701) | (15,150,717) | (15,150,604) |
| Q07 | (15,150,733) | (15,150,781) | (15,150,797) | (15,150,639) |
| Q08 | (15,150,586) | (15,150,642) | (15,150,666) | (15,150,694) |
| Q09 | (15,150,571) | (15,150,646) | (15,150,670) | (15,150,666) |
| Q10 | (15,148,611) | (15,150,659) | (15,150,669) | (15,150,633) |

### Mock Test — offline

| Bài | Baseline-v1 | Hybrid-v1 | Coordinated-v2 | Reference tốt nhất |
| --- | --- | --- | --- | --- |
| Q01 | (20,200,598) | (20,199,691) | (20,200,706) | Chưa có |
| Q02 | (20,199,604) | (20,200,690) | (20,200,721) | Chưa có |
| Q03 | (20,200,628) | (20,200,752) | (20,200,788) | Chưa có |
| Q04 | (20,200,561) | (20,200,658) | (20,200,700) | Chưa có |
| Q05 | (15,150,810) | (15,150,865) | (15,150,901) | Chưa có |
| Q06 | (15,150,676) | (15,150,776) | (15,150,824) | Chưa có |
| Q11 | (16,112,261) | (16,112,298) | (16,112,310) | Chưa có |
| Q18 | (16,109,234) | (16,112,283) | (16,112,301) | Chưa có |

### Đọc kết quả

- V2 thắng baseline-v1 **17/17**, thắng hybrid-v1 **17/17**: 9 Practice và 8 Mock.
- Hybrid-v1 trước đó thắng baseline 15/17; hai ca thua là Practice Q01 và Mock Q01, do tổng loại theo ngày giảm. V2 đã khôi phục đủ loại trong hai ca đã đo.
- So Reference tốt nhất ở đúng ID: v2 **7 thắng, 0 hòa, 1 thua**. Practice Q08 của v2 còn thiếu 28 phần; trial tốt nhất ở bài này đạt 675, vẫn thiếu 19 phần.
- Reference hiện không có điểm cho các ID Mock hoặc Practice Q02. Không lấy điểm Practice cùng số câu để thay thế; số đội và giao thông có thể khác.
- Mỗi solver có **34 trận / 328 phương án ngày** khi tính cả hai lần lặp. Q11/Q18 có 7 ngày, các bài còn lại có 10 ngày.

17 ID tương ứng 12 nhóm bản đồ/điểm udon, không phải 17 bản đồ độc lập. Đây là các bài đã dùng phát triển, chưa phải đánh giá trên dữ liệu mới.

## 9. Chi phí tính toán và cách diễn giải

Các giá trị sau được gộp theo toàn bộ 328 ngày của mỗi solver, không lấy trung bình không trọng số giữa các bài:

| Solver | Wall trung bình/ngày | CPU trung bình/ngày | Wall lớn nhất/ngày | Mẫu |
| --- | ---: | ---: | ---: | ---: |
| Baseline-v1 | 0.226s | 0.225s | 0.579s | 328 |
| Hybrid-v1 | 0.711s | 0.710s | 1.601s | 328 |
| Coordinated-v2 | 2.341s | 2.336s | 9.799s | 328 |

Chỉ tính thời gian tìm phương án; kiểm chứng bổ sung, ghi file và mạng được tách riêng. Các lượt đo thuộc những đợt benchmark khác nhau. V2 dùng 8 lần số vòng ALNS cùng các bước bổ sung; vì vậy đây là so sánh chất lượng với cùng điều kiện bài, **chưa phải thí nghiệm cùng ngân sách CPU**.

Reference dùng máy khác và ngân sách 3 giây/ngày, 4 luồng. Bảng điểm mô tả thành tích đã ghi, không chứng minh thuật toán v2 nhanh hơn Reference hoặc luôn vượt Reference khi bằng tài nguyên.

Dijkstra được cache theo nguồn/chế độ; hybrid/v2 còn cache tuyến theo cặp và kết quả decode. Chi phí thực tế phụ thuộc số nguồn đường đi và candidate duy nhất. Số vòng cố định giúp tái lập phương án, không làm thời gian wall cố định hoặc bảo đảm mọi deadline online.

## 10. Các trial có điểm riêng cao hơn bản chốt

| Trial | Khác biệt chính | Điểm tốt nhất đang được ghi nhận |
| --- | --- | --- |
| `attempt04` | So hai kiểu điền tuyến: đến sớm và lợi ích trên thời gian đi; chọn candidate tốt hơn trên cùng danh sách mục tiêu | Q03 (20,200,643), Q04 (20,200,630), Q06 (15,150,733), Q07 (15,150,808) |
| `attempt03` | Điền tuyến theo lợi ích nhặt được trên thời gian đi, gồm điểm nhặt dọc đường | Q09 (15,150,678) |
| `attempt07` | Nạp khi cần cho tuyến, thêm các điểm udon làm điểm hẹn; sửa thứ tự tuyến và chèn suất còn lại | Q08 (15,150,675) |
| `attempt01` | Bản thử sớm; còn bản đồ, phương án và diagnostics để phát lại | Q10 (15,150,672); không có snapshot nguồn solver |

Trial 03/04 dùng các mức chính: 12 coverage seeds, ALNS 256, Beam phủ loại 96/16, local 32, rescue 48. Trial 07 dùng thêm `profit_rounds=6`, `profit_candidates=64`, `route_descent_rounds=12`, `completion_policy="arrival"`, `refuel_policy="on_demand"`. Các tham số này thuộc code trial, **không có hiệu lực trong coordinated-v2 đã chốt**.

Nguồn trial và cấu hình nằm trong từng thư mục [artifacts/coordinated-dev](/home/ubuntu/Documents/PROCON/artifacts/coordinated-dev). Điểm trọn trận đã được phát lại trước khi đưa vào bảng thành tích. Chọn điểm tốt nhất sau khi đã thấy kết quả của từng bài không tạo thành một solver triển khai duy nhất; chưa có bộ chọn tự động tái hiện cả cột “tốt nhất ghi nhận”.

## 11. Cách chạy và tái lập

### 11.1. Thử ba solver bằng CLI workspace

Chạy từ thư mục dự án. Các lệnh sau đều là offline, không cần gọi API hoặc đọc token:

```bash
cd /home/ubuntu/Documents/PROCON

# Baseline: search keys trong config gốc được bỏ qua
PYTHONHASHSEED=0 .venv/bin/python -m hexudon \
  --config config.json --solver baseline --seed 20261108 \
  offline --board benchmarks/comparison-v1/inputs/c57bfe4b-55ef-416f-893f-1ccaf86a8b87.json \
  --run-name baseline-doc-example

# Hybrid cũ: Beam 4/6/6, ALNS 32
PYTHONHASHSEED=0 .venv/bin/python -m hexudon \
  --config config.json --solver hybrid --seed 20261108 \
  offline --board benchmarks/comparison-v1/inputs/c57bfe4b-55ef-416f-893f-1ccaf86a8b87.json \
  --run-name hybrid-doc-example

# V2: dùng file cấu hình riêng với đủ tham số
PYTHONHASHSEED=0 .venv/bin/python -m hexudon \
  --config configs/coordinated-v2.json \
  offline --board benchmarks/comparison-v1/inputs/c57bfe4b-55ef-416f-893f-1ccaf86a8b87.json \
  --run-name coordinated-doc-example
```

Để đổi bài qua CLI, truyền **cả `--game-id` và file `--board` tương ứng**. Trong snapshot benchmark lịch sử, ID ảnh hưởng seed ngày và thư mục lưu; mã hiện tại dùng cấu hình bài để tạo seed. Mọi option chung như `--game-id`, `--seed`, `--solver` đứng trước tên lệnh `offline`.

### 11.2. Tái lập đúng nguồn đã tạo bảng điểm

```bash
cd /home/ubuntu/Documents/PROCON

# Baseline-v1 và hybrid-v1: 17 bài, mỗi solver hai lần lặp
PYTHONHASHSEED=0 .venv/bin/python benchmarks/comparison-v1/reproduce.py

# V2: tám Practice có Reference
PYTHONHASHSEED=0 .venv/bin/python benchmarks/coordinated-v2/reproduce.py

# V2: tám Mock và Practice Q02 còn lại
PYTHONHASHSEED=0 .venv/bin/python benchmarks/coordinated-v2-mock/reproduce.py
```

Các harness import nguồn từ snapshot, kiểm tra manifest SHA-256, dùng seed/cấu hình/fixture đã khóa. Chạy lại tạo lượt mới với tên có hậu tố nếu trùng, không ghi đè hồ sơ cũ.

Nếu chỉ cần kiểm tra các lượt đã lưu:

```bash
PYTHONHASHSEED=0 .venv/bin/python benchmarks/coordinated-v2/reproduce.py --verify-only
PYTHONHASHSEED=0 .venv/bin/python benchmarks/coordinated-v2-mock/reproduce.py --verify-only
```

Nguồn được kiểm chứng gồm trạng thái đầu/cuối, hành động hợp lệ, nhãn hiệu, điểm cộng dồn và traffic. Hash tái lập loại thời gian đo/timestamp ra khỏi phần diễn tiến. Việc phát lại trọn trận trong benchmark là kiểm tra từng ngày theo diễn tiến của chính solver, không phải rollout các ngày tương lai để chọn candidate trong planner.

## 12. Nguồn kiểm chứng và giới hạn còn lại

| Nội dung | Vị trí |
| --- | --- |
| Nguồn baseline đã chụp | [versions/baseline-v1/source/hexudon](/home/ubuntu/Documents/PROCON/versions/baseline-v1/source/hexudon) |
| Nguồn hybrid đã chụp | [versions/hybrid-v1/source/hexudon](/home/ubuntu/Documents/PROCON/versions/hybrid-v1/source/hexudon) |
| Nguồn v2 đã chụp | [versions/coordinated-v2/source/hexudon/coordinated.py](/home/ubuntu/Documents/PROCON/versions/coordinated-v2/source/hexudon/coordinated.py) |
| Cấu hình benchmark v1 | [comparison-v1/config.json](/home/ubuntu/Documents/PROCON/benchmarks/comparison-v1/config.json) |
| Cấu hình benchmark v2 | [coordinated-v2/config.json](/home/ubuntu/Documents/PROCON/benchmarks/coordinated-v2/config.json) |
| Cấu hình bổ sung Mock | [coordinated-v2-mock/config.json](/home/ubuntu/Documents/PROCON/benchmarks/coordinated-v2-mock/config.json) |
| Bảng điểm baseline/hybrid | [comparison-v1/summary.json](/home/ubuntu/Documents/PROCON/benchmarks/comparison-v1/summary.json) |
| Bảng điểm v2 Practice | [coordinated-v2/summary.json](/home/ubuntu/Documents/PROCON/benchmarks/coordinated-v2/summary.json) |
| Bảng điểm v2 Mock và Q02 | [coordinated-v2-mock/summary.json](/home/ubuntu/Documents/PROCON/benchmarks/coordinated-v2-mock/summary.json) |
| Điểm tốt nhất và nguồn từng trial | [CURRENT_BEST_VS_REFERENCE.md](/home/ubuntu/Documents/PROCON/docs/history/CURRENT_BEST_VS_REFERENCE.md) |

Các giới hạn còn lại của v2:

- Đánh giá ngày hiện tại; chưa tối ưu giá trị vị trí/giao thông cho các ngày còn lại.
- Router chỉ thử hai cực trị thời gian/nhiên liệu, có thể bỏ sót đường đánh đổi khả thi.
- Vai trò xe cố định theo chỉ số; lịch nhiều cuộc hẹn và tồn kho theo thứ tự đến chưa được giải tối ưu chính xác.
- Beam/ALNS/local search đều có giới hạn; tính hợp lệ không đồng nghĩa tối ưu.
- Mock hiện chỉ được đánh giá offline, chưa có đóng góp lưu lượng đối thủ thật hoặc kết quả nộp của v2.
- Các thay đổi v2 vừa thêm cơ chế mới vừa tăng ngân sách. Chưa có thí nghiệm tách riêng đóng góp từng thành phần trên toàn suite khi bằng CPU.

Đổi thuật toán, cấu hình hoặc fixture cho thử nghiệm mới cần tạo phiên bản/bundle mới để giữ nguyên mốc đã công bố. Tài liệu này không thay đổi solver mặc định, nguồn snapshot hay các lượt chạy đã lưu.

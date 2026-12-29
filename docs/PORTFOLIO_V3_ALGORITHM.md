# Portfolio-v3: kho tuyến, lịch tanker và sinh tuyến theo tài nguyên

Ngày: 09/11/2026. Cấu hình nghiên cứu đã được kiểm chứng hai lần trên đủ 17 ID, sau các phép thử thành phần. Không đổi `config.json` mặc định hoặc sửa snapshot baseline-v1/hybrid-v1/coordinated-v2.

Mục tiêu: ưu tiên điểm cao trong ngân sách thi 30/45 giây/ngày. Chưa có chứng minh tối ưu toàn cục. Không huấn luyện mô hình và không đánh giá ngày tương lai trong planner.

## Điểm và tiêu chí phụ

Luôn so ba thành phần điểm thật theo thứ tự:

```text
(loại đã thu toàn trận, loại của ngày hiện tại, phần của ngày hiện tại)
```

Khi ba thành phần bằng nhau, cấu hình này dùng khả năng tiếp cận tĩnh từ trạng thái cuối ngày rồi mới tới tổng nhiên liệu patrol. Với mỗi patrol và điểm ăn:

```text
access_cost = min trên hai đường nhanh/tiết kiệm:
              thời gian + 3 × max(0, nhiên liệu cần − nhiên liệu còn)

terminal_cost = tổng chi phí tới 6 điểm gần nhất của từng patrol
                + 2 × tổng theo brand (chi phí nhỏ nhất từ một patrol tới một điểm của brand)

key = (loại toàn trận, loại ngày, phần, −terminal_cost, tổng nhiên liệu patrol)
```

Đây là heuristic do dự án thiết kế. Nó không phải dự đoán điểm ngày sau: chỉ dùng bản đồ, trạng thái cuối phương án và tình trạng đường **của ngày hiện tại**. Không sinh quan sát, đường sá hoặc phương án ngày tương lai; không đọc Reference khi lập kế hoạch. Hệ số 3, 6 và 2 là lựa chọn thiết kế hiện tại, chưa được chứng minh tối ưu hoặc kiểm định trên tập chưa dùng phát triển.

## Quy trình trong một ngày

```mermaid
flowchart LR
    S[Trạng thái ngày hiện tại] --> V[Hai lượt coordinated-v2]
    V --> P[Kho tuyến + tiền tố cứu loại + SWAP/cluster DP]
    P --> T[Hai lịch tanker kiểm tra riêng]
    T --> M[Restricted master stock-cap]
    M --> B[Beam theo tài nguyên]
    B --> C[Simulator kiểm tra cả đội]
    C --> A[Phương án + diagnostics]
```

1. Chạy coordinated-v2 từ hai điểm khởi đầu có seed xác định; giữ các phương án đã kiểm tra vào kho chung. Chọn incumbent từ kho theo key trên.
2. Sinh tuyến có tiền tố bắt buộc để cứu brand/khám phá điểm khác; thử tối đa 32 điểm, hai kiểu đuôi trên mỗi patrol.
3. Sửa bằng Cluster Optimization dạng DP và SWAP*: tối đa ba vòng, 64 candidate SWAP* mỗi vòng, hai vị trí chèn tốt được giữ cho mỗi phía.
4. Tạo thêm 12 tuyến một patrol theo thưởng mềm/chi phí đường. Đây là sinh column heuristic, không phải pricing LP chính xác.
5. Chọn tối đa hai lịch tanker khác nhau từ các phương án tốt. Với từng lịch, kiểm tra lại các tuyến patrol, lập restricted master và chọn một tuyến mỗi patrol. Không trộn các lịch tanker mà không kiểm tra.
6. Cải thiện bằng Beam theo thưởng và tài nguyên trên toàn bộ điểm ăn: hai lượt qua các patrol. Mỗi lượt có thể giữ tiền tố đến lần nạp nhiên liệu đầu của incumbent rồi viết lại phần còn lại.
7. Chạy lại simulator đầy đủ cho đội, trả phương án hợp lệ và ghi diagnostics.

V2, bộ sinh tuyến, master và Beam đều kiểm tra **ngày hiện tại**. Benchmark sau đó dùng simulator hiện có để đánh giá cả trận closed-loop, theo phạm vi người dùng đã đồng ý.

Oracle đường đi vẫn là Cached Dijkstra theo tình trạng đường của ngày đang xét, có đường nhanh nhất và đường tiết kiệm nhiên liệu nhất. Hai lựa chọn này chưa phải toàn bộ frontier Pareto thời gian/nhiên liệu; vì vậy DP/master cục bộ cũng không bảo đảm tìm mọi tuyến khả thi trên bản đồ. Đổi oracle sang A* có thể giảm thời gian tra đường; phần tăng điểm của bản này đến từ phân công, tái tổ hợp, sinh tuyến và phân hạng trạng thái cuối ngày.

## Restricted master và điều kiện ghép tuyến

Khi giữ nguyên hành động tanker, nhiên liệu/thời gian của mỗi patrol độc lập với các patrol khác vì không có va chạm và không giới hạn số xe nạp cùng lúc. Mỗi column phải hợp lệ với chính lịch tanker đang xét. Ghi các điểm thực được ghé, gồm cả nhặt dọc đường.

Với một column được chọn cho mỗi patrol:

```text
phần tại p = min(stock[p], số patrol được chọn có ghé p)
```

Brand lấy từ hợp các điểm có phần dương. Công thức này được suy ra từ luật HEXUDON; nó khác ràng buộc cấm hai tuyến cùng phục vụ một điểm của TOP cổ điển. Kiểm tra lại cả đội phải khớp điểm và nhiên liệu mà master dự đoán.

Kernel C++ dùng coordinate ascent để lấy incumbent khả thi, rồi branch-and-bound có cận thưởng biên giảm dần. Giữ tối đa 128 column/patrol, 8.000.000 node và 120.000.000 đơn vị work **cho mỗi lịch tanker**. Chạm giới hạn phải báo `optimal_within_retained_pool=false`; kể cả báo true cũng chỉ chứng minh trên pool đã giữ và một lịch tanker, không phải tối ưu trò chơi.

## Beam sinh tuyến

Trạng thái chứa vị trí, tập điểm đã ghé, tập brand, thời gian, nhiên liệu tiêu thụ và con trỏ truy vết. Mỗi cạnh nhanh/tiết kiệm mang bitmask tất cả điểm ăn đi qua; không chỉ tính điểm đích.

Thưởng một điểm là phần tăng khi giữ tuyến các patrol khác cố định. Giữ tối đa 1024 trạng thái mỗi lớp; loại trạng thái bị trội theo thời gian/nhiên liệu cho cùng tập điểm và điểm cuối. Giữ tám tuyến đầu ra, tối đa 5.000.000 phép mở rộng mỗi lần gọi. Beam có cắt nhánh heuristic; không gọi nó là bộ pricing chính xác.

Tuyến mới không giả định một lần nạp chưa được bảo đảm. Nó dùng nhiên liệu hiện có, hoặc giữ tiền tố của incumbent đến một ranh giới lệnh sau lần nạp đã quan sát bằng simulator. Các lần nạp tình cờ sau đó chỉ được công nhận khi kiểm tra phương án thật.

## Cấu hình và tái lập

Cấu hình môi trường dùng chung với các bản trước: seed `20261108`, một tanker, threshold `0.25`, fixture không đổi, `PYTHONHASHSEED=0`, không thêm traffic đối thủ. Các tham số tìm kiếm là phần thay đổi thuật toán và được lưu rõ trong từng bundle.

Seed của ngày trong snapshot và kết quả lịch sử được trình bày ở tài liệu này:

```text
first_64_bits(SHA256("hexudon-v1|master_seed|game_id|day"))
restart_seed = day_seed XOR ((restart_index + 1) × 0x9E3779B97F4A7C15)
```

Từ 10/11/2026, mã CLI và script phát triển hiện tại dùng seed theo hash cấu hình thay game ID; xem [quy tắc hiện tại](REPRODUCIBILITY.md). Muốn tái lập điểm lịch sử dưới đây phải dùng bundle/snapshot gốc với quy tắc cũ.

Các cutoff là khối lượng tính toán cố định. Watchdog 8 giây của helper là bảo vệ lỗi/treo; nếu chạm nó, lượt chạy bị ghi thất bại, không âm thầm đổi phương án theo thời gian. Binary C++ được khóa theo hash nguồn trong suốt tiến trình.

Nguồn dùng C++17 (`g++ -O3 -DNDEBUG`) và các dependency Python đã khóa. Biên dịch trước khi bắt đầu đồng hồ lập kế hoạch. Các bundle mới lưu `source/`, `config.json`, `search.json`, dependency lock, manifest SHA-256 và `reproduce-command.json`.

```bash
PYTHONHASHSEED=0 .venv/bin/python experiments/legacy/evaluate_research_v3.py \
  --label portfolio-v3-new-run --all \
  --search artifacts/research-v3/portfolio-v3-config.json
```

Để tái lập phiên bản đã lưu, chạy `evaluate.py` **trong bundle đó**, dùng `search.json` của cùng bundle và một label mới. `reproduce-command.json` chứa argv chính xác. Sau khi hoàn tất:

```bash
.venv/bin/python experiments/legacy/audit_research_v3.py portfolio-v3-new-run
```

Audit phát lại độc lập bằng simulator trong snapshot v2, kiểm tra fixture, nguồn, phương án, điểm, traffic, nhiên liệu, hash chuỗi trạng thái/hành động và ngân sách từng ngày. Đo CPU ở các lượt mới bao gồm cả tiến trình Python và helper C++; các lượt nghiên cứu cũ trước khi bổ sung phép đo chỉ có CPU Python.

## Kết quả và phạm vi

Smoke seed `20261108`: Q01 `(20,200,617)` so Reference `(20,200,602)`; Q08 `(15,150,697)` so `(15,150,694)`. Ngày chậm nhất của hai trận lần lượt khoảng 7,489 và 11,836 giây lập kế hoạch. Không có ngày vượt `planning + validation <= daySeconds − 3`.

Lượt đầy đủ `portfolio-v3-all01` đã hoàn thành **17/17 ID, 164 ngày**, thắng đủ **8/8 Reference** và thắng v2 trên **16/17 ID**. Mock Q18 giảm ba phần: `(16,112,298)` so v2 `(16,112,301)`. Trên tám Reference, tổng phần **5.595 so 5.004**, tăng **11,811%**; Q08 chỉ hơn ba phần, nên chưa gọi là vượt xa từng bài.

Lượt `portfolio-v3-all02` chạy từ nguồn đã lưu khớp toàn bộ quan sát/hành động/kết quả với lượt đầu: **34 trận, 328 phương án ngày**. Trên cả hai lượt, lập kế hoạch trung bình **6,742s/ngày**, lớn nhất **17,316s**; planning + validation lớn nhất **17,319s**. Không ngày nào vượt phần ngân sách đã dành. Các bài đã dùng phát triển, không phải tập kiểm thử chưa thấy.

Nguồn/config đã đóng băng tại `versions/portfolio-v3`, 31 tệp có manifest. Đối chứng v2 tăng lên 768 vòng ALNS và 36 phương án khởi tạo phủ loại đạt Q01 617, Q08 675; bản kết hợp đạt 617 và 697. Chưa coi hai bài đối chứng này là phân tích nhân quả đầy đủ hoặc thử mọi cấu hình v2.

Đã có đường chạy CLI qua solver `portfolio` và cấu hình riêng `configs/portfolio-v3.json`; mặc định vẫn giữ baseline. Để chạy đúng cấu hình đo ở đây, dùng file config này; `--solver` chỉ thay bộ giải và giữ các tham số tìm kiếm trong file config đang dùng. Kiểm tra API mới chỉ dùng server mock trong bộ test, chưa gửi lượt mới lên site thi.

Biên dịch trước giờ thi, không gọi API:

```bash
.venv/bin/python -m hexudon --config configs/portfolio-v3.json prepare
```

Chạy offline qua CLI chung:

```bash
PYTHONHASHSEED=0 .venv/bin/python -m hexudon --config configs/portfolio-v3.json \
  --game-id c57bfe4b-55ef-416f-893f-1ccaf86a8b87 offline \
  --board benchmarks/comparison-v1/inputs/c57bfe4b-55ef-416f-893f-1ccaf86a8b87.json \
  --run-name portfolio-v3-local-check
```

Reference không có các Mock ID tương ứng hoặc Practice Q02; các ô đó chỉ được so regression với v2. Thời gian/máy/số seed của Reference khác, nên không diễn giải bảng điểm thành thắng trong cùng ngân sách CPU. Đo offline chưa bao gồm độ trễ API và traffic đối thủ thực tế.

## Liên hệ nghiên cứu

- HALNS TOP (Hammami và cộng sự, COR 2020): route pool/restricted master và tối ưu vùng con.
- Adaptive-memory TOPTW (Amarouche và cộng sự, COR 2020): tận dụng tuyến từ nhiều điểm khởi đầu.
- HGS-CVRP (Vidal, COR 2022): SWAP* với vị trí chèn mới.
- GTSP local search (Karapetyan & Gutin, EJOR 2012): DP lựa chọn đại diện nhóm/vùng nhỏ.
- Set Team Orienteering (Nguyen và cộng sự, EJOR 2025): nhóm thưởng và nhiều xe.
- TOP với nhiều lượt ghé (Jung và cộng sự, CIE 2024): thưởng biên theo lượt ghé; HEXUDON dùng stock cap và giới hạn một lần/patrol.

Chi tiết DOI, nguồn tác giả, mức đã đọc và khác biệt mô hình nằm trong [bản nghiên cứu](/home/ubuntu/Documents/PROCON/docs/history/RESEARCH_FOR_REFERENCE_BREAKTHROUGH.md). Terminal access và Beam bitmask là điều chỉnh riêng của dự án, không tuyên bố là triển khai nguyên bản hoặc có bảo đảm của các paper trên.

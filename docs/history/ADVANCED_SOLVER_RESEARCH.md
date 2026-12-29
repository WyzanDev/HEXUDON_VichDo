# Hướng nâng cấp thuật toán HEXUDON

> Ghi chú phiên bản: phần dưới là nghiên cứu trước khi triển khai. Sau đó `hybrid-v1` đã thực hiện Beam + ALNS + decoder tiếp nhiên liệu; xem [kết quả thử nghiệm](COMPARISON_V1_RESULTS.md) và [cơ chế tái lập](../REPRODUCIBLE_COMPARISON.md). BOA*/D* và rollout hai ngày vẫn là hướng chưa triển khai.

Ngày nghiên cứu: 08/11/2026. Tài liệu phân biệt ba phần: kết quả đo trong dự án, nội dung paper đã xác minh từ nguồn tác giả/nhà xuất bản, và thiết kế đề xuất riêng cho HEXUDON. Các kiến trúc Beam/ALNS bên dưới chưa được triển khai thành solver thi đấu và chưa có số liệu tăng điểm.

## 1. Đề xuất chính

Xây một solver mới theo kiến trúc:

```text
Trạng thái đầu ngày
  → bộ tìm đường có ràng buộc thời gian/nhiên liệu
  → nhiều phương án khởi tạo bằng Beam Search và regret insertion
  → tối ưu chung tuyến tuần tra + lịch tiếp nhiên liệu bằng ALNS
  → đánh giá thêm ngày kế tiếp bằng một số kịch bản giao thông
  → mô phỏng chính xác, giữ phương án hợp lệ tốt nhất
  → nộp trước deadline
```

Đây là đề xuất thiết kế, không phải kết luận một paper đã giải nguyên trạng HEXUDON. Bài thi kết hợp phần thưởng theo loại, tồn kho, nhiều ngày và xe tiếp nhiên liệu di động; cần điều chỉnh mô hình gốc trong từng paper.

## 2. Mô hình bài toán phù hợp

Tôi xem HEXUDON là biến thể của **Team Orienteering với phần thưởng phủ nhóm, tài nguyên nhiên liệu và các sự kiện đồng bộ**:

- Chọn một tập điểm có lợi trong ngân sách thời gian, không bắt buộc đi hết mọi điểm.
- Nhiều xe cùng đóng góp phần thưởng, có tồn kho chung và giới hạn ghé riêng cho mỗi xe.
- Lấy thêm một điểm cùng loại không tăng độ đa dạng nếu loại đó đã có.
- Tiếp nhiên liệu tạo phụ thuộc giữa tuyến và thời gian của hai xe.
- Vị trí, nhiên liệu và giao thông làm các ngày phụ thuộc nhau.

Hướng tối ưu phần thưởng không cộng độc lập có liên hệ với multi-robot submodular orienteering. Singh và cộng sự nghiên cứu lập đường đi nhiều robot dưới ngân sách và phần thưởng có tính lợi ích giảm dần. Đó là cơ sở để xét lợi ích tăng thêm theo tập loại đã có; bảo đảm xấp xỉ trong paper không tự chuyển sang các ràng buộc HEXUDON. [Nguồn IJCAI 2007](https://ijcai.org/proceedings/2007/355).

## 3. Dijkstra, A* và tìm đường cập nhật

### 3.1. Thử A* trên truy vấn thật

Đã thêm script thí nghiệm `experiments/legacy/benchmark_routing.py`. Script ghi lại chuỗi truy vấn tìm đường của baseline trong ngày 0, sau đó chạy lại chính chuỗi truy vấn đó bằng ba bộ tìm đường. Mỗi phép đo dùng cache mới, lặp ba lần và lấy trung vị.

| Trường hợp | Lượt gọi | Nguồn/chế độ khác nhau | Cặp nguồn–đích/chế độ khác nhau | Dijkstra hiện tại | Dijkstra + cache cặp | A* + cache cặp |
|---|---:|---:|---:|---:|---:|---:|
| Practice Q01, 32×32 | 4.884 | 47 | 1.095 | 0,196s | 0,167s | 0,950s |
| Practice Q07, 30×30 | 7.186 | 40 | 876 | 0,138s | 0,124s | 0,656s |
| Mock Q18, 25×30 | 1.826 | 27 | 428 | 0,086s | 0,079s | 0,261s |

Mọi cặp `(thời gian, nhiên liệu)` trả về đều khớp Dijkstra. Đây là phép đo chi phí và thời gian của oracle, chưa phải so sánh điểm của solver A*. Hai đường cùng cặp chi phí có thể đi qua những điểm udon khác nhau.

Giải thích phù hợp với workload này: Dijkstra hiện tại giải một nguồn tới mọi đích và dùng lại cây đường đi. A* thử ở đây giải từng đích, dù đã cache cặp. Các truy vấn có nhiều đích cho cùng nguồn nên chi phí tìm kiếm riêng từng đích lớn hơn lợi ích định hướng của heuristic hình học.

Phạm vi kết luận: A* với heuristic hex đơn giản chậm hơn trên ba trace này. Chưa đo A* dùng landmark, tiền xử lý đồ thị, thuật toán hai chiều, heuristic học được, hay workload chỉ có ít truy vấn một đích. Thứ tự đo cố định và số mẫu nhỏ; không xem các tỷ lệ này là tính chất chung của A*.

### 3.2. Cách dùng A* hợp lý hơn

- Dùng A* khi cần trả lời một số ít truy vấn tới điểm hẹn mới, hoặc tìm trên không gian có tài nguyên.
- Giữ Dijkstra cache theo nguồn cho đánh giá hàng loạt điểm đến.
- Heuristic cơ bản: khoảng cách hex nhân chi phí cạnh thấp nhất. Nó là cận dưới nhưng có thể yếu khi có ao, núi và đường vòng.
- Heuristic mạnh hơn có thể lấy từ đồ thị thư giãn: giữ ao và địa hình, cho mọi đường luôn thông thoáng. Khoảng cách trên đồ thị đó là cận dưới cho mọi ngày. Chi phí tiền xử lý phải được tính trong benchmark.
- Vì trọng số tính theo ô xuất phát, đồ thị có hướng. Khi tìm ngược từ đích, cạnh đảo phải giữ trọng số cạnh gốc; không được đổi sang chi phí của ô xuất phát trong đồ thị đảo một cách máy móc.

Tách hai khái niệm: heuristic cho A* ước lượng chi phí đi tới một đích; heuristic cho Beam/ALNS ước lượng giá trị của cả phương án nhiều xe. Chúng giải quyết những tầng khác nhau.

### 3.3. LPA* / D* Lite

LPA* tái sử dụng thông tin tìm kiếm khi đồ thị thay đổi; D* Lite áp dụng incremental heuristic search cho bài toán tái lập đường đi. [LPA* — Koenig, Likhachev, Furcy, 2004](https://www.sciencedirect.com/science/article/pii/S000437020300225X); [D* Lite — Koenig, Likhachev, 2002](https://publications.ri.cmu.edu/d-lite).

Trong HEXUDON, đường thay đổi giữa các ngày và cố định trong ngày. Trên 81 lần chuyển ngày của 9 bài Practice đã lưu, trung bình **16,37% ô đường đổi trạng thái**, từ **0,65% đến 33,01%**. Đây là số ô đổi chi phí, chưa đo số đỉnh phải sửa trong cây đường đi hay tốc độ LPA*/D*.

Đề xuất thử nghiệm: giữ cây ngược cho các đích cố định như điểm udon và các điểm hẹn ứng viên; đầu ngày cập nhật các cạnh đi ra từ ô đường đổi trạng thái. So với dựng lại cây Dijkstra. Nếu nhiều đích, nhiều cập nhật hoặc bản đồ nhỏ làm chi phí bảo trì cao, việc dựng lại có thể vẫn tốt hơn. Đây là hướng cần đo, chưa có số liệu D* trong dự án.

### 3.4. Hướng nâng cấp có thể tăng cả tính khả thi: tìm đường hai tài nguyên

Router hiện chỉ thử đường nhanh nhất và đường ít nhiên liệu nhất. Ví dụ minh họa: có ba tuyến `(step, fuel) = (10,18), (13,13), (18,10)`, ngân sách `(14,14)`. Hai tuyến cực trị đều không đạt, còn tuyến giữa đạt.

Nên xét các nhãn Pareto về `(thời gian, nhiên liệu)` hoặc A* trên trạng thái `(ô, nhiên liệu còn lại)` cho đoạn di chuyển chưa có lần nạp. BOA* là một hướng nghiên cứu trực tiếp về tìm kiếm hai mục tiêu và kiểm tra dominance. [Hernández và cộng sự, ICAPS 2020](https://idm-lab.org/bib/abstracts/Koen20h.html).

Ứng dụng đề xuất:

- Oracle trả một số tuyến không trội giữa các điểm quan trọng.
- Chỉ giữ tuyến nằm trong ngân sách, lưu đường thật và các điểm udon đi qua.
- Nếu chặn số nhãn để giới hạn CPU, phải ghi đây là bản xấp xỉ; có thể mất một tuyến khả thi.
- Dominance chỉ theo thời gian/nhiên liệu không giữ được mọi lợi ích udon trên đường. Bộ lập lịch vẫn phải tính lại phần thưởng của tuyến thật; muốn giữ bảo đảm về phần thưởng cần đưa thêm thông tin đó vào nhãn hoặc sinh tuyến đa dạng.

## 4. Beam Search trên sự kiện và điểm đến

### Biểu diễn trạng thái

Một trạng thái Beam nên chứa:

```text
vị trí, thời gian và nhiên liệu từng xe
bitset điểm đã ghé của từng xe
tồn kho còn lại của từng điểm
bitset loại đã có trong ngày và trong trận
các đoạn tuyến đã cam kết và thứ tự các lần tiếp nhiên liệu
điểm đã có, giá trị rollout và liên kết tới trạng thái cha
```

Không chỉ lưu vị trí của các xe: hai trạng thái cùng vị trí nhưng khác loại đã thu thập, tồn kho hoặc lịch hẹn có khả năng phát triển khác nhau.

### Mở rộng theo hành động lớn

Mỗi nhánh là một trong các sự kiện:

- `Visit(xe, điểm, tuyến)`;
- `Refuel(xe tuần tra, xe hỗ trợ, ô hẹn, thời điểm)`;
- `FinishDay` hoặc kết thúc tuyến của một xe.

Không mở rộng đồng thời sáu hướng cho tất cả xe ở từng step. Tầng macro giảm độ sâu và cho phép dùng oracle đường đi, trong khi simulator cuối cùng vẫn thực thi đúng từng step.

### Giữ Beam đa dạng

Giữ nhiều cách phân công và nhiều lựa chọn điểm hẹn, thay vì toàn bộ Beam gần giống một tuyến Greedy. Có thể chia quota theo tập loại đã phủ, xe phục vụ chuỗi hiếm hoặc cụm điểm hẹn. Điểm đánh giá kết hợp bộ điểm đã đạt với rollout phần còn lại và độ linh hoạt nhiên liệu/vị trí.

Một rollout heuristic không phải cận trên được chứng minh; không được gọi việc loại trạng thái theo rollout là pruning bảo toàn tối ưu. Gộp/dominance phải xét cả tồn kho, tập ghé và lịch đồng bộ, không chỉ thời gian/nhiên liệu tại ô cuối.

Khởi đầu thí nghiệm với Beam width 32/64/128 và số mục tiêu ứng viên có giới hạn, rồi điều chỉnh bằng dữ liệu. Các giá trị này là cấu hình thử, chưa phải tham số tốt nhất.

Paper liên quan trực tiếp đến heuristic hướng dẫn Beam trong orienteering: [Liu và cộng sự, Boosting Graph Search with Attention Network for Solving the General Orienteering Problem, 2021](https://arxiv.org/abs/2109.04730). Học máy trong paper là một lựa chọn dài hạn; trước hết có thể dùng heuristic viết tay và rollout để tránh yêu cầu dữ liệu huấn luyện mới.

## 5. ALNS để tối ưu chung nhiều Agent

ALNS tạo bước thay đổi lớn bằng cách phá một phần phương án và dựng lại, đồng thời điều chỉnh tần suất các toán tử theo hiệu quả đã quan sát. [Ropke & Pisinger, 2006](https://doi.org/10.1287/trsc.1050.0135). Với Team Orienteering, đã có công trình kết hợp ALNS, local search và bước tối ưu thêm. [A hybrid adaptive large neighborhood search heuristic for the team orienteering problem, 2020](https://doi.org/10.1016/j.cor.2020.105034).

### Phương án phải được biểu diễn ở tầng nhiệm vụ

Lưu danh sách điểm ghé của từng xe và các sự kiện tiếp nhiên liệu ghép cặp. Một decoder chung dựng lại đường, thời gian, nhiên liệu và thu thập. Không chỉ sửa trực tiếp một chuỗi số hướng mà thiếu ý nghĩa nhiệm vụ.

### Các toán tử phá đề xuất

| Toán tử | Phần được tháo khỏi lịch |
|---|---|
| Related/cluster removal | Cụm điểm gần nhau để thay đổi cách chia vùng giữa xe |
| Brand removal | Những lượt ghé cùng loại hoặc vùng chứa loại đang thiếu |
| Route-segment removal | Một đoạn của một hoặc hai xe để tránh cực trị cục bộ |
| Rendezvous removal | Một lần nạp cùng những đoạn tuyến phụ thuộc vào nó |
| Bottleneck-day removal | Phần cuối ngày trước và đầu ngày ngắn tiếp theo |

### Các toán tử dựng lại đề xuất

- Regret-2/3 insertion: ưu tiên nhiệm vụ mất nhiều lợi ích nếu không chèn vào lựa chọn tốt nhất.
- Chèn có ưu tiên loại udon mới, dùng chi phí tăng thêm theo cả tuyến.
- Chuyển nhiệm vụ giữa xe; thay thế một lượt ghé bằng chuỗi điểm khác.
- Chèn lại điểm hẹn và thời gian phục vụ, không cố định chúng sau khi tuyến tuần tra đổi.
- Dùng bộ giải số nguyên cho một vùng sửa nhỏ nếu cần, thay vì mô hình chính xác toàn trận.

Các toán tử cụ thể ở hai bảng trên là thiết kế cho HEXUDON, chưa được benchmark. Local Search có vai trò tăng cường sau bước sửa: relocate, swap, 2-opt và đổi đuôi tuyến giữa hai xe. Do có nạp nhiên liệu và tồn kho, một phép đổi tuyến phải được decoder/simulator kiểm tra lại, không chỉ tính chênh lệch độ dài.

Giữ phương án hợp lệ tốt nhất riêng với trạng thái hiện tại của tìm kiếm. Có thể cho trạng thái hiện tại nhận bước tạm thời kém để thoát cực trị, nhưng chỉ nộp incumbent hợp lệ. Cơ chế chấp nhận cần tôn trọng thứ tự chấm điểm; không dùng các trọng số tùy ý khiến tăng số phần đổi lấy mất một loại quan trọng.

Nếu cần mã hóa ba tiêu chí đầu thành một số nguyên, có thể dùng hệ cơ số dựa trên cận trên hợp lệ. Ví dụ `B = số loại`, `D = số ngày`, `Cmax = D × tổng tồn kho tối đa mỗi ngày`:

```text
Q = ((loại_toàn_trận × (D×B + 1) + tổng_loại_theo_ngày) × (Cmax + 1)
     + tổng_phần)
```

Với các cận trên đó, thứ tự Q giữ đúng thứ tự ba tiêu chí. Điều này không làm phép đánh giá dự báo tương lai trở nên chính xác; cũng không giải quyết tự động việc đặt nhiệt độ cho Simulated Annealing.

## 6. Lập lịch tiếp nhiên liệu là một bài toán riêng trong solver

Hai quyết định phải đi cùng nhau: **xe hỗ trợ gặp xe nào theo thứ tự nào**, và **gặp ở đâu/khi nào**. Frugal Feeding Problem tách thứ tự gặp và tối ưu địa điểm gặp của một robot dịch vụ với nhiều robot làm việc. [Litus, Vaughan & Zebrowski, ICRA 2007](https://autonomy.cs.sfu.ca/doc/litus_icra07.pdf).

Thiết kế đề xuất:

1. Sinh điểm hẹn ở các ô trên/gần tuyến của hai xe; cho phép nhiều xe tuần tra được nạp cùng ô.
2. Xét cả điểm hẹn trước khi cạn nhiên liệu, vị trí đáp ứng hai xe và thời gian chờ.
3. Với mỗi thứ tự phục vụ, tối ưu thời điểm/địa điểm bằng quy hoạch động hoặc giải vùng con nhỏ.
4. Gắn lịch hẹn vào Beam/ALNS, để thay đổi tuyến tuần tra có thể kéo theo đổi lịch xe hỗ trợ.
5. Đánh giá lợi ích toàn đội: loại/phần thêm được và cơ hội ngày sau, cùng chi phí step chờ.

Trong HEXUDON, xe hỗ trợ có nhiên liệu vô hạn, cùng khả năng đi địa hình và nạp đầy tự động. Vì vậy mục tiêu giảm năng lượng của tanker trong một số paper phải đổi thành giảm thời gian phục vụ và tăng phần thưởng đội.

Hai hướng nghiên cứu bổ sung: [Maini và cộng sự, Cooperative Aerial-Ground Vehicle Route Planning With Fuel Constraints for Coverage Applications, 2019](https://doi.org/10.1109/TAES.2019.2917578) nghiên cứu tuyến ghép đôi và điểm tiếp nhiên liệu; [Mondal và cộng sự, Cooperative Multi-Agent Planning Framework for Fuel Constrained UAV-UGV Routing Problem, 2025](https://link.springer.com/article/10.1007/s10846-024-02209-w) dùng phân tầng điểm hỗ trợ và phân công nhiệm vụ. Các mô hình chuyển động và chi phí nạp của UAV/UGV khác HEXUDON, nên chỉ lấy cấu trúc phối hợp để điều chỉnh.

## 7. Nhìn trước nhiều ngày

Đề xuất rolling horizon hai ngày: sinh phương án ngày hiện tại, rollout ngày sau từ đúng vị trí và nhiên liệu kết thúc của phương án đó, rồi chỉ cam kết ngày đầu. Giao thông ngày sau được tính lại theo từng candidate; không dùng `day.json` tương lai đã lưu làm đầu vào.

Khi có đối thủ, thử một số kịch bản giao thông ngày sau như thấp/trung bình/cao. Chỉ số robust hoặc kỳ vọng là heuristic đánh giá dự báo, không phải bảo đảm tối ưu. Việc dùng forecast có thể chấp nhận ít phần hôm nay để có thêm loại ngày mai; cần benchmark trọn trận để đo đúng tác động.

## 8. Các hướng ít ưu tiên hơn ở phiên bản đầu

| Hướng | Nhận định cho HEXUDON |
|---|---|
| Joint A* từng step của mọi xe | Tăng trạng thái rất nhanh khi ghép vị trí, thời gian, nhiên liệu và lịch sử của 3–8 xe; nên tìm kiếm macro trước |
| CBS cho tránh va chạm | Luật cho phép cùng ô, không có xung đột va chạm chuẩn để CBS giải; phụ thuộc chính là lịch nạp và phần thưởng |
| MILP toàn bộ ô × step × xe × ngày | Hữu ích làm oracle cho trường hợp nhỏ; trước hết nên thử như bộ sửa vùng con |
| Genetic/memetic search | Có thể thêm vào portfolio khi đã có decoder khả thi; crossover phải giữ được lịch hẹn và tồn kho |
| MCTS | Có thể thử khi rollout đủ nhanh và hàm đánh giá đủ tốt; ngân sách thử cần so trực tiếp với Beam/ALNS |
| Learned heuristic / RL | Có liên quan paper, nhưng cần bộ dữ liệu và chi phí huấn luyện; chưa là bước đầu cho dataset hiện tại |

Đây là thứ tự ưu tiên kỹ thuật đề xuất, không phải kết luận thực nghiệm các phương pháp đó thua trên HEXUDON.

## 9. Thiết kế thực nghiệm để chọn thuật toán

### Kiểm soát dữ liệu

17 ID hiện tại tương ứng **12 nhóm bản đồ/điểm udon** khi so cấu trúc `map + spots`. Ví dụ Practice Q01, Practice Q02 và Mock Q01 có chung cấu trúc. Nhóm theo bản đồ khi chia tập chỉnh tham số/kiểm tra để tránh coi bản sao là bài mới. Cấu hình nhiên liệu, số đội và deadline vẫn phải được ghi riêng.

Không so trực tiếp điểm Practice với điểm Mock offline để kết luận một solver tốt hơn; số đội và giả định giao thông khác nhau. So các solver trên cùng cấu hình, cùng điều kiện khởi tạo, tự sinh toàn bộ các ngày sau.

### Các phiên bản đối chứng

| Phiên bản | Thành phần thêm vào | Câu hỏi cần trả lời |
|---|---|---|
| `baseline` | Greedy hiện tại | Mốc hợp lệ và điểm gốc |
| `beam` | Macro Beam cùng oracle | Giữ nhiều cách phân công có giúp tránh quyết định cục bộ? |
| `alns` | Greedy seed + ALNS | Phá/dựng lại tuyến chung có tăng điểm tốt hơn chỉ xây tuyến? |
| `hybrid` | Beam seeds + ALNS | Hai cơ chế có bổ sung cho nhau? |
| `hybrid-pareto` | Thêm tuyến thời gian/nhiên liệu | Có thêm phương án khả thi và tăng điểm không? |
| `hybrid-rendezvous` | Tối ưu lại điểm hẹn/thứ tự hỗ trợ | Lợi ích phối hợp thực sự bao nhiêu? |
| `hybrid-horizon2` | Rollout ngày kế tiếp | Điểm trọn trận có tăng khi chuẩn bị ngày ngắn? |

Những tên trên là đề xuất phiên bản thí nghiệm, không phải các lệnh solver đã tồn tại.

### Ngân sách và chỉ số

- Thử cùng ngân sách tìm kiếm 1/3/5 giây/ngày trước, sau đó điều chỉnh theo deadline thực.
- Trừ thời gian mạng, kiểm tra, ghi file và khoảng đệm khỏi phần thời gian còn lại; giữ baseline hợp lệ làm fallback.
- Báo thắng/hòa/thua theo bộ điểm lexicographic trên từng bài; mức thiếu loại toàn trận và theo ngày; tổng phần khi các tiêu chí trước bằng nhau.
- Đo p95 thời gian, bộ nhớ, số lần mô phỏng, số candidate duy nhất, incumbent đầu tiên và thời điểm cải thiện cuối.
- Với phương pháp ngẫu nhiên, dùng nhiều seed đã chốt; so phân phối kết quả chứ không chỉ seed đẹp nhất.
- Ghi nguyên nhân loại candidate: thời gian, nhiên liệu, lịch hẹn, tồn kho; ghi cải thiện theo toán tử ALNS.
- Không gộp lượt Mock live tham gia muộn với benchmark đủ ngày từ đầu.

Mục tiêu đầu tiên của kiến trúc mới là giữ phương án hợp lệ và chứng minh tăng bộ điểm trên tập kiểm tra; chưa có cơ sở cam kết mức tăng cụ thể.

## 10. Paper ưu tiên đọc và phần lấy để áp dụng

| Paper | Nội dung đã xác minh | Cách điều chỉnh đề xuất |
|---|---|---|
| [Ropke & Pisinger 2006 — ALNS](https://doi.org/10.1287/trsc.1050.0135) | Kết hợp nhiều subheuristic, chọn theo hiệu quả lịch sử | Phá/dựng lại cả tuyến tuần tra và sự kiện nạp |
| [HALNS cho Team Orienteering, 2020](https://doi.org/10.1016/j.cor.2020.105034) | ALNS kết hợp local search và tối ưu thêm cho TOP | Khung solver chọn điểm có thưởng và chia tuyến |
| [Litus và cộng sự 2007 — Frugal Feeding](https://autonomy.cs.sfu.ca/doc/litus_icra07.pdf) | Thứ tự gặp và địa điểm gặp robot dịch vụ–robot làm việc | Lịch tiếp nhiên liệu di động, điểm hẹn có thể đổi |
| [Maini và cộng sự 2019 — Cooperative Aerial-Ground Routing](https://doi.org/10.1109/TAES.2019.2917578) | Tuyến và điểm tiếp nhiên liệu ghép đôi dưới ràng buộc fuel | Phân tầng tuyến–lịch và sửa vùng con |
| [Hernández và cộng sự 2020 — BOA*](https://idm-lab.org/bib/abstracts/Koen20h.html) | Tìm tập chi phí Pareto hai mục tiêu | Oracle thời gian/nhiên liệu có nhiều phương án |
| [LPA* 2004](https://www.sciencedirect.com/science/article/pii/S000437020300225X), [D* Lite 2002](https://publications.ri.cmu.edu/d-lite) | Tái sử dụng tìm kiếm khi đồ thị đổi | Cập nhật cây đường giữa các ngày, cần benchmark riêng |
| [Singh và cộng sự 2007 — Multi-robot Informative Paths](https://ijcai.org/proceedings/2007/355) | Phần thưởng không cộng độc lập, nhiều robot có ngân sách | Tính marginal gain của độ đa dạng udon |
| [Liu và cộng sự 2021 — Beam + learned heuristic](https://arxiv.org/abs/2109.04730) | Kết hợp heuristic học được và biến thể Beam cho orienteering | Hướng dẫn mở nhánh và xếp hạng Beam, có thể bắt đầu bằng heuristic viết tay |
| [Mondal và cộng sự 2025 — Cooperative UAV-UGV](https://link.springer.com/article/10.1007/s10846-024-02209-w) | Phân tầng điểm hỗ trợ, phân công và routing tài nguyên | Sinh điểm hẹn ứng viên và điều phối nhiệm vụ |

Các tóm tắt paper dựa trên abstract, phần mô tả thuật toán và/hoặc bản tác giả truy cập được. Không chuyển các bảo đảm hoặc tỷ lệ tăng tốc của paper thành cam kết cho HEXUDON. Một số trang nhà xuất bản chặn tải toàn văn; liên kết DOI và bản tác giả vẫn được giữ để đọc sâu trước triển khai.

## 11. Dữ liệu và phạm vi công việc đã làm

- Đã triển khai A* thử nghiệm ở `experiments/legacy/benchmark_routing.py`, không thay router production.
- Kết quả thô: `artifacts/research/router-benchmark.json`.
- Nhóm dữ liệu và mức đổi giao thông: `artifacts/research/dataset-profile.json`.
- Chưa triển khai BOA*, LPA*/D*, Beam hoặc ALNS trong solver thi đấu.
- Không reset trận hay nộp thêm phương án server trong lần nghiên cứu này.

Tái lập phép đo:

```bash
.venv/bin/python experiments/legacy/benchmark_routing.py --repeats 3
```

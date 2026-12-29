# Các hướng cải thiện sau portfolio-v3

> Đã có [kết quả thử nghiệm và so sánh mới](RESEARCH_NEXT_RESULTS.md), gồm backend C++. Nội dung bên dưới giữ mốc đánh giá trước đợt thử nghiệm này.

Ngày khảo sát: 10/11/2026. Phạm vi: đọc mã nguồn hiện tại, luật đề, tài liệu/kết quả đã lưu; tra cứu nguồn nghiên cứu gốc; kiểm tra bổ sung đường đi theo tài nguyên. Chưa triển khai một solver mới và chưa có số đo tăng điểm cả trận cho các đề xuất dưới đây.

## 1. Hiện trạng và bằng chứng mới

- Portfolio-v3: thắng 8/8 Reference có đối chứng, hơn tổng 591 phần khi các tiêu chí loại bằng nhau; thắng coordinated-v2 ở 16/17 bài. Practice Q08 chỉ hơn Reference 3 phần; Mock Q18 thấp hơn v2 3 phần. Nguồn: `docs/history/RESEARCH_V3_RESULTS.md`.
- Kiểm chứng Practice mới hơn đã nộp lại phương án lưu trên server: 9 bài/90 ngày, điểm và 13.881 khung replay khớp. Đây là kiểm chứng phương án; chưa phải tìm kiếm online với traffic của đối thủ. Nguồn: `artifacts/server-submission-20261109/practice-online-vs-offline.md`.
- Kiểm tra bổ sung dùng một lượt `portfolio-v3-all01`: 164 ngày, 328 lượt master do xét hai lịch tanker/ngày. Có 303/328 lượt báo tối ưu trong kho tuyến giữ lại; 25 lượt còn chạm giới hạn tìm kiếm. Điều này không chứng minh tối ưu trên tất cả tuyến/lịch tanker.
- Trong các lượt kiểm tra tuyến theo lịch tanker cố định, 39.780/195.114 lượt ứng viên bị loại là không hợp lệ (20,39%). Riêng Mock Q18: 4.567/6.892 (66,27%). Đây là lượt kiểm tra, có thể đếm lại một tuyến dưới hai lịch khác nhau, không phải số tuyến duy nhất.
- 1.765 lần gọi Beam không chạm giới hạn work; cao nhất 376.012 so cấu hình 5.000.000. Beam vẫn có cắt theo width, xếp hạng và số tuyến đầu ra; không chạm work không có nghĩa là tìm kiếm đầy đủ.
- Trên Q08 ngày 0, khảo sát 1.020 cặp có hướng từ các điểm ăn/vị trí xe tới điểm ăn, 723 cặp có ít nhất một đường Pareto trung gian mà hai đường cực trị chưa bao phủ. Đây là khảo sát đồ thị, không phải tỷ lệ truy vấn thực tế hoặc tỷ lệ quyết định sai trong planner.
- Ví dụ kiểm chứng được: Q08 ngày 0, ô 1 tới ô 139. Đường nhanh nhất `(36 step, 42 nhiên liệu)`, tiết kiệm nhất `(43,36)`; có đường `(37,40)`. Với ngân sách `(37,40)`, `Router.feasible` hiện trả `None`, trong khi đường trung gian đi qua simulator hợp lệ, tới ô 139 và còn 0 nhiên liệu. Đây là ngân sách truy vấn dùng để kiểm tra oracle, chưa chứng minh tình huống này xuất hiện trong lượt thi đã lưu.
- Mock Q18: chênh phần v3-v2 theo ngày là `+1,+1,-4,+1,-2,-1,+1`, tổng -3. Hai quỹ đạo khác nhau từ đầu, nên chưa thể quy nguyên nhân mất điểm cho một thành phần riêng.

Số liệu máy đọc được và hành động của ví dụ đường đi: `artifacts/research-next/audit.json`.

## 2. Danh sách ưu tiên

| Thứ tự thử | Hướng | Lý do | Độ khó dự kiến |
|---|---|---|---|
| 1 | Oracle Pareto thời gian/nhiên liệu | Đã tìm được trường hợp báo không khả thi sai | Vừa |
| 2 | Đưa tuyến Beam trở lại master, lặp sinh/ghép tuyến | Pipeline hiện bỏ qua cơ hội tái tổ hợp tuyến mới | Thấp-vừa |
| 3 | Đồng bộ tiêu chí trạng thái cuối ngày giữa master và bộ chọn ngoài | Master hiện tối ưu tiêu chí phụ khác bộ chọn cuối | Vừa |
| 4 | Tối ưu đồng thời điểm hẹn/lịch tanker và patrol | Q18 có nhiều ứng viên không ghép được với lịch tanker | Cao |
| 5 | Đường đi có xét phần thưởng và tập điểm nhặt | Pareto hai tài nguyên vẫn bỏ qua đường vòng có lợi | Vừa-cao |
| 6 | Chọn số lượng và vị trí tanker trước trận | Cấu hình hiện khóa một tanker ở Agent đầu | Vừa |
| 7 | Beam có cận phần thưởng và duy trì đa dạng | Nút thắt không phải work cap trên lượt đã đo | Vừa |
| 8 | Nhìn trước 1–2 ngày bằng rollout/MPC | Điểm hôm nay không đủ mô tả chất lượng trạng thái bàn giao | Cao |
| 9 | Các kịch bản traffic đối thủ và điều phối chờ | Đánh giá hiện chưa đo môi trường nhiều đội thực tế | Vừa-cao |
| 10 | Ngân sách thích ứng và phương án dự phòng theo deadline | Tăng độ ổn định vận hành, giảm thời gian khi không còn lợi ích | Vừa |

Độ khó và thứ tự là đánh giá kỹ thuật từ mã nguồn; chưa phải kết quả thực nghiệm so sánh các hướng.

## 3. Chi tiết từng hướng

### 3.1. Oracle Pareto thay hai đường cực trị

`hexudon/core/routing.py:54` chỉ xét đường nhanh nhất rồi đường ít nhiên liệu nhất. Mọi decoder/Beam/master dựa trên oracle đều có thể chịu hạn chế này.

Thử hai cách: (a) Dijkstra trên trạng thái `(ô, nhiên liệu đã dùng)` với nhiên liệu nguyên; (b) label-setting/BOA* giữ các nhãn không bị trội về `(thời gian,nhiên liệu)`. Chỉ mở nhãn trong ngân sách thời gian và bình nhiên liệu, cache theo ngày/nguồn. Có thể bắt đầu bằng truy vấn chính xác khi hai đường hiện tại đều thất bại, sau đó mở rộng để sinh nhiều cạnh cho Beam.

BOA* là nguồn cho tìm đường hai mục tiêu, không giải trực tiếp toàn bộ HEXUDON. Cần đo số nhãn và thời gian trên bản đồ dự án; không áp hệ số tăng tốc trong paper sang đây.

Nguồn: Hernández và cộng sự, *A Simple and Fast Bi-Objective Search Algorithm*, ICAPS 2020, DOI [10.1609/icaps.v30i1.6655](https://doi.org/10.1609/icaps.v30i1.6655); [trang tác giả](https://idm-lab.org/bib/abstracts/Koen20h.html), [PDF tác giả](https://idm-lab.org/bib/abstracts/papers/icaps20a.pdf). Đã đối chiếu mô tả thuật toán và nguyên tắc loại nhãn trong bản công khai.

### 3.2. Khép vòng sinh tuyến và ghép tuyến

`hexudon/solvers/research_v3.py:206` gọi master trước Beam. `hexudon/patrol/patrol_beam.py:144` tích lũy `proposals`, nhưng caller ở `research_v3.py:266` bỏ giá trị đó; không có bước master sau Beam. Vì Beam sửa từng xe khi các xe còn lại giữ nguyên, các thay đổi cần đồng thời hai xe có thể bị kẹt.

Thử vòng có giới hạn: `master → sinh tuyến cho các xe → thêm cả ứng viên chưa cải thiện riêng lẻ vào pool → master`. Luôn giữ incumbent; dừng sau số vòng cố định hoặc không có tuyến mới. Mỗi pool vẫn phải được kiểm tra theo đúng lịch tanker.

Nâng tiếp thành pricing có hướng dẫn: giải LP của master đã mô hình hóa đúng stock/brand, lấy giá đối ngẫu để sinh tuyến hữu ích; hoặc trước tiên dùng giá thưởng biên cập nhật sau mỗi vòng. Giá ngẫu nhiên/tồn kho hiện tại trong `column_generation.py:41` chưa phải dual pricing. Ràng buộc lấy nhiều phần có stock cap của HEXUDON cần mô hình riêng, không sao chép ràng buộc mỗi điểm chỉ một xe của TOP cổ điển.

Nguồn phương pháp: Sundar, Sanjeevi, Montez, *A branch-and-price algorithm for a team orienteering problem with fixed-wing drones*, EURO Journal on Transportation and Logistics 11 (2022), 100070, DOI [10.1016/j.ejtl.2021.100070](https://doi.org/10.1016/j.ejtl.2021.100070); [bản tác giả](https://arxiv.org/abs/1912.04353). Đã đọc phần master, pricing và giới hạn của loại nhãn trong bản HTML công khai; bản preprint và bản xuất bản có thể khác nhau. Pipeline lặp đề xuất ở đây là điều chỉnh cho mã dự án, chưa phải triển khai branch-and-price chính xác.

### 3.3. Thống nhất đánh giá trạng thái cuối ngày

`terminal_access.py:45` so `(loại trận, loại ngày, phần, -access_cost, nhiên liệu)`. Trong khi đó, `route_master.cpp:33` chỉ so `(loại trận, loại ngày, phần, nhiên liệu)` và wrapper không chuyển vị trí cuối của mỗi column cho kernel. Master có thể giữ một tổ hợp nhiều nhiên liệu hơn nhưng không phù hợp với tiêu chí tiếp cận của bộ chọn ngoài. Bộ chọn ngoài chỉ nhận một tổ hợp, không được xem các tổ hợp đồng điểm khác.

Thử trả top-K tổ hợp đồng ba tiêu chí điểm, sau đó đánh giá access bằng decoder; hoặc đưa vị trí cuối và chi phí tiếp cận vào master. Thành phần tiếp cận brand dùng min qua các xe nên không cộng độc lập được một cách trực tiếp. Tương tự, khâu cắt pool nên giữ đa dạng vị trí cuối/nhiên liệu/brand thay vì ưu tiên số điểm và nhiên liệu là chính.

Đây là phát hiện từ mã và đề xuất riêng. Chưa có bằng chứng rằng sửa nó sẽ khắc phục riêng Q18.

### 3.4. Tối ưu điểm hẹn và lịch tiếp nhiên liệu

`hybrid.py:96` chỉ xét vị trí patrol, tanker, mục tiêu và ô giữa đường nhanh nhất; chọn theo chuyến hiện tại. Lịch tanker trong master chỉ lấy tối đa hai lịch có sẵn. Beam chỉ viết từ đầu hoặc từ tiền tố qua lần nạp đầu, sau đó dùng một ngân sách nhiên liệu; không lập kế hoạch chủ động cho chuỗi nhiều lần nạp.

Thử sinh các điểm gặp trong giao của vùng patrol còn tới được và vùng tanker tới kịp; dùng thời gian đến sớm/muộn để tính phần dư lịch. Tạo neighborhood xóa/sửa một cuộc hẹn cùng các đoạn patrol bị ảnh hưởng, cho phép đổi thứ tự phục vụ và nhiều patrol nạp cùng chỗ khi khả thi. Đánh giá tổng lợi ích của các patrol được phục vụ, không chỉ thời gian tới mục tiêu kế tiếp.

Một bước vừa sức hơn tối ưu chung toàn bản đồ: giữ một lịch tanker, biến các khoảng tanker xuất hiện tại ô thành cơ hội nạp trong đồ thị theo thời gian, rồi dùng DP/Beam theo `(ô,step,nhiên liệu,tập điểm)` cho patrol. Sau đó luân phiên sửa lịch tanker và tuyến patrol.

Nguồn: Hof & Schneider (2021), [*Intraroute Resource Replenishment with Mobile Depots*](https://pubsonline.informs.org/doi/10.1287/trsc.2020.1034), dùng ALNS và path relinking; Hojabri và cộng sự (2018), [*Large neighborhood search with constraint programming for a vehicle routing problem with synchronization constraints*](https://doi.org/10.1016/j.cor.2017.11.011), phối hợp LNS với lan truyền ràng buộc. Đã đối chiếu abstract/highlights, không tuyên bố đã đọc toàn bộ hai bản tạp chí.

Nguồn bổ sung: Xiao và cộng sự, [*The electric vehicle routing problem with synchronized mobile partial recharging and non-strict waiting strategy*](https://link.springer.com/article/10.1007/s10479-024-06069-3), công bố online 2024, tập 359 năm 2026; abstract mô tả DP hai giai đoạn và forward time slack trong ALNS. HEXUDON nạp đầy tự động và tanker có tài nguyên vô hạn; chỉ mượn tư tưởng đồng bộ/lịch chờ, không áp dụng giả thiết nạp từng phần của paper.

### 3.5. Đường đi có xét điểm nhặt

Beam đã tính điểm ăn tình cờ trên cạnh, nhưng cạnh vẫn chỉ lấy từ hai đường trong oracle. Một đường hơi dài hơn qua hai điểm ăn có thể có lợi hơn đường không nhặt được gì dù cùng đích. Giữ đủ Pareto thời gian/nhiên liệu chưa giải quyết hết điều này.

Thử thêm các đường qua 1–2 điểm ăn gần hành lang di chuyển; lưu `(thời gian,nhiên liệu,pickup_mask)`. Giữ nhiều mẫu mask/điểm cuối thay vì chỉ K đường ngắn gần như trùng nhau. Tránh loại nhãn chỉ dựa vào thời gian/nhiên liệu nếu tập phần thưởng khác nhau; luôn kiểm tra số phần theo stock và một lượt/patrol/điểm. Đây là hướng điều chỉnh riêng từ cấu trúc HEXUDON, chưa có benchmark mới.

### 3.6. Chọn vai trò xe theo bản đồ

`greedy.py:42` luôn chọn các Agent đầu làm tanker; cấu hình đang giữ một tanker. Vị trí khởi đầu bất đối xứng và nhu cầu nhiên liệu khác nhau giữa các bản đồ, nên đây là một quyết định chiến lược chưa được tối ưu.

Thử 0/1/2 tanker khi phù hợp, cùng các lựa chọn Agent ở vị trí xuất phát khác nhau. Sàng lọc bằng khả năng phủ brand, khoảng cách tới cụm điểm, năng lực patrol bị mất và nhu cầu nạp; đánh giá các ứng viên tốt nhất bằng ngân sách chuẩn bị trước trận. Với tối đa 8 Agent, toàn bộ cách gán nhị phân chỉ 256 trước khi loại các cấu hình không có patrol. Không dùng kết quả từng ID để chọn lại sau trận.

### 3.7. Beam có cận tương lai và đa dạng

`patrol_beam.cpp:28` ưu tiên thưởng đã lấy, sau đó thời gian và nhiên liệu đã dùng. `width=1024` và `keep=8` có thể loại một tiền tố ít thưởng hiện tại nhưng dẫn tới vùng giàu phần thưởng. Số liệu không chạm work cap cho thấy tăng riêng `patrol_beam_work` chưa giải quyết cắt này trên các lượt đã đo.

Thử cận trên thưởng còn lấy được theo khoảng cách, ngân sách thời gian và nhiên liệu; dành quota theo vùng kết thúc, tập brand còn thiếu và mức nhiên liệu; tăng width hoặc mở rộng thích ứng chỉ khi cận còn cách incumbent đáng kể. So cùng CPU, không chỉ cùng số vòng. Không gọi cận heuristic là chứng minh tối ưu; cận dùng để cắt chính xác phải được chứng minh hợp lệ.

### 3.8. Nhìn trước nhiều ngày

Planner hiện không nhận chỉ số ngày/lịch ngày vào hàm lõi v3 và chỉ tối ưu điểm hôm nay; terminal access là tiêu chí phụ khi điểm hôm nay bằng nhau. Nó không cân nhắc hy sinh một phần hôm nay để có nhiều phần hơn về sau, hoặc khác biệt giá trị giữa đầu trận và ngày cuối.

Thử giữ 4–8 phương án hiện tại đa dạng về trạng thái cuối, dùng solver rẻ hơn rollout thêm 1–2 ngày; xếp theo vector điểm tích lũy của cả cửa sổ, có giá trị cuối phụ thuộc số ngày còn lại. Ngày cuối bỏ lợi ích chuẩn bị cho tương lai. Giữ các kịch bản traffic, không lấy trạng thái tương lai thực của fixture làm thông tin planner. Bảo đảm không mất loại trên cả trận là yêu cầu kiểm chứng, không phải hệ quả tự động của rollout cắt ngắn.

Nguồn: Bertsekas, [*Rollout Algorithms for Discrete Optimization: A Survey*](https://web.mit.edu/dimitrib/www/Rollouts_Survey.pdf), bản tác giả 2010, xuất bản trong Handbook 2013. Đã đọc định nghĩa rollout và điều kiện cải thiện của base heuristic. Không chuyển bảo đảm của mô hình xác định/đánh giá phù hợp sang rollout cắt ngắn có dự báo traffic sai của HEXUDON.

### 3.9. Traffic nhiều đội và vị trí chờ

`simulator.next_roads` chỉ đúng khi bộ đếm chứa tất cả đội; benchmark hiện chỉ dùng traffic đội mình và chia số đội. Online đã đọc tình trạng đường thật mỗi ngày, nhưng điều đó chưa kiểm chứng chất lượng trạng thái cuối ngày trong môi trường nhiều đội.

Thử các chính sách đối thủ tạo traffic khác nhau; đánh giá phương án theo vài kịch bản và đo giảm điểm khi đường vượt ngưỡng busy/jammed. Dự báo chỉ dùng thông tin được quan sát. Có thể thêm chi phí cho chờ trên đường khi việc đó gây vượt ngưỡng ngày sau, và điều phối tanker về ô phù hợp lúc rảnh. Các điểm ăn nằm ở đồng bằng nên cần đo trước xem nguồn gây ùn tắc thực sự là di chuyển hay chờ, tránh tối ưu một giả thuyết ít xuất hiện.

### 3.10. Ngân sách thích ứng và deadline

`runner.py:176` gọi planner đồng bộ rồi mới kiểm tra deadline lại; chưa có ngắt toàn cục trả incumbent trong lúc tìm kiếm. Work cap xác định giúp tái lập nhưng không bảo đảm giờ chạy trên mọi máy. Luật còn dùng tổng thời gian phản hồi làm tiêu chí sau ba điểm chính, tính theo câu trả lời hợp lệ cuối cùng.

Thử lưu incumbent hợp lệ sau mỗi giai đoạn, truyền thời gian còn lại xuống planner và helper; dừng ở điểm an toàn rồi trả phương án đã kiểm tra. Tách chế độ benchmark dùng work cố định khỏi chế độ thi dùng deadline, ghi rõ nguyên nhân dừng. Chỉ tăng ngân sách cho thành phần còn cơ hội cải thiện; dừng sớm khi điểm đã đạt cận hợp lệ hoặc không còn lợi ích thực nghiệm. Không cần nộp liên tục; mọi thay đổi chính sách nộp phải được kiểm chứng API/deadline riêng.

Luật tham chiếu: `docs/reference/2026_Procon_Problem VI.pdf`, trang 5–6; đã kiểm tra cả nội dung trích xuất và trang render.

## 4. Cách kiểm chứng trước khi chọn hướng thắng

1. Tách kiểm tra cùng trạng thái đầu ngày để đo tác động cục bộ khỏi trận closed-loop đầy đủ để đo tác động dây chuyền. Mock Q18 là ví dụ cần cả hai.
2. Thử lần lượt Pareto, vòng Beam/master, đồng bộ terminal; sau đó kết hợp. So nguồn/fixture/seed giống nhau và ngân sách CPU tương đương. Luôn giữ số loại toàn trận, tổng loại theo ngày và số phần theo đúng thứ tự.
3. Dùng nhiều seed để đo ổn định. Hai lần lặp cũ có cùng seed chỉ xác nhận tái lập. Practice Q01 và Q02 có cùng hash fixture trong catalog, nên tách train/test theo họ bản đồ, không chỉ theo game ID.
4. Bổ sung bản đồ chưa dùng phát triển, lịch ngày ngắn/dài xen kẽ, nhiên liệu hạn chế, stocks thấp và các kịch bản traffic nhiều đội. Kiểm tra thêm quy mô nhiều hơn 63 điểm/brand: helper hiện có giới hạn 63 và giữ incumbent khi không hỗ trợ.
5. Chạy full simulator/replay và đo planning+validation+độ trễ API khi đánh giá thi thật. Báo cả bài giảm điểm, deadline miss và worst-case; không chỉ cộng tổng phần hoặc ghép best-of từng ID.

Chưa có cơ sở cam kết phần trăm tăng điểm của bất cứ hướng nào. Ba bước đầu được ưu tiên vì đã có bằng chứng từ mã và có thể thử tách biệt với chi phí tương đối vừa phải.

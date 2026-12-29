# Điểm yếu và hướng nghiên cứu sau portfolio-next-native

Ngày khảo sát: 10/11/2026. Mốc đối chiếu là `configs/portfolio-next-native.json` và lượt `r6-native-local16-meetings-all`, không phải portfolio-v3 cũ. Đã đọc mã hiện tại, báo cáo thử nghiệm, phân tích lại hồ sơ 17 trận/164 ngày và tra cứu nguồn nghiên cứu gốc. Chưa thay thuật toán hoặc chạy benchmark solver mới trong khảo sát này.

## Hiện trạng được xác nhận

- Một cấu hình chung đạt **8 thắng/1 thua** so chín ID có Reference; Q07 đạt `(15,150,840)`, Reference `(15,150,846)`. So v3 cùng quy tắc seed: 14 thắng/3 thua; ba regression là Practice Q04 −1, Mock Q11 −4, Mock Q18 −2 phần. Xem [kết quả đầy đủ](RESEARCH_NEXT_RESULTS.md).
- 17 ID chỉ có **16 hash fixture khác nhau**; Practice Q01/Q02 trùng nhau. Reference chỉ có điểm, chưa có replay hay ngân sách CPU để đối chiếu điều kiện.
- **2.375 lần gọi Beam, 0 lần chạm work cap**; lớn nhất 364.508/5.000.000 work. Beam vẫn bị cắt bởi width 1.024 và chỉ giữ 8 đầu ra. Tăng riêng work cap không mở rộng tìm kiếm ở các lượt đã lưu.
- **35/328 lượt master bị cutoff**. Có **39.188/197.896 lượt kiểm tra column không hợp lệ** dưới lịch tanker đang xét, khoảng 19,80%. Một tuyến có thể được kiểm tra lại dưới hai lịch: đây không phải số tuyến duy nhất.
- Riêng Mock Q18: **5.636/8.260 lượt kiểm tra column bị loại**, khoảng 68,23%; patrol-local thử 320 ứng viên, **không có lần cải thiện**, kể cả tiêu chí phụ. Đây là dấu hiệu cần khảo sát sinh tuyến theo lịch nạp; chưa chứng minh nguyên nhân duy nhất của regression.
- Q07 ngày 0 lấy **120 phần = 4 patrol × 30 điểm**: đạt trần số phần của ngày khi giữ cách gán vai trò hiện tại. Trong **39/40 patrol-day** của Q07, tổng nhiên liệu tiêu thụ của tuyến đã chọn không vượt nhiên liệu đầu ngày. Điều này chỉ nói tuyến hiện tại thường không cần nạp giữa chính ngày đó; nạp ở ngày trước vẫn có thể thiết yếu.
- Cả 17 fixture có stock tối thiểu không nhỏ hơn số patrol hiện tại. Stock không gây cạnh tranh trong cấu hình một tanker này. Quan hệ giữa các tuyến chủ yếu còn ở phủ brand, tanker và trạng thái qua ngày; không áp giả định này lên mọi đề mới.

Các số liệu mới nằm trong [audit.json](../../artifacts/research-opportunities-20261110/audit.json); tái lập bằng `python3 artifacts/research-opportunities-20261110/audit.py`. Script chỉ đọc kết quả đã lưu, không gọi API hay tìm kiếm lại phương án.

## Danh sách đề xuất

| Thứ tự | Hướng | Điểm yếu trực tiếp | Phạm vi thử đầu tiên | Độ khó |
|---|---|---|---|---|
| 1 | Tối ưu đồng thời chọn điểm và thứ tự bằng DP Select/ILS | Ruin/repair chèn từng điểm; 2-opt chỉ đổi thứ tự; nhiều bước lọc chỉ xét giảm thời gian | Q07, Q08, Q10; sau đó toàn bộ bộ dữ liệu | Vừa–cao |
| 2 | Giá trị trạng thái cuối ngày và rollout có đánh giá đủ mạnh | Chưa nhìn trước ở cấu hình hiện tại; access bỏ qua vị trí tanker và lịch ngày kế tiếp | Ngày dài trước ngày ngắn, đặc biệt Q07 | Cao |
| 3 | Sinh tuyến chủ động qua nhiều lần nạp, sửa chung tanker–patrol | Beam sửa đuôi sau lần nạp có sẵn; local chỉ dùng một ngân sách nhiên liệu cho đuôi | Mock Q18, các bản đồ bình nhỏ | Cao |
| 4 | Đổi cơ chế chấp nhận và phân phối toán tử ALNS | Xác suất nhận phương án xấu cố định 8%, trọng số chỉ cộng, một kiểu regret repair | Mọi bản đồ, đo cùng CPU | Vừa |
| 5 | Beam có đánh giá tiềm năng và đa dạng trạng thái | Xếp theo phần thưởng đã thu; tiền tố ít điểm có thể bị loại sớm | Ngày ngắn, điểm ăn phân cụm | Vừa |
| 6 | Chọn tanker theo bản đồ | Luôn lấy Agent đầu làm tanker, hiện giữ một tanker | Thử các vị trí của một tanker trước | Vừa |
| 7 | Đường đi có xét phần thưởng | Oracle thường chỉ cho đường nhanh nhất/ít nhiên liệu nhất, dù đường khác có tập điểm ăn tốt hơn | Một số cạnh quanh incumbent | Vừa–cao |
| 8 | Rút gọn theo cấu trúc, phân bổ ngân sách thích ứng và deadline | Tìm kiếm dùng ngân sách cố định; master có thể tốn công dù bài ghép đã đơn giản | Stock dư, đã đủ brand, đã đạt trần ngày | Vừa |
| 9 | Đánh giá traffic đối thủ và bản đồ chưa dùng phát triển | Offline hiện thiếu traffic đối thủ, chỉ 16 fixture khác nhau | Nhiều đội, ngày ngắn/dài, stock thấp | Vừa–cao |
| 10 | Học bộ điều khiển tìm kiếm | Tham số giống nhau cho các trạng thái/bản đồ rất khác nhau | Sau khi có bộ sinh dữ liệu và test độc lập | Cao |

Thứ tự là đánh giá kỹ thuật về tính đáng thử, không phải xếp hạng mức tăng điểm đã đo. Không thể suy ra phần trăm tăng điểm từ các paper hoặc từ audit này.

## 1. DP Select và tìm kiếm lân cận ghép nhiều thay đổi

**Bằng chứng mã.** `hexudon/patrol/patrol_local.py` dùng xóa ngẫu nhiên khoảng một phần tư tuyến, chèn từng điểm rồi 2-opt. Các iteration của cùng prefix xuất phát lại từ `row` ban đầu; tuyến tốt vừa nhận chưa trở thành điểm xuất phát cho iteration tiếp theo. Prefix local chỉ gồm đầu ngày và sau lần tăng nhiên liệu đầu tiên, dù Beam đã có cờ thử mọi prefix nạp quan sát được. `coordinated.relocate_neighborhood` và `research_v3.swap_star_candidates` còn loại nhiều phép đổi không giảm tổng thời gian hay cải thiện cân bằng trước khi decoder đánh giá số phần.

**Đề xuất.** Giữ một thứ tự có cả điểm chưa được chọn; sau mỗi Relocate/Swap/Cross, dùng DP chọn tập con tốt nhất trong thứ tự đó dưới giới hạn thời gian/nhiên liệu. Như vậy một phép đổi thứ tự có thể đồng thời bỏ một điểm và thêm hai điểm. Bước nhỏ trước đó là cập nhật tuyến hiện hành sau cải thiện, cho phép thay 1 điểm bằng 2 điểm, và xếp phép chèn theo lợi ích phần thưởng thực trên đường thay vì chỉ thời gian.

**Nguồn.** Vidal, Maculan, Penna & Ochi, [*Large neighborhoods with implicit customer selection for vehicle routing problems with profits*](https://arxiv.org/html/1401.3794), bản tác giả sửa tháng 7/2014, mục 4.1–4.6. Đã đọc mô tả Select, đồ thị DAG và đánh giá lân cận. Paper dùng RCSP để tìm dãy con tốt nhất trong một thứ tự; không chứng minh tối ưu trên mọi thứ tự.

**Điều chỉnh bắt buộc.** HEXUDON cho nhiều patrol cùng lấy tại một điểm và tự nhặt điểm trên đường. Phải theo dõi pickup mask/brand, hai tài nguyên và cơ hội nạp; không sao chép quy tắc mỗi khách chỉ phục vụ một lần cho toàn đội của TOP. Bản đầu có thể giới hạn trong đoạn giữa hai mốc nạp cố định, rồi kiểm tra cả đội bằng simulator.

**Phép thử.** Cùng trạng thái đầu ngày, cùng ngân sách CPU, so số phần sau local và tỷ lệ ứng viên hữu ích; tiếp theo chạy cả trận vì vị trí cuối thay đổi. Q07 còn thiếu 6 phần là ca phân tích, không phải dữ liệu để chọn một bộ tham số riêng theo ID.

## 2. Đánh giá trạng thái bàn giao qua ngày

**Bằng chứng mã.** Cấu hình hiện tắt `lookahead_candidates`. `AccessDecoder.key` chỉ dùng các patrol; vị trí cuối tanker không tham gia chi phí access, khoảng cách dùng roads hôm nay và không phụ thuộc độ dài ngày mai. `lookahead.py` đã có bản thử một ngày nhưng dùng solver nhẹ với `alns_iterations=0`; chữ ký đa dạng chỉ chứa vị trí, bỏ khác biệt nhiên liệu. Các thử nghiệm rollout trước có cả tăng và giảm điểm.

**Đề xuất.** Giữ vài trạng thái cuối khác nhau về vị trí patrol, nhiên liệu và tanker. Đánh giá sơ bộ nhiều ứng viên; dùng solver tương đương chất lượng hiện tại để kiểm tra lại hai ứng viên tốt nhất cho ngày kế tiếp. Khi ngày dài đi trước ngày ngắn, thử cửa sổ hai ngày và coi vị trí cuối tanker là một phần của trạng thái. Ở ngày đã đạt trần số phần như Q07 ngày 0, tập trung tìm các tuyến đồng điểm có điểm kết thúc tốt hơn. Ngày cuối bỏ thành phần giá trị tương lai.

**Nguồn.** Bertsekas, [*Rollout Algorithms for Discrete Optimization: A Survey*](https://web.mit.edu/dimitrib/www/Rollouts_Survey.pdf), bản tác giả 2010: nền tảng đánh giá quyết định bằng một chính sách tiếp diễn. Bảo đảm cải thiện của rollout không tự áp dụng cho bản cắt ngắn, solver yếu hoặc traffic dự báo sai ở đây.

**Phép thử.** Đo cả độ chính xác xếp hạng rollout và điểm cả trận; dùng seed chung cho các nhánh. Không lấy quan sát ngày tương lai trong fixture làm đầu vào. Bắt đầu bằng ứng viên bằng điểm hôm nay; việc đó giảm một loại rủi ro nhưng vẫn không bảo đảm điểm toàn trận tăng.

## 3. Lập kế hoạch nhiều lần nạp và sửa chung lịch tanker

**Bằng chứng mã.** `hybrid.Decoder.refuel` xếp điểm hẹn theo thời gian tới mục tiêu tiếp theo. Master xét tối đa hai lịch tanker có sẵn. `column_generation.generate_columns` tự giải bài solo cùng tanker rồi chỉ lấy hành động patrol, nên tuyến có thể không phù hợp với backbone được ghép. Beam thử các đuôi sau lần nạp quan sát được, nhưng đuôi mới chỉ có một ngân sách nhiên liệu, không chủ động thêm cơ hội nạp mới.

**Đề xuất.** Với một lịch tanker cố định, tạo đồ thị cơ hội nạp theo `(ô, step)`, cho phép patrol chờ hoặc đi qua tanker nhiều lần; nhãn gồm thời gian, nhiên liệu và tập điểm đã lấy. Sinh column khả thi trực tiếp theo lịch này. Bước tiếp theo là phá/sửa một cuộc hẹn cùng các đoạn patrol chịu ảnh hưởng, đổi thứ tự phục vụ hoặc vị trí gặp, rồi luân phiên tối ưu tanker và patrol. CP/CP-SAT chỉ giải vùng nhỏ quanh 1–2 cuộc hẹn, có giới hạn công; không giải nguyên trận từ đầu.

**Nguồn.** Hof & Schneider (2021), [*Intraroute Resource Replenishment with Mobile Depots*](https://pubsonline.informs.org/doi/10.1287/trsc.2020.1034): ALNS kết hợp path relinking cho xe nhiệm vụ và xe hỗ trợ; đã đối chiếu abstract. Hojabri và cộng sự, [bản tác giả CIRRELT-2016-31](https://www.cirrelt.ca/documentstravail/cirrelt-2016-31.pdf), xuất bản COR 2018: đã đọc phần lan truyền ràng buộc và tái chèn bằng CP. Paper đồng bộ dịch vụ, không mô hình hóa đúng luật nạp tự động của HEXUDON.

**Phép thử.** Mock Q18: so tỷ lệ column hợp lệ, số phần, thời gian chờ và độ đa dạng lịch tanker. Không suy từ tỷ lệ bị loại cao rằng sửa lịch tanker chắc chắn tăng điểm. Q07 thường đủ nhiên liệu trong ngày nên không đặt hướng này lên đầu riêng cho Q07.

## 4. ALNS thích ứng với mức kẹt của tìm kiếm

**Bằng chứng mã.** `coordinated.py:427–437` chọn bốn toán tử phá theo trọng số; chỉ cộng 4 khi cải thiện best, không giảm ảnh hưởng lịch sử. Phương án kém current vẫn được nhận với xác suất 0,08, không phụ thuộc mức giảm hoặc số vòng còn lại. Repair chủ yếu là regret-2 theo thời gian, rồi mới kiểm tra nạp qua decoder.

**Đề xuất.** So có kiểm soát ba lựa chọn: simulated annealing, threshold acceptance và record-to-record travel. Điều chỉnh độ phá theo số vòng không cải thiện; dùng trọng số theo cửa sổ với phần thưởng trên chi phí CPU. Bổ sung regret-k, phá cụm hoặc phá đoạn liên quan cuộc hẹn, và repair có xét thời gian chờ/nhiên liệu. Luôn giữ best hợp lệ; nếu cho phép trạng thái tìm kiếm mất brand tạm thời thì chính sách trả kết quả phải kiểm tra đúng thứ tự điểm.

**Nguồn.** Santini, Røpke & Hvattum (2018), [*A comparison of acceptance criteria for the Adaptive Large Neighbourhood Search metaheuristic*](https://santini.in/files/papers/santini-ropke-hvattum-2018.pdf). Các nhóm SA, threshold acceptance và record-to-record travel có kết quả tốt trong nghiên cứu; đó là lý do đưa vào phép so, không phải bằng chứng chúng thắng trên HEXUDON.

**Phép thử.** Nhiều seed, cùng CPU, báo số cải thiện điểm chính và tiêu chí phụ riêng. Không dùng một lần chạy có cùng seed để kết luận ổn định qua seed.

## 5. Beam đánh giá phần thưởng tương lai và giữ đa dạng

**Bằng chứng mã.** `hexudon/native/src/patrol_beam.cpp` xếp frontier theo brand/phần đã lấy, sau đó thời gian/nhiên liệu; `keep` đầu ra phân biệt bằng `(pickup_mask,last)`, vẫn có thể bỏ nhiều trạng thái cuối hữu ích. Audit mới cho thấy giới hạn work không phải nút thắt đã chạm.

**Đề xuất.** Xếp theo tiềm năng thu thêm từ các điểm còn tới được, dành quota theo vùng đích, brand mask và mức nhiên liệu, hoặc dùng nhiều cách xếp trong cùng tổng CPU. Tách tham số width với keep để biết hạn chế nằm ở tiền tố hay đầu ra. Nếu dùng cận để cắt chính xác, phải chứng minh cận bao phủ phần thưởng nhặt dọc đường; heuristic xếp hạng không phải chứng nhận tối ưu.

Nguồn tham khảo về tìm kiếm có cận: Duque, Lozano & Medaglia (2015), [*Solving the Orienteering Problem with Time Windows via the Pulse Framework*](https://www.sciencedirect.com/science/article/pii/S0305054814002299). Đã đối chiếu abstract và các đoạn công khai; không áp hệ số tăng tốc của paper lên dự án.

## 6. Chọn vai trò và vị trí tanker theo bản đồ

`greedy.select_kinds` luôn dùng Agent đầu làm tanker. Thử trước các lựa chọn vị trí cho đúng một tanker để tách tác động vị trí khỏi mất thêm patrol. Sau đó mới đánh giá 0/1/2 tanker khi phù hợp với nhiên liệu và luật. Xếp sơ bộ bằng độ phủ brand, khoảng cách tới cụm điểm, nhu cầu nạp qua nhiều ngày và năng lực patrol bị mất; giới hạn công trong cửa sổ chọn Agent.

Đây là đề xuất từ cấu trúc mã. 39/40 patrol-day Q07 đủ nhiên liệu đầu ngày **không** chứng minh cấu hình không tanker sẽ tốt: lượng nhiên liệu đó có thể đến từ tanker ở ngày trước.

## 7. Đường đi có xét điểm ăn

Hai đường cực trị hoặc Pareto `(thời gian,nhiên liệu)` vẫn bỏ được đường có nhiều pickup khác. Thử một số đường qua điểm trung gian gần hành lang incumbent; giữ nhãn theo tài nguyên **và tập pickup**, đánh giá giá trị biên theo brand/stock/visited. Giới hạn sinh đường ở các cạnh có khả năng đổi quyết định thay vì mở toàn bộ không gian trên mọi truy vấn.

Đây là điều chỉnh đề xuất riêng. Oracle Pareto hai tài nguyên đã được triển khai và thử; bản chỉ thay oracle không cải thiện bốn Practice sàng lọc và làm Mock Q18 giảm 6 phần. Không xếp việc bật lại cờ này như một hướng chưa thử hoặc một cách tăng điểm đã xác nhận.

## 8. Khai thác cấu trúc để chuyển công sang phần có ích

**Suy luận riêng.** Khi lịch tanker cố định, không có cản trở giữa patrol và `stock[p] >= số patrol` tại mọi điểm, số phần đội nhận bằng tổng số phần của từng patrol. Vẫn phải xử lý phủ brand và các trạng thái qua ngày.

Với một pool tuyến khả thi cho mỗi patrol, đặt `M_i = max số phần của một column của xe i`. Khi đó `sum(M_i)` là cận trên số phần **trong các pool này**. Nếu chọn một column đạt `M_i` cho từng xe và tổ hợp cũng đạt tối đa hai tiêu chí brand, tổ hợp đã tối ưu ba thành phần điểm trong pool. Nó chưa tối ưu access, nhiên liệu, lịch tanker khác hay tuyến chưa sinh. Nếu chưa phủ đủ brand, chỉ cần ghép các phương án sao cho đạt phủ, có thể dùng DP thưa theo brand mask và số phần.

Master hiện đã có cận tổng gain biên, nên ý tưởng không phải thêm lại cận vốn có: cần một nhánh giải chuyên biệt cho stock dư, giữ nhiều nghiệm đồng điểm có endpoint khác nhau và tránh duyệt tổ hợp chỉ để cải thiện tiêu chí phụ. Với Q07, 20/20 master đã tối ưu trong pool; ưu tiên sinh tuyến tốt hơn thay vì tăng `master_nodes` riêng cho bài này.

Kết hợp phân bổ ngân sách theo độ khó: đã đạt trần phần thì dành công cho endpoint; ít nhiên liệu thì dành cho lịch nạp; Beam không chạm work thì khảo sát width/tiềm năng. Lưu incumbent đã kiểm tra và truyền deadline xuống các vòng Python/C++; hiện runner kiểm tra deadline trước/sau cả planner, chưa ngắt toàn cục để trả phương án dự phòng trong lúc tìm kiếm. Tách chế độ đo work cố định khỏi chế độ thi dừng theo thời gian.

## 9. Traffic và chất lượng đánh giá

Q18 có `players=48`, trong khi lượt offline hiện dự báo từ traffic đội mình. Ngày hiện tại online đã biết roads thật: bất định cần xử lý chủ yếu ở trạng thái/traffic tương lai và đánh giá khả năng chuyển từ offline sang trận nhiều đội. Tạo đối thủ sinh traffic với mức dùng đường khác nhau, thử ngưỡng busy/jammed và đo độ bền của các quyết định bàn giao qua ngày.

Mở rộng bản đồ chưa dùng phát triển, tách theo họ bản đồ, gồm stock thấp, bình nhỏ, nhiều Agent/điểm và lịch ngày ngắn/dài xen kẽ. Không tính Q01/Q02 là hai mẫu độc lập. Benchmark hiện chưa có upper bound toàn bài, vì vậy thắng Reference không cho biết khoảng cách tới tối ưu.

## 10. Học điều khiển tìm kiếm sau khi có dữ liệu đủ rộng

Ưu tiên học chọn toán tử, mức phá, ngân sách Beam hoặc xếp hạng trạng thái cuối thay cho học sinh toàn bộ hành động ngay. Đầu vào có thể là thời gian chưa cải thiện, tỷ lệ ứng viên không hợp lệ, thiếu brand, phân bố nhiên liệu và thời gian còn lại. Cần có bộ sinh bản đồ và họ bản đồ test độc lập; không học bảng chọn theo ID của 16 fixture hiện tại.

Nguồn: Reijnen và cộng sự, ICAPS 2024, [*Online Control of Adaptive Large Neighborhood Search using Deep Reinforcement Learning*](https://arxiv.org/html/2211.00759v3). Paper học chọn toán tử, mức phá và tham số chấp nhận cho ALNS, có thử trên orienteering với thời gian ngẫu nhiên. Đây là cơ sở cho hướng bộ điều khiển, không chứng minh lợi ích khi chỉ huấn luyện trên tập HEXUDON hiện có. Có thể bắt đầu bằng luật đơn giản hoặc bandit trước DRL để có đối chứng rẻ.

## Lộ trình thử có giá trị thông tin cao

1. **Cải thiện trực tiếp trong ngày:** DP Select/ILS hoặc đổi 1→2 điểm; ALNS acceptance thích ứng; Beam có tiềm năng/đa dạng. Tách từng thay đổi, so cùng CPU trên cùng đầu ngày rồi trên cả trận.
2. **Cải thiện qua ngày:** endpoint có xét tanker/ngày kế, đánh giá lại rollout bằng chính sách đủ mạnh; ưu tiên các ngày đã bão hòa điểm hoặc trước ngày ngắn.
3. **Bình nhỏ:** sinh column theo lịch tanker với nhiều lần nạp, sau đó sửa chung cuộc hẹn; dùng Q18 làm ca phân tích và kiểm tra trên bản đồ chưa thấy.
4. Chốt một cấu hình chung bằng tập phát triển, báo mọi regression trên bộ test độc lập; đánh giá đúng vector `(loại toàn trận, tổng loại ngày, tổng phần)`, planning/validation/API, deadline và độ ổn định qua seed. Không ghép best-of theo ID thành kết quả một solver.

Không ưu tiên tăng work cap Beam, tăng số vòng một cách đồng loạt, tối ưu tranh chấp stock trên bộ stock dư, hoặc bật lại toàn bộ các cờ đã có regression. Các hướng đó cần giả thuyết cụ thể và đối chứng mới trước khi tiêu thêm ngân sách.

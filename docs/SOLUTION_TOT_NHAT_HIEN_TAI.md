# Solver mặc định của CLI Python và các nhánh PvP

Phân loại theo điểm chạy, cập nhật ngày **02/12/2026**. Các chi tiết thuật toán và bảng điểm Stage 3 bên dưới thuộc đợt kiểm chứng **14/11/2026**.

| Phạm vi | Solver và căn cứ |
| --- | --- |
| CLI Python ở thư mục gốc | `config.json` chọn Stage 3 Exact, solver `portfolio`, seed `20261108`. |
| Gói PvP được duyệt ngày 01/12/2026 | x10 trên Khang, qua launcher và client đóng gói. [Hướng dẫn vận hành x10](../deliverables/hexudon-pvp-20261201-x10/README.md) |
| Nghiên cứu m2 trên 19 map btq | Đối chứng m2 + v2 dùng `subPolicy=0,ubFreeze=0`. Thêm `rollEnd=3` cho kết quả 22 thắng, 17 hòa, 18 thua qua 57 cặp, dẫn ở 1/3 seed. Giữ v2 làm đối chứng mặc định của nhánh m2. [Benchmark ghép cặp](../artifacts/live-maquy-20261119/runs/goal-20261126/iter5/external_eval/codex-followup/khang-rollend-paired/REPORT.md) |

**Cấu hình mặc định của CLI Python là Stage 3 Exact**, chạy solver `portfolio` với seed `20261108`. Tệp mặc định ở thư mục gốc và cấu hình mang tên `portfolio-stage3-exact-unguarded` dùng cùng tham số lập kế hoạch. Trên 16 bản đồ khác nhau, cấu hình này tăng **39 phần** ở seed mặc định và **9 phần** ở seed đối chứng so với Stage 3 Adaptive. Cả hai lượt đạt mức tối đa ở hai tiêu chí về loại udon. [Cấu hình mặc định](../config.json) · [Cấu hình tương ứng](../configs/portfolio-stage3-exact-unguarded.json) · [Báo cáo đối chứng](RESEARCH_EXACT_ROUTES_LIVE.md)

Các số đo 16 bản đồ trên thuộc bộ V1. Trong kiểm toán gồm 30 mục V1 và snapshot ngày 14/11, phương án offline tốt nhất đã lưu đạt tối đa loại cả trận ở cả 30 mục và tối đa loại-ngày ở 29 mục. Bốn Practice mới Q02–Q05 đạt 320/320 loại-ngày, Q01 còn 312/320. Q04 đạt `(32,320,382)` sau khi lập lại ngày 4–5, vét cạn tuyến phủ đủ ngày 6 rồi chạy tiếp cả trận. Đây là các phương án thu được từ nhiều lượt nghiên cứu xuyên ngày. Khả năng tự tạo phương án đạt tối đa trên mọi map trong thời gian thi vẫn cần được hoàn thiện và kiểm chứng. [Nghiên cứu ưu tiên phủ loại và replay](history/RESEARCH_COVERAGE_PRIORITY.md)

## 1. Mô hình bài toán và mục tiêu

Mỗi ngày, solver nhận số bước được phép, vị trí và nhiên liệu của từng xe, trạng thái đường và tập loại udon đội đã thu từ đầu trận. Địa hình lục giác được biểu diễn thành đồ thị có hướng. Chi phí tính theo **ô xuất phát**. Đồng bằng tốn 2 bước và 1 nhiên liệu, núi tốn 3 bước và 2 nhiên liệu, đường tốn 1/2/4 bước tùy giao thông và 2 nhiên liệu. Xe tiếp nhiên liệu đi theo cùng chi phí thời gian và di chuyển không tốn nhiên liệu. Hai xe có thể cùng chiếm một ô, khi đó xe tuần tra được nạp đầy tự động.

Mỗi lượt ghé hợp lệ có thể lấy một phần nếu quán còn tồn kho. Mỗi xe tuần tra chỉ lấy một lần tại mỗi quán trong ngày. Tồn kho dùng chung giữa các xe của đội và được làm mới đầu ngày. Vị trí và nhiên liệu được chuyển sang ngày sau. Thời gian chiếm ô đường trong hai ngày gần nhất, kể cả lúc chờ trên đường, góp vào trạng thái giao thông của ngày kế tiếp. Chế độ online dùng trạng thái giao thông server trả về. Chế độ offline dự báo từ lịch sử của đội mình, vẫn chia lưu lượng theo số đội trong bản đồ. [Luật mô phỏng và quy ước](../README.md#quy-ước-luật-và-baseline)

Điểm trận là bộ ba so sánh theo thứ tự sau. Chỉ xét tiêu chí kế tiếp khi hai phương án hòa ở tiêu chí hiện tại.

1. Số **loại udon khác nhau trong cả trận**.
2. **Tổng số loại khác nhau của từng ngày**, cộng qua các ngày.
3. **Tổng số phần** thu được.

Trong một ngày, solver tính hai mục đầu bằng hợp của các loại đã thu trước đó với loại thu hôm nay, và số loại riêng hôm nay. Bộ so sánh chính của portfolio dùng thêm khả năng tiếp cận quán cuối ngày, rồi tổng nhiên liệu còn lại của các xe tuần tra để phá hòa. Khả năng tiếp cận tính từ chi phí đến sáu quán dễ tới nhất cho mỗi xe và chi phí để cả đội tiếp cận từng loại, có phạt thiếu nhiên liệu. Các chi phí này dùng tình trạng đường hiện tại. [Thước đo khả năng tiếp cận](../hexudon/cover/terminal_access.py)

## 2. Solver lập phương án mỗi ngày như thế nào

### Tìm đường và đồng bộ tiếp nhiên liệu

Solver lưu cây đường đi Dijkstra theo ô xuất phát và dùng lại trong ngày. Khi nối hai mục tiêu, bộ giải mã ưu tiên đường nhanh nhất, phá hòa bằng nhiên liệu. Nếu đường đó vượt ngân sách, nó thử đường ít tốn nhiên liệu nhất, phá hòa bằng thời gian. Mọi quán đi ngang cũng được tính khi mô phỏng.

Phương án tìm kiếm ban đầu là danh sách quán theo thứ tự của từng xe. Bộ giải mã chuyển các danh sách thành hành động di chuyển, chờ và hẹn nạp, đồng thời theo dõi tồn kho chung. Khi xe tuần tra dưới 25% nhiên liệu hoặc thiếu tài nguyên để đến mục tiêu, bộ giải mã thử cho xe tuần tra và xe tiếp nhiên liệu cùng di chuyển tới một ô hẹn. Các điểm thử gồm hai vị trí hiện tại, mục tiêu, các ô trên tuyến dự kiến và các quán gần hai xe. Điểm hẹn phải cho phép xe tuần tra đến bằng nhiên liệu đang có và tiếp tục đến mục tiêu trong thời gian còn lại. [Bộ giải mã và chọn điểm hẹn](../hexudon/solvers/hybrid.py)

### Greedy, phủ loại và ALNS

- **Greedy** cho phương án khả thi ban đầu. Solver ưu tiên loại còn thiếu trong trận, rồi loại còn thiếu trong ngày, sau đó chọn mục tiêu có thể đến sớm. Một lượt lập kế hoạch thông thường chạy nhánh Coordinated chính và một lượt khởi động lại với seed dẫn xuất khác.
- **Khởi tạo theo độ phủ** tạo 12 bộ khung, thay đổi mức ưu tiên giữa loại hiếm, chi phí chèn quán và cân bằng tải giữa các xe. Nếu vẫn thiếu loại, Beam Search chuyên phủ loại mở tối đa 16 nhánh mỗi trạng thái, giữ tối đa 96 trạng thái mỗi lớp.
- **ALNS** (*Adaptive Large Neighborhood Search*) chạy 256 vòng mỗi lượt Coordinated. Mỗi vòng bỏ một nhóm quán rồi chèn lại. Bốn cách bỏ là chọn ngẫu nhiên, chọn các quán gần một điểm neo, cắt đoạn liên tiếp và bỏ nhóm cùng loại. Bước dựng lại dùng **regret-2**, ưu tiên quán có chênh lệch lớn giữa hai vị trí chèn tốt nhất. Tỷ lệ phá cơ sở là 20%, tăng định kỳ và tăng thêm khi nhiều vòng chưa cải thiện.
- **Simulated annealing** cho phép nhánh đang tìm kiếm tạm mất một số phần khi hai tiêu chí về loại giữ nguyên, với xác suất giảm theo nhiệt độ. Nhiệt độ bắt đầu ở 3 và giảm dần về 0. Trọng số toán tử được cập nhật theo kết quả từng lần dùng với hệ số 0,08. Phương án tốt nhất vẫn được giữ riêng. Sau ALNS, solver thử chuyển quán, chuyển đoạn và đổi đuôi tuyến giữa các xe. [ALNS và các lân cận](history/RESEARCH_STAGE2_METHODS.md) · [Tham số Coordinated](../hexudon/solvers/coordinated.py)

### Kho tuyến, ghép tuyến và Beam Search theo tài nguyên

1. **Mở rộng kho tuyến.** Thử tối đa 32 quán làm điểm mở đầu cho mỗi xe với hai cách nối tiếp. Ưu tiên quán thuộc loại còn thiếu. Thử thêm 12 cách sinh tuyến đơn xe. Sửa tuyến tối đa ba vòng bằng quy hoạch động theo cụm để đổi quán đại diện cùng loại, và bằng **SWAP\*** để trao đổi quán giữa hai xe rồi chèn ở vị trí có lợi.
2. **Ghép tuyến cho cả đội.** Một cột là một tuyến ứng viên của một xe tuần tra. Với mỗi lịch xe tiếp nhiên liệu được thử, solver tính lịch vị trí theo bước một lần rồi phát lại tuyến từng xe theo lịch đó. Sau khi lọc theo nhiên liệu, mỗi xe giữ tối đa 128 cột. Bộ chọn tổ hợp C++ dùng branch-and-bound để chọn một cột cho mỗi xe, tính chung tồn kho và độ phủ của cả đội. Nó xét tối đa hai lịch xe tiếp nhiên liệu độc lập, mỗi lịch có giới hạn riêng về nút tìm kiếm và lượng công việc. Kết quả được phát lại bằng mô phỏng đồng thời cả đội.
3. **Sửa tuyến theo ngân sách thời gian và nhiên liệu.** Beam Search cho từng xe thử từ đầu ngày và từ các mốc nạp quan sát được của tuyến đang giữ. Mỗi cạnh ghi nhận cả các quán đi ngang. Beam nhìn thử thêm tối đa bốn cạnh bằng tài nguyên của ngày hiện tại để xếp hạng tuyến đang xây dựng. Hạn ngạch theo điểm cuối giữ nhiều vị trí kết thúc trong tập ứng viên. Solver chạy tối đa hai vòng Beam, rồi thử thêm 16 vòng sửa tuyến cục bộ. [Route master](PORTFOLIO_V3_ALGORITHM.md) · [Beam có dự báo và hạn ngạch điểm cuối](history/RESEARCH_STAGE2_METHODS.md) · [Luồng lập kế hoạch](../hexudon/solvers/research_v3.py)

### Sửa tuyến theo độ dài ngày

| Điều kiện | Thuật toán và hành vi |
| --- | --- |
| Tối đa **105 bước**, được phép sửa tuyến sớm hoặc là ngày cuối | Bộ giải ngày ngắn liệt kê tuyến đơn xe theo tập quán và điểm cuối. Mỗi xe có thể giữ tuyến cũ hoặc dùng tuyến thay thế đi được bằng nhiên liệu ban đầu. Bộ ghép xét độ phủ chung qua mặt nạ loại. Nhánh này dùng khi tồn kho dương của mỗi quán đủ cho mọi xe tuần tra. |
| Từ **106 bước**, được phép sửa tuyến sớm | **Iterated Local Search (ILS)** chạy 160 vòng, giữ tiền tố tới các mốc nạp được chọn và tìm đuôi tuyến mới với thời gian, nhiên liệu còn lại. Đường tới quán đích có thể lấy thêm phần ở các quán đi ngang. Các tuyến tìm được có thể được ghép lại dưới cùng lịch xe tiếp nhiên liệu. |
| Ngày cuối | ILS dùng tối đa 480 vòng và có thêm phép dời một cụm một hoặc hai quán. Nếu bản đồ đủ điều kiện sửa sớm và đội còn dưới cận số phần theo tồn kho, thử thêm một lượt lập kế hoạch rút gọn với seed khác. |
| Tối đa **140 bước** | Chạy thêm bước orienteering bằng branch-and-bound, kể cả trên bản đồ bị chặn sửa tuyến sớm, nếu đủ điều kiện áp dụng ở mục 3. |

Solver hoãn nhánh ngày ngắn và ILS tới ngày cuối nếu sức chứa nhiên liệu **dưới 75%** số bước của ngày dài nhất, hoặc nếu bản đồ **nhiều đội** có **hơn 5 xe hoặc không quá 20 quán**. Cùng điều kiện này cũng quyết định có thử lượt khởi động lại bổ sung ở ngày cuối hay không. [Quy tắc Stage 3 Adaptive](RESEARCH_STAGE3_RESULTS.md) · [Điều kiện trong planner](../hexudon/solvers/research_v3.py)

## 3. Phần mới của cấu hình Exact

**Orienteering** tìm tuyến mở ghé nhiều quán nhất trong giới hạn tài nguyên, xuất phát ở vị trí hiện tại của xe. Bước này áp dụng khi ngày có tối đa 140 bước, đội có một xe tiếp nhiên liệu và có từ 1 đến 60 quán còn hàng đầu ngày. Tồn kho dương của mỗi quán phải ít nhất bằng số xe tuần tra. Khi đó, mỗi xe có thể lấy một phần ở cùng quán mà vẫn đủ hàng cho tất cả xe khác.

1. **Xác định loại bắt buộc của từng xe.** Phát lại phương án đang giữ. Nếu một loại hôm nay chỉ do một xe tuần tra thu được, tuyến mới của xe đó phải ghé ít nhất một quán thuộc loại ấy. Ví dụ, nếu chỉ xe A thu được udon loại X, tuyến thay của A cần giữ loại X dù đổi sang quán khác. Hạn chế này giúp tập trung tìm tuyến có thể thực sự được chấp nhận theo điểm cả đội.
2. **Giải hai bài cho mỗi xe.** Một bài chỉ giới hạn thời gian. Bài còn lại giới hạn thêm lượng nhiên liệu xe đang có, nên tuyến thu được có thể chạy mà không cần nạp giữa ngày. Cả hai dùng ma trận đường ngắn nhất theo thời gian trong tình trạng đường của ngày hiện tại. Mỗi cạnh trong bài có ràng buộc nhiên liệu dùng chi phí nhiên liệu của chính đường nhanh nhất đã chọn.
3. **Cắt nhánh bằng cận kiểu knapsack.** Với mỗi quán chưa ghé, lấy chi phí cạnh vào thấp nhất còn có thể dùng. Từ các chi phí này tính số quán tối đa có thể ghé thêm trong thời gian còn lại. Nếu có giới hạn nhiên liệu, tính thêm cận theo nhiên liệu và lấy cận chặt hơn. Nhánh không còn triển vọng được cắt. Mỗi lần giải duyệt tối đa 1.500.000 nút. Solver lưu tuyến tốt nhất tìm thấy theo các điểm kết thúc đã xét, dùng `slack = 1` để tiếp tục xét cả tuyến ít hơn một phần nhằm có thêm lựa chọn điểm cuối.
4. **Thử thay tối đa ba tuyến cho mỗi xe.** Xe có khoảng tăng dự kiến lớn được xét trước. Với mỗi đề xuất, solver thử xếp lại lịch tiếp nhiên liệu bằng quy hoạch động theo bước, ô hiện tại của xe tiếp nhiên liệu và tập xe đã được hỗ trợ. Mỗi lần gặp cần đúng ô và đúng bước. Các lần nạp cần thiết để hoàn thành tuyến là ràng buộc của bộ xếp lịch. Hàm xếp hạng ưu tiên nhiên liệu bàn giao và phạt chiếm ô đường. Solver cũng thử giữ lịch tiếp nhiên liệu hiện tại nếu cần, rồi mô phỏng đồng thời toàn đội và chỉ giữ thay đổi nếu khóa xếp hạng tăng.

Tên **Exact** chỉ phương pháp tìm kiếm tổ hợp trong bài toán con một xe. Ngưỡng nút, phạm vi đường đi trên mỗi cặp điểm và số tuyến thử giới hạn kết quả của bộ giải thi. Các tuyến được so với phương án đang giữ trên **cùng trạng thái đầu ngày**. Một thay đổi có lợi hôm nay vẫn có thể làm tổng phần cuối trận giảm do trạng thái bàn giao và giao thông thay đổi. [Phương pháp, số liệu loại ứng viên và phạm vi kiểm thử](RESEARCH_EXACT_ROUTES_LIVE.md)

## 4. Bàn giao sang ngày kế tiếp và xử lý deadline

**Handoff hai ngày** chạy trên bản đồ một đội, khi đủ điều kiện sửa sớm và ngày tiếp theo vừa ngắn hơn ngày hiện tại vừa có tối đa 105 bước. Solver giữ tối đa năm phương án hôm nay có trạng thái cuối khác nhau, gồm phương án đang giữ. Mỗi phương án phải giữ mọi loại đã đạt hôm nay và ít nhất bằng số phần hiện tại. Nó có thể dùng thời gian chờ cuối ngày để đổi vị trí kết thúc. Solver giải thử ngày mai bằng bản Coordinated rút gọn, rồi chọn theo điểm gộp của hai ngày. Trong offline, giao thông dự báo lấy từ lịch sử và lưu lượng của phương án được thử. Runner online hiện dùng trạng thái đường đang quan sát làm thông tin cho lượt phát thử. Khi ngày mới bắt đầu, tuyến dự báo được mô phỏng lại với quan sát thực và chỉ được chọn nếu cải thiện bộ ba điểm chính thức của ngày đó. [Handoff và điều kiện tái sử dụng](../hexudon/cover/handoff.py) · [Luồng online/offline](../hexudon/app/runner.py)

Ở chế độ `live` có deadline, solver chạy trong tiến trình riêng. Nó lưu các phương án đã qua mô phỏng từ Greedy tới những mốc hoàn tất sau đó. Thời điểm cắt lập kế hoạch là **deadline còn sớm nhất trừ 2 giây đệm nộp và 0,35 giây dành cho kiểm tra, ghi hồ sơ**. Nếu bị cắt giữa chừng, runner lấy checkpoint đã ghi xong gần nhất. Nếu chưa có checkpoint, runner dùng phương án chờ đã kiểm tra. Tuyến được thêm thời gian chờ cho đủ số bước, kiểm tra và mô phỏng lại trên trạng thái ngày hiện tại trước khi gửi. Các thành phần C++ có thể được biên dịch trước khi bắt đầu ngày thi. [Cutoff và checkpoint](../hexudon/core/deadline.py) · [Vận hành Stage 3](RESEARCH_STAGE3_RESULTS.md#thời-gian-và-cutoff)

## 5. Tham số của cấu hình thi

Các nhóm tìm kiếm nằm trong `planner.search`. Các khóa ghi **mặc định kế thừa** có hiệu lực qua bộ tham số của solver. Seed từng ngày được tạo từ seed tổng, mã băm cấu hình luật của bản đồ và chỉ số ngày. Hai ID dùng cùng bản đồ nhận cùng seed ngày. Tái lập phương án còn cần cùng trạng thái đầu ngày, mã solver và cấu hình. [Tệp cấu hình đầy đủ](../config.json) · [Quy tắc seed](REPRODUCIBILITY.md)

| Nhóm | Tham số đang dùng |
| --- | --- |
| Solver và vai trò | `solver = portfolio`, `seed = 20261108`, `refuelers = 1`, `refuel_threshold = 0.25`. Chính sách mặc định chọn xe chỉ số 0 làm xe tiếp nhiên liệu, các xe còn lại làm tuần tra. |
| Phủ loại và ALNS | `coverage_seeds = 12`, `coverage_beam_width = 96`, `coverage_beam_branches = 16`, `alns_iterations = 256`, `destroy_fraction = 0.2`, `alns_acceptance = sa`, `alns_temperature = 3`, `alns_weight_decay = 0.08`, `alns_adaptive_destroy = true`, `native_search = true`, `base_restarts = 1`. |
| Sửa phân công và sinh tuyến | `local_candidates = 32`, `rescue_candidates = 48`, `exchange_candidates = 48`, `exchange_rounds = 3`, `polish_rounds = 3`, `swap_star_candidates = 64`, `swap_star_insertions = 2`, `cluster_optimization = true`, `prefix_points = 32`, `prefix_variants = 2`, `solo_columns = 12`. |
| Ghép tuyến | `route_master = true`, `master_columns = 128`, `master_nodes = 8.000.000`, `master_work = 120.000.000`, `master_backbones = 2`. |
| Beam và sửa tuyến cục bộ | `patrol_beam_rounds = 2`, `patrol_beam_width = 1024`, `patrol_beam_keep = 16`, `patrol_beam_work = 5.000.000`, `beam_forecast = 4`, `beam_quota = true`, `beam_all_refuel_prefixes = true`, `patrol_local_iterations = 16`. |
| Điểm hẹn và phá hòa | `refuel_points = 6`, `terminal_access = true`. |
| Ngày ngắn, ILS, ngày cuối | `short_route_steps = 105`, `patrol_ils_iterations = 160`, `patrol_ils_final_iterations = 480`, `route_polish_guard = true`, `route_polish_guard_selective = true`, `final_restarts = 1`. Mặc định kế thừa `short_route_work = 4.000.000`, `patrol_ils_min_steps = 106`. |
| Orienteering | `exact_route_steps = 140`, `exact_route_nodes = 1.500.000`, `exact_route_slack = 1`, `exact_route_top = 3`, `exact_route_unguarded = true`. |
| Handoff | `handoff_candidates = 5`, `handoff_reuse = true`, `handoff_slack = 0`, `handoff_single_player = true`. Mặc định kế thừa `handoff_steps = 105`, `handoff_work = 300.000`. |
| Vận hành | `deadline_margin_seconds = 2`, `poll_seconds = 1`, `min_request_interval = 0.35`, `timeout_seconds = 15`. |

Các cấu hình quét thử tăng bước orienteering tới 160, hoặc tăng lên 5 tuyến thử, `slack = 2` và 3 triệu nút cho kết quả phụ thuộc seed. Lợi thế trung bình chỉ khoảng 4–6 phần trên toàn bộ 16 bản đồ. Bản mặc định giữ 140 bước và ngân sách tìm kiếm thấp hơn. [Quét tham số](RESEARCH_EXACT_ROUTES_LIVE.md#quét-tham-số)

## 6. Kết quả và phạm vi kiểm chứng

Benchmark chạy offline từ ngày đầu trên **8 bản đồ Practice và 8 bản đồ Mock**, tổng **154 ngày cho mỗi seed và cấu hình**. Practice Q02 trùng Q01 nên tính một lần. Thắng, hòa và thua bên dưới được tính theo bộ ba điểm chính thức trên từng bản đồ.

| Seed | Adaptive, tổng phần | Exact, tổng phần | Chênh lệch | Exact thắng / hòa / thua |
| --- | ---: | ---: | ---: | ---: |
| `20261108` | 11.223 | **11.262** | **+39** | 5 / 8 / 3 |
| `20261111` | 11.189 | **11.198** | **+9** | 5 / 7 / 4 |

Exact đạt **2.674 loại-ngày** ở cả hai seed. Ở seed thứ hai, Practice Q03 chuyển từ **(20, 199, 674)** lên **(20, 200, 666)**. Đội có thêm một loại-ngày nên kết quả xếp hạng cao hơn dù thu ít hơn tám phần. Mock Q03 tăng lần lượt 14 và 19 phần. Mock Q18 giảm lần lượt 2 và 5 phần với cùng độ phủ. [Adaptive, seed mặc định](../artifacts/goal4/g4eval1.json) · [Adaptive, seed đối chứng](../artifacts/goal4/g4eval2.json) · [Exact, seed mặc định](../artifacts/goal4/g4eval3.json) · [Exact, seed đối chứng](../artifacts/goal4/g4eval4.json)

Khi chạy riêng từng trận trên máy phát triển, **0/80 ngày** trên tám bản đồ đo thời gian vượt ngân sách lập kế hoạch và kiểm tra. Trong nhóm ngân sách 27 giây, ngày chậm nhất mất **11,76 giây**. Trong nhóm 42 giây, ngày chậm nhất mất **29,03 giây**. Hai mức ngân sách đã chừa 3 giây so với thời lượng ngày 30/45 giây. Số đo cả bộ chạy tám trận đồng thời chịu tranh chấp CPU. Các mốc chạy riêng đo bằng mô phỏng offline, với giao thông đội mình và thời gian xử lý cục bộ. [Số đo ngày 30 giây](../artifacts/goal4/g4solo-30s.json) · [Số đo bản đồ nặng](../artifacts/goal4/g4solo-final.json)

### Kỷ lục Practice offline

Mốc **6.089 phần trên 8 bản đồ Practice khác nhau** là tổng điểm của phương án tốt nhất đã lưu cho từng bản đồ, tăng từ 6.039 phần và giữ tối đa hai tiêu chí loại ở cả tám bài. Quy trình giữ tối đa ba phương án tốt và khác nhau làm điểm khởi đầu cho từng vòng. Nó luân phiên Beam xuyên ngày có cột orienteering, rollout thường, Beam sửa tuyến xe và tối ưu cửa sổ bàn giao, với seed và ngân sách theo từng lượt. Các cấu hình có cột orienteering đóng góp 39 trong số 50 phần tăng. Toàn đợt mất khoảng bảy giờ trên tám lõi. Simulator độc lập đã khóa phát lại đủ 80 ngày của tám phương án và thêm 10 ngày dùng phương án Q01 trên bản đồ Q02. [Phương pháp và điểm từng bản đồ](history/RESEARCH_PRACTICE_MAX.md) · [Hồ sơ kiểm chứng](../artifacts/goal3/summary.json)

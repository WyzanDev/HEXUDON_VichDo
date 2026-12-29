# Stage 4: phủ loại và bàn giao giữa hai ngày

Cập nhật 2026-11-14T22:52:31+07:00. Codex tiếp tục công việc Claude đang dở. Mục tiêu: đạt trần TC1, TC2 trong ngân sách ngày, rồi mới ưu tiên TC3. Cấu hình thi vẫn là [config.json](../config.json); Stage 4 là ứng viên offline.

## Kết quả chốt khi chạy riêng

Cùng năm Practice ngày 14/11, seed `20261108`, một tanker và bốn patrol, simulator và giao thông dự báo từ đội mình. Điểm ghi theo thứ tự loại toàn trận, tổng loại-ngày, tổng phần.

| Map | Stage 3 Exact | Stage 4 rollout | Chênh TC2 | Chênh phần | Ngày chậm nhất |
| --- | --- | --- | ---: | ---: | ---: |
| Q01 | (32,303,399) | (32,310,380) | +7 | -19 | 24.00 s |
| Q02 | (32,320,487) | (32,320,485) | +0 | -2 | 25.67 s |
| Q03 | (32,314,441) | (32,320,466) | +6 | +25 | 25.31 s |
| Q04 | (32,313,404) | (32,318,398) | +5 | -6 | 20.23 s |
| Q05 | (32,316,417) | (32,320,402) | +4 | -15 | 15.68 s |

Theo điểm chính thức: **4 thắng / 0 hòa / 1 thua**. TC1 đạt 32/32 trên cả năm map. TC2 tăng tổng cộng **22 loại-ngày**, phần hụt giảm từ 34 xuống **12**. Tổng số phần giảm **17**; riêng Q02 hòa hai tiêu chí loại nhưng mất hai phần nên vẫn là một trận thua khi so đủ bộ ba.

**50/50 ngày không vượt ngân sách 27 giây**. Lập kế hoạch cộng kiểm tra: p95 **24.00 giây** theo nearest rank, lớn nhất **25.67 giây**, khoảng dư nhỏ nhất so với ngân sách là **1.33 giây**. Mỗi map chạy riêng, kernel được chuẩn bị trước. Kết luận này áp dụng cho một seed, năm map đã biết và giao thông Practice; chưa phải chứng nhận deadline trên mọi map/seed hay giao thông nhiều đội.

Đối chứng Q01/Q03 dùng hai lượt solo đã có từ 20:44–20:48. Đã kiểm tra cùng cấu hình, vai trò, hash kernel và mọi hành động/trạng thái cuối ngày với lượt đối chứng vừa chạy lại. Q02/Q04/Q05 được đo solo mới trong đợt này. Chi tiết nguồn và giờ đo có trong [kiểm toán cuối](../artifacts/goal5/codex-support-20261114/final-audit.json).

## Kiểm chứng và nguồn tái lập

- **306 kiểm thử qua**, không lỗi; lượt cuối mất 53,27 giây.
- Phát lại từ trạng thái ban đầu đủ **100 ngày** của năm cặp đối chứng/ứng viên. Mỗi ngày khớp quan sát đầu ngày, vị trí, nhiên liệu, loại, số phần và lịch sử chiếm đường; tổng điểm cũng khớp.
- Replay server đã lưu: **10 ngày, 1.726 frame đội**, bốn xe mỗi frame, khớp simulator.
- Nguồn solver cuối khớp [manifest đã đóng băng](../artifacts/goal5/codex-support-20261114/rollout-fast-source.json). Hash cấu hình thi không đổi.

[Script kiểm toán](../artifacts/goal5/codex-support-20261114/audit.py) tạo [báo cáo cuối](../artifacts/goal5/codex-support-20261114/final-audit.json) và [các trạng thái còn thiếu loại](../artifacts/goal5/codex-support-20261114/remaining-coverage.json). Hồ sơ chứa observation hợp lệ và đường dẫn ngày trước; có thể tiếp tục nghiên cứu đúng nhánh mà không ghép trạng thái từ lượt khác.

## Sửa kết luận về nhiên liệu

Kernel phủ loại giữ nhãn nhanh nhất cho mỗi tập điểm và điểm cuối, rồi hai thứ tự đại diện cho mỗi tập. Khi thời gian và nhiên liệu không tỷ lệ, nó có thể bỏ tuyến chậm hơn nhưng ít tốn nhiên liệu hơn. Duyệt xong các nhãn đã giữ không chứng minh rằng không có tuyến đủ nhiên liệu.

Kernel nay báo `resource_exact`. Cờ `exact` chỉ bật khi nhiên liệu tỷ lệ với thời gian trên mô hình bao đóng tuyến và các giới hạn duyệt đều không bị chạm. Các trường hợp khác vẫn có thể sinh tuyến hữu ích, nhưng số loại thiếu không được dùng làm chứng nhận bất khả thi cho HEXUDON. Đã giữ [ca phản ví dụ](../artifacts/goal5/codex-support-20261114/fuel-counterexample.txt), thêm kiểm thử và kiểm tra đầu vào trì hoãn trong khoảng hợp lệ của ngày.

## Bàn giao theo giao thông và kế hoạch ngày sau

Hai phương án có cùng vị trí và nhiên liệu cuối ngày vẫn có thể tạo tắc đường khác nhau. Chữ ký khử trùng giữ cả dự báo trạng thái đường. Bước sàng lọc dùng mạng đường chung; tối đa bốn ứng viên tốt nhất, luôn gồm phương án hiện tại, được chấm lại trên giao thông riêng. Lượt đánh giá không trả kết quả không được coi là phương án thắng.

Vì mô hình nhiên liệu chỉ xấp xỉ tanker, đánh giá này có thể quá bi quan. Rollout dùng năm bộ khởi tạo phủ loại và **32 vòng ALNS**, trên tối đa **bốn** ứng viên. Kế hoạch ngày sau được mô phỏng lại; chọn bàn giao theo điểm cửa sổ hai ngày và lưu hành động tiếp tục cho ngày sau.

Phép thử phương án hiện tại chạy trước bước liệt kê tập điểm và lập lại tanker. Nếu cả hôm nay và ngày mai đã phủ đủ thì giữ nó, giảm công việc. Nếu hôm nay còn thiếu thì vẫn phải xét phương án khác, kể cả khi ngày mai đã đủ. Kết quả ngày sau được cache để không lập lại cùng phép thử.

Cấu hình riêng: [giao thông riêng](../configs/archive/portfolio-stage4-cover-owntraffic.json) và [rollout](../configs/portfolio-stage4-cover-rollout.json). Rollout thêm `cover_handoff_verify = 4`, `cover_handoff_rollout = 32`; yêu cầu bật `handoff_reuse`. Các tùy chọn mới mặc định tắt trong solver thi.

## Vì sao không dùng điểm song song để chốt

Kernel phủ loại có bảo vệ timeout 10 giây; kernel short-routes cũ có bảo vệ 8 giây. Khi tranh CPU, một lượt có thể dùng phương án dự phòng và rẽ sang chuỗi vị trí/nhiên liệu khác. Đã quan sát điều này ở Q03/Q05. Ví dụ, đối chứng Q05 chạy song song có 396 phần, chạy riêng có 417; ứng viên sau tối ưu chạy song song có 422 phần, chạy riêng có 402. Bảng chốt ở đầu tài liệu dùng số đo solo.

Lịch sử vẫn giữ: [hai biến thể Claude](../artifacts/goal5/codex-support-20261114/claude-variants-audit.json), [giao thông riêng](../artifacts/goal5/codex-support-owntraffic.json), [rollout trước tối ưu](../artifacts/goal5/codex-support-rollout.json), [rollout sau tối ưu chạy song song](../artifacts/goal5/codex-support-rollout-fast.json). Chúng là các lượt sàng lọc với nguồn đã lưu riêng, không thay thế số đo solo.

## Việc còn lại cho lượt nghiên cứu tiếp

Chỉ số ngày bắt đầu từ 0:

- **Q01: 310/320.** ngày 1 (66 bước) thiếu 5,31; ngày 4 (79 bước) thiếu 31; ngày 6 (65 bước) thiếu 7,10,19,30; ngày 7 (64 bước) thiếu 1,23,31.
- **Q04: 318/320.** ngày 4 (70 bước) thiếu 26; ngày 5 (73 bước) thiếu 26.

Ưu tiên tiếp theo: tạo thêm điểm kết thúc hợp lệ trước các ngày ngắn, ví dụ từ các bước chờ cuối ngày qua [suffix_candidates](../hexudon/cover/handoff.py), rồi kiểm tra lại đúng lịch sử nhiên liệu và giao thông. Q04 cần xử lý chung cửa sổ trước hai ngày thiếu loại 26. Q01 cần kiểm tra cả vị trí đầu ngày và đường do tanker/patrol chiếm ở hai ngày trước. Mở rộng nhãn Pareto thời gian–nhiên liệu chỉ nên giữ khi số đo cho thấy vẫn trong ngân sách.

Chưa quét seed khác hoặc chạy hồi quy Stage 4 trên toàn bộ V1/Mock. Những phương án nghiên cứu xuyên ngày đã lưu có mốc Q01 312 và Q04 320, nhưng thuộc nhánh khác; Stage 4 hiện chưa tự tái tạo được các mốc đó. [Nghiên cứu phủ loại trước đây](history/RESEARCH_COVERAGE_PRIORITY.md).

Chưa thay cấu hình thi hoặc nộp Stage 4 lên server trong đợt tiếp quản này.

## Cập nhật 15/11: giới hạn theo loại map và giảm thời gian

Claude tiếp tục từ bản rollout. Ứng viên hiện tại là [portfolio-stage4-single-source](../configs/portfolio-stage4-single-source.json): bản rollout cộng `single_source_skips_short_routes = true`. Cấu hình thi [config.json](../config.json) vẫn là Stage 3.

### Thay đổi

- **Chỉ bật trên map một nguồn.** Một map là "một nguồn" khi mỗi loại còn hàng có đúng một quán. Bước chọn bàn giao theo độ phủ chỉ chạy trên các map này. Trên map khác, solver chạy đúng như Stage 3. Lý do: trên 8 Practice V1, bản rollout giữ trần loại nhưng mất 10 phần, vì khi hai ngày đã phủ đủ nó bỏ qua bước bàn giao cũ vốn tối ưu số phần.
- **Bỏ bộ giải ngày ngắn trên map một nguồn.** Bảng phủ cả đội của nó chỉ hỗ trợ tối đa 20 loại. Tắt nó trên 5 Practice 14/11 không đổi tổng loại-ngày ở map nào, số phần đổi −1 đến +20, và mỗi ngày ≤ 105 bước bớt khoảng 5 giây.
- **Bỏ phần chấm lại shortlist khi có rollout.** Rollout đã phát lại từng phương án trên giao thông riêng và quyết định bàn giao. Chấm lại bằng mô hình phủ chỉ lặp việc đó; bỏ đi không đổi quyết định.
- **Bảng băm địa chỉ mở trong [team_cover.cpp](../hexudon/native/src/team_cover.cpp).** Liệt kê tập điểm chèn và tra hàng triệu nhãn. Khi nhiều thứ tự cùng thời gian và nhiên liệu, thứ tự có điểm cuối nhỏ hơn được chọn, nên kết quả không phụ thuộc bố cục bảng.

Hai thay đổi cuối đưa bước chọn bàn giao ở ngày chậm nhất (Q03, seed `20261111`, ngày 0) từ 18,6 giây xuống 8,4 giây.

### Kết quả chạy riêng từng trận

Năm Practice 14/11, mỗi trận chạy một mình, kernel chuẩn bị trước, ngân sách 27 giây mỗi ngày.

| Map | Stage 3, seed 20261108 | Stage 4, seed 20261108 | Stage 3, seed 20261111 | Stage 4, seed 20261111 |
| --- | --- | --- | --- | --- |
| Q01 | (32,303,399) | (32,310,380) | (32,304,385) | (32,309,400) |
| Q02 | (32,320,487) | (32,320,484) | (32,320,503) | (32,320,485) |
| Q03 | (32,314,441) | (32,320,466) | (32,306,405) | (32,320,454) |
| Q04 | (32,313,404) | (32,318,398) | (32,315,400) | (32,317,400) |
| Q05 | (32,316,417) | (32,320,422) | (32,306,388) | (32,318,424) |
| Tổng loại-ngày | 1566 | **1588** | 1551 | **1584** |
| Tổng phần | 2.148 | 2.150 | 2.081 | 2.163 |

Stage 4 thắng 8/10 trận theo bộ ba điểm; hai trận thua là Q02 (hòa loại, kém 3 và 18 phần). Stage 3 seed `20261111` đo khi chạy cùng lúc với Stage 4, nên chỉ dùng điểm của lượt đó, không dùng thời gian.

Ngày chậm nhất của Stage 4: **21,7 giây** ở seed `20261108` và **26,2 giây** ở seed `20261111` (Q02, ngày 3). Ngày 26,2 giây nằm ngoài cửa sổ bàn giao mới (ngày sau dài 97 bước) nên dùng bước bàn giao cũ của Stage 3; chạy lại riêng ngày này mất 21,6 giây. Các ngày khác của seed `20261111` không quá 20,2 giây. 100/100 ngày trong ngân sách. [Seed 20261108](../artifacts/goal5/s4ss2-solo-seed1.json) · [Seed 20261111](../artifacts/goal5/s4ss2-solo-seed2.json)

### Hồi quy

Với mã nguồn cuối, 16 fixture V1 và 8 Mock 14/11 cho **điểm giống hệt Stage 3 ở cả 24 trận**. [V1](../artifacts/goal5/s4final-v1.json) · [Mock 14/11](../artifacts/goal5/s4final-mock.json) · [Đối chứng Stage 3](../artifacts/goal5/eval-20261114-default.json). Bộ kiểm thử: 311 đạt.

### Kết quả âm

- **Chờ tanker ở đầu ngày.** Cho xe cạn bình đứng chờ tanker rồi chạy với bình đầy cho độ phủ thấp hơn cả phương án đang giữ trên 14/14 ngày thử. Đầu ngày tanker ở xa các xe cạn bình.
- **Chỉ sửa trong ngày.** Bật riêng bước phủ cả đội làm tổng loại-ngày giảm từ 1566 xuống 1555 (chạy song song): lấy thêm loại hôm nay để lại ít nhiên liệu hơn cho ngày sau.
- **Đổi điểm kết thúc một xe ở ngày trước.** [reposition_probe.py](../experiments/goal5/reposition_probe.py) cắt các lượt lấy trùng cuối tuyến rồi cho từng xe dừng ở quán khác. Trên 6 ngày còn hụt của Q01 và Q04, chỉ Q01 ngày 1 có tiềm năng thêm một loại. Q04 ngày 4–5 và Q01 ngày 6 không đổi cận; Q01 ngày 7 và Q04 ngày 5 không còn bước dư ở ngày trước.
- **Cửa sổ bàn giao 105 bước.** Nhanh hơn ở Q02 (26,2 xuống 20,4 giây) nhưng mất một loại-ngày ở Q01 và 14 phần ở Q02 với seed `20261111`. [Cấu hình thử](../configs/archive/portfolio-stage4-single-source-w105.json)

### Còn lại

Q01 thiếu 10–11 loại-ngày và Q04 thiếu 2–3. Mốc offline tốt nhất là 312 và 320, thu được bằng tìm kiếm xuyên nhiều ngày ngoài ngân sách thi. Ở các ngày còn hụt, solver đã đạt hoặc sát cận theo thời gian của vị trí đầu ngày ([cover_diag.py](../experiments/goal5/cover_diag.py)), nên phần còn lại phụ thuộc vị trí và giao thông từ hai ngày trước.

Stage 4 chưa đo trên giao thông nhiều đội: các map Mock có nhiều nguồn cho mỗi loại nên logic mới không chạy ở đó.

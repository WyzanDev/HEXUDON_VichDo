# Giữ TC2 trước ngày ngắn trong HEXA4U + ALNS

Ngày 14/12/2026 · Thử riêng dự báo offline. Chưa sửa solver, chạy đối đầu biến thể hoặc kích hoạt Goal.

**Ưu tiên kiểm tra số đội và dự báo trước khi tăng độ rộng beam.** Trong 15 trận tập, mô phỏng tuyến đối thủ giảm 24,2% tổng sai số về bước so với dự báo của trọng tài khi cả hai biết đúng số đội. Ở hai ngày hụt TC2 đã nộp bài, cả hai trạng thái khi vào ngày ngắn đều chỉ cho phép lấy tối đa 31/32 loại. Nên thử beam ở quyết định kết thúc ngày hôm trước. Chưa có bằng chứng đây là diễn biến của `IUH.Vichdo` tại vòng quốc gia.

## Kiểm tra hai ZIP người dùng gửi

- [maps-vn-2026.zip](../../maps-vn-2026.zip) nguyên vẹn, có đúng 15 cấu hình JSON mang thời điểm 10/12/2026 theo giờ Việt Nam. Cả 15 khớp từng byte với [thư mục đã giải nén](../../maps-vn-2026/). Không có `IUH`, `Vichdo`, danh sách đội, kết quả, lệnh, frame hay traffic theo ngày. `players` là số, `agents` là ô xuất phát, `busyThreshold` và `jammedThreshold` là ngưỡng. Tên trong `spots` ở M13-G1 là địa danh. Không có lưới địa hình nào trùng 17 replay UUID của host cục bộ ngày 07/12. Không thể gán một mã M hoặc G cho đội từ các tệp này.
- [hexthi.zip](../../hexthi.zip) có 115 mục, gồm 92 tệp. Không tìm thấy `Vichdo`, kho kết quả hoặc log trận. [Công cụ đóng gói mã](../../hexthi/tools/make_zip.py#L7) loại `runs/`, `logs/` và các gói kết quả. [Lệnh pack](../../hexthi/run.sh#L142) tạo riêng `results_<máy>_<thời điểm>.zip` trên máy chạy. [Client](../../hexthi/client/hexclient.py#L1044) lưu `runs/<trận>/run-NNN/day-XX/record.json` với quan sát đầu ngày và hành động đội đang chạy client. [Kết quả](../../hexthi/client/hexclient.py#L1078) có thể cho biết điểm các đội. Nếu lấy từ đội vô địch, cần đối chiếu ID với tên đội. Vẫn cần replay BTC hoặc hành động đội mình để dựng chính xác tuyến `IUH.Vichdo`.
- [Bảng đủ 15 cấu hình và các SHA-256](traffic_check.txt#L8) ghi cả trần TC2 theo số loại có hàng nhân số ngày. Đó là trần lý thuyết. Ví dụ M20-G2 có 24 quán nhưng 18 loại, tối đa 126 loại-ngày. Mốc 18/18 của ngày 4 chỉ có 48 bước. Nên thử ngày 3→4 của map này và ngày 5→6 của M15-G3 (107→65 bước, 32 loại) với đối thủ mô phỏng khi chưa có log. Không thể suy ra ngày mất điểm chỉ từ bước ít.

| Nhóm | Số map | Số đội trong cấu hình | Giây/ngày | Số đội trọng tài tính nếu xe nhóm theo đội |
| --- | ---: | ---: | ---: | ---: |
| M13 | 4 | 4 | 30 hoặc 45 | 2 |
| M15 | 3 | 6 | 45 | 3 ở G1, 2 ở G2 và G3 |
| M19 | 4 | 8 | 45 | 3 |
| M20 | 4 | 10 | 60 | 3 |

Đã dò thêm giờ bắt đầu và dãy số bước của 15 map trong 177.171 tệp thường và 3.117 mục thuộc 27 ZIP khác. Quét riêng bốn log lớn hơn 24 MiB, gồm cả hai log HTTP của host ngày 07 và 08/12. Không thấy dấu hiệu khớp. Phép dò bỏ qua thư mục nhạy cảm, môi trường ảo, không mở tiếp ZIP lồng nhau và có thể bỏ sót log bị đổi định dạng hoặc thiếu cấu hình.

### Rủi ro khi đọc số đội

[Hàm trong PROCON_TT.zip](../../deliverables/hexudon-trongtai-20261209/hexudon-tt/HEXA_4U/hexa/host_solver.py#L109) coi `others` là danh sách xe, chia độ dài cho số xe của mình rồi làm tròn lên và cộng một. [Trọng tài](../../deliverables/hexudon-trongtai-20261209/hexudon-tt/trongtai/arbiter.py#L229) ghi đè số đội dùng để dự báo và truyền cho HEXA4U, trừ khi đặt `TT_PLAYERS`. [Client đội bạn](../../hexthi/client/hexclient.py#L673) xử lý cả danh sách xe lẫn danh sách đội có trường `agents`. Chú thích của họ gắn dạng thứ hai với máy chủ BTC. Chưa có mẫu phản hồi thật hay thiết lập máy thi để xác nhận.

[Kiểm tra với dữ liệu tạo theo từng cấu hình](traffic_check.py#L48) giả sử đủ đội, mỗi đội cùng số xe. Dạng phẳng đúng cả 15, dạng nhóm sai cả 15. Ví dụ M20-G2 có 10 đội, 5 xe mỗi đội. Khi nhận 9 nhóm, hàm tính 3 đội. Với tổng giả định 6 lượt chiếm cùng một ô đường trong hai ngày và ngưỡng 1, 2, chia 10 cho mức thông, chia 3 cho mức tắc. Đó là ví dụ giữ nguyên tổng tải. Dự báo thực tế còn thay đổi cả ước lượng tải khi số đội thay đổi.

**Chưa thể quy lỗi mất điểm cho phép đếm.** Đối chứng bổ sung `TT_grouped` giả lập riêng sai số đếm trên 15 trận tập 3–4 đội cho tổng sai số 3.001, thấp hơn 3.904 khi đếm đúng. Mô phỏng đối thủ với số đội đúng đạt 2.959, chênh 1,4% so với 3.001. Đếm sai có thể tình cờ bù sai số ước lượng. Không nên chỉnh số đội làm tham số tối ưu. Cần ghi nguồn đếm, hình dạng `others`, số đội thực từ trạng thái trận và kiểm dự báo khi dùng đúng mẫu dữ liệu. Không áp kết luận này cho mọi nhánh ALNS.

## Bằng chứng từ replay

Đã đọc 15 replay PvP cục bộ có `huy` trong [kho replay](../../external/host_20261207/hexudon_host_20261207/storage/replays/). Hai ngày có nộp bài bị thiếu loại. Tách riêng `b5ffaedc`, chỉ số ngày 7, không có bài của `huy`. Không dùng ngày đó để chẩn đoán tìm đường. Trần trên bản đồ của hai trận dưới là 32 loại và 320 loại-ngày. Cả hai thiếu 0 ở TC1 và 1 ở TC2. Điểm dưới đây do host ghi theo thứ tự TC1 → TC2 → TC3.

| Replay và ngày, đếm từ 1 | Số bước hôm trước → hôm đó | Vị trí đầu ngày của bốn xe tuần tra | Kết quả của `huy` | Đối chiếu cùng traffic |
| --- | --- | --- | --- | --- |
| [20f201dd](../../external/host_20261207/hexudon_host_20261207/storage/replays/20f201dd-d842-4bd6-86da-2d2178552104.json) · ngày 7 | 242 → 69 | 864, 864, 864, 190 | 31/32, thiếu loại 28 ở ô 174. Cả trận (32, 319, 794) | `ban` đạt (32, 320, 791). Hơn 3 phần ăn vẫn thua 1 loại-ngày. |
| [4f0b2eee](../../external/host_20261207/hexudon_host_20261207/storage/replays/4f0b2eee-0be7-4194-aaff-c9141ff8dde5.json) · ngày 3 | 255 → 89 | 883, 883, 883, 883 | 31/32, thiếu loại 20 ở ô 959. Cả trận (32, 319, 857) | `vu` có hai xe ở 883, hai ở 959, đạt 32 hôm đó và (32, 320, 875) cả trận. |

Cả hai dùng bốn đội, 45 giây/ngày theo map, một tanker ở chỉ số 0 và bốn xe tuần tra của `huy`. Xe bắt đầu ngày 7 còn 98, 98, 75, 85 đơn vị xăng, trần 121. Ngày 3 cả bốn đầy 64. [Đối chứng 427ceecc](../../external/host_20261207/hexudon_host_20261207/storage/replays/427ceecc-0e6e-4fbe-a718-c9842c3425d5.json) cùng cấu hình bản đồ với `4f0b2eee` ngoài số đội (3 thay vì 4). Bốn xe `huy` xuất phát cùng ô 384 ngày 3 vẫn lấy đủ 32. Vì vậy không nên cấm xe tụ một ô. Phải xét ô nào, tuyến nào còn đủ bước và đường nào sẽ chậm. Không chuyển kết quả một đội sang đội khác nếu chưa tạo được cách kết thúc ngày trước hợp lệ.

### Vì sao có thể kết luận trần 31 ở hai trạng thái này

[Phép kiểm theo thời gian](coverage.py) dùng quy tắc di chuyển và lưới của [host đi kèm](../../deliverables/hexudon-trongtai-20261209/host/hexudon_host_20261207/src/core/simulator.py). Đã phát lại và so khớp từng frame cùng sự kiện thu phần của cả bốn đội ở hai ngày, gồm các phương án thật đạt 31 và 32. [Kết quả và dấu vân tay bộ mô phỏng](coverage.txt).

1. Mỗi loại có đúng một quán còn hàng. Cố định đầu ngày và đường thực tế. Cho xe vô hạn xăng, bỏ các cuộc hẹn với tanker và cho kết thúc ở bất kỳ ô nào. Tính đường ngắn nhất có hướng bằng Dijkstra, tính phí ở ô xuất phát của mỗi bước.
2. Với mỗi vị trí xuất phát, quy hoạch động lưu thời gian sớm nhất theo tập quán đã ghé và quán cuối. Nối thêm quán nếu còn đủ bước. Mọi lộ trình thật thỏa giới hạn đều có thứ tự ghé quán mà đường ngắn nhất giữa các lần ghé không tốn nhiều thời gian hơn. Khi chỉ cần phủ tập quán, có thể thay tập con bằng tập lớn hơn khả thi của cùng xe.
3. Cấp miễn phí các quán tại điểm xuất phát. Ở `20f201dd` còn 30 quán phải xét, có 4.292 tập tối đại từ 190 và 1.611 từ 864. Ở `4f0b2eee`, để giảm bộ nhớ, cấp miễn phí thêm 850, 718, 720, 757, còn 27 quán và 4.357 tập tối đại từ 883. Việc cấp thêm chỉ khiến bài toán dễ hơn.
4. Chọn một quán còn thiếu ít tuyến đi qua nhất, duyệt mọi xe và mọi tập tối đại có quán đó, rồi lặp lại cho các xe còn lại. Không tổ hợp bốn xe nào phủ nổi cả tập bắt buộc ở mỗi trận. Bỏ riêng quán thiếu thì phép kiểm trả về có. Cả hai lần kiểm chính hoàn tất, không cắt theo thời gian. Vì đã có replay hợp lệ đạt 31, trần chính xác là 31. Trần chỉ áp dụng cho trạng thái đầu ngày đã xét.

**Đối chứng traffic.** Khi giả sử mọi đường đều thông, giữ thứ tự thu phần đã ghi rồi chèn quán thiếu vào tuyến xe thứ tư thì tuyến đó cần 65/69 và 85/89 bước. Trên đường thật tương ứng cần ít nhất 77/69 và 115/89. Các xe khác đều đủ thời gian theo thứ tự cũ khi đường thông. Đây là kết quả bỏ xăng, chưa có lịch tanker hợp lệ cho giả định đường thông. Chưa xác định đội mình có thể tạo traffic đó hay không.

## Dự báo đã có, chất lượng cần đo bằng quyết định

Đã so từng byte 5 tệp nguồn chính giữa [gói thi](../../deliverables/PROCON_TT.zip) và thư mục giải nén, xem [dấu vân tay](probe.txt). SHA-256 của ZIP là `f459ecf223bf5cb796b9866af02b73f4bc39607263f19560a3ca12c74ed5895f`. Không có dấu vân tay bản thực chạy quốc gia trong các bằng chứng này.

- [Trọng tài](../../deliverables/hexudon-trongtai-20261209/hexudon-tt/trongtai/arbiter.py#L276) ở chế độ `duo` nhận tối đa một phương án hôm nay mỗi solver. Replay hôm nay dùng traffic thật. Ngày sau dùng một kịch bản chung của đối thủ, cộng lại phần chiếm đường riêng cho từng phương án. Cả hai solver lập tiếp từ từng trạng thái, lấy kết quả tiếp tốt hơn. Ngân sách tìm tiếp danh định trong khoảng 1–2,5 giây, còn phụ thuộc thời gian thực còn lại. Xếp theo số loại toàn trận đã biết cộng hai ngày xét hợp, tổng loại hai ngày, tổng phần hai ngày, rồi mới đến điểm riêng hôm nay. Nếu một nhánh mất toàn bộ kết quả ngày sau, giá trị mặc định của ngày đó bằng 0. Đây là rủi ro cần kiểm log. Chưa thấy bằng chứng nó gây mất điểm ở hai replay.
- [Dự báo HEXA4U](../../deliverables/hexudon-trongtai-20261209/hexudon-tt/HEXA_4U/hexa/traffic.py#L56) suy tải đối thủ từ mức đường trừ tải nhà, đặt tải ước tính bằng 0 khi đường thông và chia đôi phần dư giữa hai ngày. Dự báo giữ 55% tại ô cũ, phân tán phần còn lại gần đó và thêm nhiễu khi tổng tải thấp. Chưa dùng vị trí xe đối thủ trong hàm này. [ALNS M2](../../deliverables/hexudon-trongtai-20261209/hexudon-tt/solution/src/solve.cpp#L412) cũng có công thức dùng cận dưới của tải đối thủ. Có hàm trong mã chưa xác nhận nó chạy ở mọi ngày.
- [HEXA4U](../../deliverables/hexudon-trongtai-20261209/hexudon-tt/HEXA_4U/hexa4u/core/hexa4u.cpp#L2546) đã dùng `beamInit` rộng 8–63, phân 2–4 nhánh, mặc định nhắm tối đa 15% thời gian còn lại và trần 1,5 giây cho khởi tạo mỗi lần tìm cửa sổ. Trạng thái beam chưa mang đầy đủ xăng và lịch tanker. Lời giải được mô phỏng rồi cải thiện bằng ALNS. Còn có bước thử tiếp ngày sau trong HEXA4U. [Lịch sử](../../procon2026-hexa/docs/solver-research-history.md#L41) ghi nhận nhìn thêm đến ngày thứ ba cho kết quả chung trong nhiễu và có map giảm điểm.
- Hai lượt chạy [102602](../../deliverables/hexudon-trongtai-20261209/host/tt_runs/20261209_102602/KET_QUA.md) và [104014](../../deliverables/hexudon-trongtai-20261209/host/tt_runs/20261209_104014/KET_QUA.md) dùng LV31 rút gọn. Cả ba chế độ đều đạt 96/96, trọng tài chọn ALNS cả ba ngày mỗi lượt. Chúng không phân biệt được hướng nào chống mất TC2.

### Sai số dựng lại trên 15 trận

[Phép đo](probe.py) giữ kế hoạch `huy` đã ghi vào ngày chỉ số d, dự báo d+1 bằng seed `1000+d`. Đánh giá trên 18.583 lần xe rời ô đường ngày sau có nộp bài, gồm cả tanker. Có 2.726 lần đường thật ở mức bận hoặc tắc. Không đếm lặp mỗi bước chờ của cùng lần di chuyển. Dữ liệu bị thiên lệch vì các tuyến thật được chọn khi đã biết đường hôm đó. Bảng không đo điểm bị mất và không đại diện cho mọi tuyến có thể đi.

| Phương pháp | Sai mức | Đánh giá quá thoáng | Đánh giá quá tắc | Tổng sai số tuyệt đối về bước |
| --- | ---: | ---: | ---: | ---: |
| Giữ mức đường hôm nay | 4.510 | 982 | 3.528 | 7.414 |
| Trọng tài hiện tại, dựng lại | 3.279 | 1.023 | 2.256 | 3.904 |
| Cùng dự báo, đếm theo host cục bộ | 3.276 | 1.022 | 2.254 | 3.900 |
| Chỉ tính tải đội nhà theo host | 2.376 | 2.376 | 0 | 3.267 |

[Game.server_stays](../../deliverables/hexudon-trongtai-20261209/hexudon-tt/HEXA_4U/hexa/game.py#L84) tính vị trí sau bước, bỏ bước đầu. Host cục bộ tính trước bước. Khi biết đường đi mọi đội, cách của host tái tạo đúng toàn bộ 30.290 trạng thái ô đường qua 108 lần chuyển ngày. Cách của HEXA4U lệch 11. Sửa riêng cách đếm chỉ giảm 3 lỗi dự báo trên các lần rời ô. Cần xác nhận cách BTC đếm từ replay chính thức trước khi sửa. Bỏ hẳn tải đối thủ tuy giảm số lỗi nhưng bỏ sót nhiều lần chậm hơn.

| Trạng thái | Trên tuyến thật | Hệ quả khi chỉ xét thời gian |
| --- | --- | --- |
| `20f201dd` | Sai 42/67, trong đó 38 quá tắc và 4 quá thoáng | Ngay với dự báo cũng loại được khả năng đủ 32 từ các điểm xuất phát đã ghi. Cần có phương án kết thúc khác để chọn. |
| `4f0b2eee` | Sai 14/101, cả 14 quá thoáng | Với dự báo, tìm được bốn tuyến phủ 32 theo thời gian, cần 88, 85, 88, 83 bước. Cùng thứ tự quán trên traffic thật cần tối thiểu 103, 100, 93, 90 bước, đều vượt 89. |

Các tuyến dự báo này là ví dụ do phép kiểm tạo, chưa xét xăng. Chưa biết bản trọng tài thực chạy có chọn hay nhìn thấy chúng hay không. Sai số ít vẫn có thể đổi kết luận về khả năng phủ. Điểm cần đo là tần suất lựa chọn làm hụt TC2 khi ứng viên khác lấy đủ.

## Mô phỏng đối thủ có cải thiện dự báo không?

[Mã đội bạn](../../hexthi/solver/opp_model.py#L32) dùng vị trí, vai trò xe đối thủ đầu ngày, giả sử đầy xăng và mô phỏng ngắn bằng HEXA4U và M3. Nếu hai họ solver đều cho kết quả, mỗi họ góp một nửa. Đội giữ nguyên dãy vị trí được xem là đứng yên. Lấy 95% tải dự đoán hôm nay, điều chỉnh tải hôm qua để khớp khoảng tải hai ngày có thể tạo ra mức đường quan sát được sau khi trừ tải nhà. [Điều kiện chạy](../../hexthi/solver/duo2_host.py#L294) gồm đủ quan sát, còn ít nhất 12 giây trước phần chấm, không phải ngày cuối và tối đa 14 đối thủ di động. Có cơ chế dùng lại dự báo cũ nếu sai số tích lũy quá cao. Đây là khả năng của mã nguồn, chưa có log xác nhận tính năng chạy ở trận cụ thể.

[Năm tệp lõi](traffic_check.txt#L2) kể cả binary HEXA4U giống từng byte giữa hai gói. [Phần điều phối](../../hexthi/solver/duo2_host.py#L514) dùng dự báo khi tạo phương án HEXA4U hôm nay và chấm ngày mai, có thể chạy 4 phương án HEXA4U tại chỗ, thêm tối đa 3 từ máy khác và một M3. [Bộ lọc](../../hexthi/solver/duo2_host.py#L600) gộp theo vị trí, xăng, loại và số phần. Hai tuyến trùng các thuộc tính này vẫn có thể để lại tải khác nhau trên một ô sát ngưỡng. Đây là lý do nên giữ thêm thông tin chiếm đường trong beam.

### Phép thử nhỏ đã chạy

[Chương trình đối chiếu](traffic_check.py) sử dụng **15 trận tập của host cục bộ**, hoàn toàn tách khỏi **15 cấu hình của ZIP mới**. Có 9 trận 4 đội và 6 trận 3 đội. Cố định lệnh đã nộp của `huy`, lịch sử, đường và cách tính lượt chiếm của HEXA4U. So TT với H, một phiên bản rút gọn tự dựng dùng binary của gói mình. Không thực thi mã trong ZIP đội bạn.

- H chạy một lượt HEXA4U mỗi đối thủ từ vị trí và vai trò sáng hôm đó, tuần tra đầy xăng, bỏ lịch sử solver, cửa sổ một ngày, một luồng, 0,2 giây mỗi lượt. Seed là `100*(1+d)+10*i` với ngày và chỉ số đội gốc đếm từ 0. Tổng 276 lượt, tối đa 4 chạy đồng thời, ngân sách tìm kiếm cộng dồn 55,2 giây. Giữ hệ số 0,95 và phép khớp tải hai ngày, bỏ M3, nhận diện đội đứng yên và tự chuyển dự báo.
- Đã lưu [276 kế hoạch](projections.jsonl), kiểm hash đầu vào, phát lại từng phương án với giả định xăng và so từng frame của đội nhà trong 108 ngày làm đầu vào với host. Dữ liệu ngày sau chỉ để đo. Các tuyến thật có thể đã tránh đường tắc. Chưa đo được lợi ích trên các tuyến mà solver sẽ chọn khi đổi dự báo.

| Kết quả trên 108 lần chuyển ngày | TT đúng số đội | H đúng số đội | TT giả lập nhận dạng nhóm |
| --- | ---: | ---: | ---: |
| Sai mức trên 30.290 ô đường theo ngày | 4.293 | 2.483 | 3.448 |
| Sai mức trên 18.583 lần rời ô | 3.279 | 2.227 | 2.576 |
| Trong đó dự báo quá thoáng | 1.023 | 407 | 834 |
| Tổng sai số tuyệt đối về bước trên các lần rời ô | 3.904 | 2.959 | 3.001 |

**Đạt mốc sàng lọc dự báo**, giảm ít nhất 10% tổng sai số bước so với TT đúng số đội và không tăng số lần quá thoáng. H giảm 24,2% và giảm 60,2% số lần quá thoáng. Có 12/15 trận cải thiện. Ba trận kém đi là `4f0b2eee`, `74731af6`, `be595947`. Chưa đủ bằng chứng để kết luận tăng TC2, đáp ứng hạn thi hay thắng đối đầu.

- Ngày 7 của `20f201dd`, sai số bước 45 → 13. Cả hai dự báo đều phát hiện không đủ thời gian lấy 32 ở vị trí đã ghi.
- Ngày 3 của `4f0b2eee`, sai số bước **tăng** 16 → 19, nhưng dự báo quá thoáng giảm 14 → 1. Bốn tuyến ví dụ cần 88, 85, 88, 83 bước theo TT, cần 107, 93, 92, 95 theo H và 103, 100, 93, 90 trên đường thật. Phép kiểm phủ nới lỏng dưới H cũng loại được khả năng đủ 32 trong 89 bước. Phát hiện rủi ro chỉ có ích nếu còn phương án khác để chọn từ hôm trước.

## Ba giả thuyết theo thứ tự ưu tiên

| Ưu tiên và độ chắc chắn | Bằng chứng và cơ chế cần kiểm | Thay đổi tối thiểu, đối chứng và điều kiện dừng |
| --- | --- | --- |
| 1. Mô phỏng đối thủ cho phần chấm ngày mai. Đã đo sai số, chưa đo điểm | Khi số đội đúng, H phát hiện một trạng thái không còn đủ 32 mà TT bỏ qua. Cần biết lúc đó có đủ phương án và trọng tài có đổi lựa chọn hay không. | Xác thực định dạng và số đội, rồi chỉ thay tải đối thủ ở [arbiter.py](../../deliverables/hexudon-trongtai-20261209/hexudon-tt/trongtai/arbiter.py#L342) trong bản thí nghiệm. Chấm cùng kho tuyến dưới TT và H, không thay bộ sinh. Không dùng thông tin tương lai để chọn. Dừng nếu sai số giảm nhưng không cứu TC2 hoặc phân nhỏ thời gian làm mất lời giải. Sàng lọc trong 30 phút theo đề cương dưới. |
| 2. Beam giữ nhiều trạng thái cuối ngày dài. Chắc về giới hạn hai trạng thái, chưa rõ khả năng tạo trạng thái tốt hơn trong hạn | Cả hai ngày đã bị khóa ở 31. Trọng tài chỉ thấy tối đa hai ứng viên. Hai tuyến có thể để xe ở cùng cụm nhưng tạo tải khác nhau. | Giữ phương án gốc và tối đa 3 phương án cùng TC1, TC2 hôm nay, khác vị trí, xăng, lịch tanker hoặc tải trên đường sát ngưỡng. So với giữ cùng số ứng viên chỉ theo điểm hôm nay. Dùng cùng dự báo và ngân sách. Nếu biết tải đối thủ vẫn không cứu 1 TC2, dừng tăng độ rộng và xem lại cách sinh tuyến. Dự kiến thêm một vòng 15–30 phút. |
| 3. Bảo vệ quyết định khi chấm ngày mai không đủ dữ liệu. Rủi ro có trong mã, chưa thấy tần suất thực | Một ứng viên có thể bị tính 0 ngày sau khi mất phản hồi. Khi hòa tổng loại hai ngày, số phần có thể lấn át một loại chắc chắn hôm nay. | Ghi đủ trạng thái lỗi cho mỗi solver. Khi thiếu cả hai lời giải tiếp của riêng một bên, so cả hai trên hôm nay. Khi hòa TC1 và tổng TC2 dự báo, thử ưu tiên TC2 chắc chắn hôm nay trước TC3. Tách từng quy tắc. So với cách chấm gốc trên log, chi phí dưới một phút nếu đủ log. Dừng nếu không có ngày đổi lựa chọn hoặc đánh mất lợi thế TC1/TC2 thực tế. |

**Cơ sở phương pháp.** [A Hybrid Heuristic for the Team Orienteering Problem, mục III.A và thuật toán 1](https://zenodo.org/records/1094771/files/9999294.pdf#page=3) kết hợp duy trì nhiều tuyến đang xây với tối ưu cục bộ 3-opt. Bài báo khảo sát độ rộng ở mục IV. Phần chuyển sang đây là giữ nhiều hướng tìm kiếm, sau đó sửa cục bộ. HEXUDON cần mô phỏng xăng, tanker và đường thay đổi, nên độ rộng và mức tăng trong bài không áp dụng trực tiếp. [Bent và Van Hentenryck, IJCAI 2003, tóm tắt và mục 1](https://ijcai.org/proceedings/2003/0198.pdf) xét nhiều kịch bản nhu cầu tương lai dưới các quyết định đã chốt. Ở đây biến chưa biết là tải đối thủ. Dùng cùng kịch bản cho các phương án giúp so công bằng, nhưng chi phí lập tiếp tăng theo số phương án nhân số kịch bản. Chỉ nên mô phỏng sâu các ứng viên đã qua sàng lọc nhanh.

[Bằng chứng trước của dự án](../../docs/history/RESEARCH_COVERAGE_PRIORITY.md#L37) cho thấy ở Practice Q01, thay đường tanker ngày 6 tránh ô 431 rồi lập lại ngày 7 giúp thêm 1 TC2, đạt (32, 312, 393) cả trận. Ở Takamatsu vòng 1, ghép kho tuyến, lập lịch tanker và beam rộng 30 trong ngân sách nghiên cứu 200 giây đưa (10, 41, 55) lên (10, 46, 60). Đây là kết quả tổ hợp offline, chưa cô lập riêng beam hoặc xác nhận chạy kịp bản thi.

## Goal nháp cho hướng 1, chưa kích hoạt

**Mục tiêu.** Xác định H thay TT trong phần chấm ngày kế tiếp có giúp chọn phương án cứu được ít nhất 1 loại-ngày từ cùng đầu ngày dài, không mất TC1 hay TC2 ở các ca kiểm tra. Trả kết luận có lợi, bị bác bỏ, chưa đủ bằng chứng hoặc bị chặn. Đây là sàng lọc trên hai ngày, chưa phải quyết định đưa vào bản thi.

- **Phạm vi.** Chỉ thêm công cụ thí nghiệm và bản sao phần chấm trong `experiments/tc2-handoff/` cùng kết quả trong một thư mục chạy mới. Giữ nguyên ZIP, đầu vào lịch sử, cấu hình thi và bộ mô phỏng. Ghi hash bản sao, cấu hình, lệnh và thời gian. Đối chứng sản phẩm là `solver.txt` → `trongtai/arbiter.sh` chế độ `duo`, chọn vai trò theo replay. [Hướng dẫn vận hành](../../deliverables/hexudon-trongtai-20261209/HUONG_DAN_TRONG_TAI.md) giả định hai máy. Không suy thời gian thi từ chạy tuần tự.
- **Dữ liệu.** Dùng chỉ số từ 0. Sàng lọc `20f201dd` ngày 5→6 và `4f0b2eee` ngày 1→2. Kiểm tra độ bền trên `427ceecc` ngày 1→2 và `03ac8035` ngày 8→9. Đây đều là dữ liệu đã biết. Giữ nguyên lịch sử đến đầu ngày dài, vai trò, số đội thật, xăng và thời lượng từng map. Xác thực số đội trên cả hai dạng đầu vào và đối chiếu replay gốc trước khi so. Không giả định seed của đội dự thi. Cố định seed thí nghiệm 1, TT dùng `1000+d`, H dùng dự báo đã lưu, một luồng mỗi tiến trình tìm tiếp. Lặp lại riêng quyết định làm đổi điểm để phát hiện nhiễu thời gian.
- **Thiết kế.** Mỗi cửa sổ lấy kế hoạch đã ghi và tối đa ba cách kết thúc hợp lệ, cắt hoặc đổi đoạn cuối sau khi đủ loại. Mô phỏng cả đội, kể cả tanker. Chốt kho trước khi xem đường thật ngày sau. Ghi độ đa dạng, giữ mọi trường hợp chỉ có một ứng viên trong báo cáo. Không gán các phương án tự tạo cho solver cũ. Dùng cùng kho để chấm A theo TT và B theo H. Không dùng dự báo H để tạo tuyến trong phép so này.
- **Tách nguyên nhân.** Với từng phương án tính lại tải nhà, giữ lượt chiếm của đối thủ trong replay và tính lại trạng thái đường theo host. Luôn lập lại từ đầu ngày ngắn với traffic sau khi tính lại. Kết quả dùng tải đối thủ thật chỉ chấm hậu kiểm để biết có ứng viên đủ loại hay không. Các đối thủ ghi sẵn không phản ứng với phương án của ta. Nếu kho không có ứng viên tốt, chuyển sang hướng 2. Nếu có mà chọn hụt, xem bất đồng dự báo và lỗi nhánh trước khi tăng beam.
- **Ngân sách.** Tối đa 30 phút, gồm viết công cụ, xác nhận và báo cáo. Bốn cửa sổ × 4 ứng viên × 3 loại đường (TT, H, hậu kiểm) × 2 solver tiếp = 96 lượt, mỗi lượt tối đa 2,5 giây tìm kiếm. Cho lặp tối đa 16 lượt quyết định sát nhau, tổng tối đa 112 lượt kể cả lỗi, 280 giây tìm kiếm tuần tự trước chi phí khởi động. Dành ít nhất 8 phút cuối cho xác nhận và báo cáo. Dừng nếu không đủ thời gian, không có ứng viên khác nhau, hoặc đã phân biệt được nguyên nhân. Sau ba vòng nhỏ không tiến triển trên cùng vấn đề, thực hiện quy trình cố vấn của dự án trước vòng tiếp.
- **Giữ hay loại.** Chỉ giữ để thử tiếp nếu B thực sự chọn được ít nhất một lần +1 TC2 so với A, không giảm TC1 hoặc TC2 ở bất cứ ca nào, không giảm TC3 khi hai tiêu chí đầu hòa, không lỗi replay hay quá hạn và kết quả quyết định lặp lại. Báo cả điểm và khoảng hụt từng ca, từng ngày. Nếu thiếu ứng viên hoặc thiếu xác nhận, ghi chưa đủ bằng chứng. Nếu có so sánh hợp lệ đủ dữ liệu mà không đạt tiêu chí thì loại biến thể.
- **Trước triển khai.** Phải so thêm với `duo` nguyên bản ở cùng ngân sách, chạy trọn trận, tính lại vị trí, xăng, giao thông và bộ điểm chính thức từng map. Đo solo từ lúc lập kế hoạch đến hết xác thực theo hạn thật của client, giữ phương án ALNS nộp sớm. Với 4 map × 2 bản × 10 ngày × 45 giây, riêng ngân sách ngày tương đương khoảng 60 phút trên hai máy nếu dùng hết, chưa kể chọn xe, kiểm tra và lặp. Phần này nằm ngoài vòng sàng lọc. Không tự áp dụng vào bản thi.

## Tái hiện và giới hạn

Từ thư mục gốc, Python 3.14.4, chạy với assert bật.

```bash
.venv/bin/python -B reports/tc2-20261214/probe.py | cmp - reports/tc2-20261214/probe.txt
.venv/bin/python -B reports/tc2-20261214/coverage.py | cmp - reports/tc2-20261214/coverage.txt
.venv/bin/python -B reports/tc2-20261214/traffic_check.py | cmp - reports/tc2-20261214/traffic_check.txt
.venv/bin/python -m pytest -q
```

Ba lệnh đầu đọc replay và các kế hoạch cố định, không chạy lại tìm kiếm. Để lấy mẫu mới, sao chép các tệp Python sang một thư mục trống và chạy bản sao traffic_check.py với `--generate` từ thư mục gốc. Lệnh này chỉ tạo tệp mới. Tìm kiếm giới hạn thời gian có thể đổi tuyến dù cùng seed. Bộ test dự án đạt 321, bỏ qua 3. Các lần thăm dò ban đầu chạm giới hạn bộ nhớ tự đặt ở bài toán đường thông và tập đầy đủ của ngày 89 bước. Đã đổi sang chèn tuyến khi đường thông và dùng tập con bắt buộc ở ngày 89 bước. Không suy bất khả thi từ lần thử chạm giới hạn. Các lần chạy này không xác nhận deadline hay thứ hạng thi. Phân tích có hỗ trợ rà kho replay bằng Terra Low và rà lịch sử beam bằng Sol High. Không có đủ dữ liệu so hạn mức sử dụng hay thời gian toàn phiên.

**Để kiểm tra trận quốc gia**, cần replay có map, số đội, kế hoạch hoặc frame, traffic và tên đội. Nếu có thêm `trongtai/state/arbiter.jsonl` và hai phương án từng ngày thì phân biệt được trọng tài chọn sai với cả hai solver đều thiếu phương án tốt. Bản log mặc định chỉ ghi điểm tóm tắt và lựa chọn, không chứa đủ hành động của phương án bị loại. Không cần token hay khóa máy.

**Lựa chọn tiếp theo.** Ưu tiên kiểm tra replay quốc gia nếu có. Với dữ liệu hiện tại, nên thử hướng 1 trước. Nếu không có ứng viên tốt để chọn, thử hướng 2. Nếu mất phản hồi hoặc lựa chọn sai do thiếu kết quả, thử hướng 3.

# HEXUDON ở Nhật: luật, thể thức, số đội và so với luật Việt Nam

Tra ngày 18/12/2026. Nguồn chính là ba tài liệu chính thức của 第37回高専プロコン (Takamatsu, 10–11/10/2026): 募集要項, 本選実施要項, フォーマット. Luật Việt Nam lấy từ [đề Procon Việt Nam 2026](../../docs/reference/2026_Procon_Problem%20VI.pdf) và cấu hình BTC ([config.json](../../docs/reference/config.json)).

## 1. Vòng "tại Nhật Bản" là vòng nào

- **Đã xác minh:**
  - IUH.Brainiac vô địch Procon Việt Nam 2026 và *có cơ hội* đại diện Việt Nam dự **vòng chung kết quốc tế NAPROCK PROCON tại Nhật năm 2027**. Bài báo nói đội sẽ chuẩn bị cho chủ đề HEXUDON ([giaoduc.net.vn, 13/12/2026](https://giaoduc.net.vn/vo-dich-procon-viet-nam-2026-sinh-vien-iuh-huong-den-dau-truong-nhat-ban-nam-2027-post264669.gd)).
  - Từ năm 2026, NAPROCK quốc tế được tổ chức chung với vòng chung kết 高専プロコン. Đội nước ngoài thi cùng bảng với đội Nhật. Năm 2026 có 56 đội Nhật và 3 đội nước ngoài trong phần thi đấu (競技部門): 2 đội Mông Cổ và 1 đội ĐHQG Hà Nội.
  - 第38回 (2027) do **Kurume KOSEN** (Fukuoka) chủ trì, dự kiến tại Kurume City Plaza ([本選実施要項 37, mục 1.1](https://www.procon.gr.jp/uploads/download/BfY2yxbAVAA); [kết quả tìm kiếm](https://www.procon.gr.jp/)).
- **Chưa có:**
  - Ngày thi 2027 và **trò chơi của 競技部門 2027**. Ban tổ chức thường công bố vào khoảng tháng 4.
  - Năm 2026 họ chỉ công bố tên chủ đề trong 募集要項, sau đó tháng 5 mới ra định dạng dữ liệu và tháng 7 mới ra phần mềm trả lời.
- **Rủi ro lớn nhất:** 高専プロコン thường đổi trò chơi mỗi năm; năm 2025 là trò xoay ô "縁結び". Tôi chưa tìm thấy nguồn nói vòng Nhật 2027 vẫn dùng HEXUDON. Tôi cũng không tìm được trò chơi mà NAPROCK Hà Nội (3/2026) đã dùng, nên chưa suy ra được quy luật dùng lại trò cũ. Luật bên dưới là của HEXUDON bản 2026, chỉ đúng nếu năm 2027 vẫn dùng HEXUDON.

## 2. Luật trò chơi: đề giống nhau, cách server xử lý khác (cập nhật 18/12)

Đề tiếng Việt là bản dịch sát đề Nhật. Đối chiếu từng mục trong đề (xem mục 2b cho phần Q&A Nhật làm rõ thêm):

| Mục | Nhật (37回) | Việt Nam 2026 |
|---|---|---|
| Số ngày mỗi trận | 4–10 | 4–10 |
| Bản đồ | Lục giác, mỗi chiều 8–32 ô | Giống |
| Địa hình | Đồng bằng 2 bước, nhiên liệu 1; núi 3 bước, nhiên liệu 2; đường 1/2/4 bước tùy trạng thái, nhiên liệu 2; ao không đi được | Giống |
| Giao thông | Số bước dừng trên đường của 2 ngày trước, cộng mọi đội rồi chia số đội, so với busy/jammed threshold | Giống |
| Tồn kho quán | 1 đến số xe của đội; riêng từng đội; nạp đầy mỗi ngày | Giống |
| Số xe | 3–8; chọn vai trò một lần trước trận | Giống |
| Tiếp xăng | Ở chung ô ≥ 1 bước là được đổ đầy; xe tiếp xăng không giới hạn, không tốn xăng | Giống |
| Xếp hạng | TC1 số loại cả trận → TC2 tổng số loại theo ngày → TC3 số phần → tổng thời gian phản hồi → bốc thăm | Giống |
| Định dạng JSON | `startsAt, daySeconds, daySteps, map, spots, agents, fuelLimits, players, busyThreshold, jammedThreshold`; mỗi ngày có `endsAt, day, agents, others, traffics` | Giống, BTC thêm `agent_selection_time_limit` |
| Nộp chọn vai trò sai hoặc trễ | **Mọi xe thành xe tuần tra** | Đề VN không ghi, nhưng thực tế đã xảy ra như vậy ở match 7 game 1 |
| Kế hoạch ngày sai | Cả đội bị loại kế hoạch, **mọi xe đứng chờ cả ngày** | Đề VN không ghi rõ |

## 2b. Q&A chính thức của Nhật làm rõ thêm: hai luật khác với công cụ của mình

Nguồn là Q&A その1–その3 và tài liệu bổ sung Q6 có ví dụ từng bước ([bản lưu](../../docs/reference/kosen37-takamatsu/)). Việt Nam không công bố Q&A tương đương. Đề Việt Nam dịch đúng câu chữ, nên chỗ mơ hồ vẫn còn nguyên.

Trong một bước, Nhật xử lý theo thứ tự (Q6): **trừ xăng → di chuyển → nhặt udon → tiếp xăng → đếm giao thông**. Bước 0 chỉ nhận lệnh; bước cuối chỉ cập nhật trạng thái.

Tôi chạy đúng ví dụ chính thức của Q6 (7 xe tuần tra, 1 xe tiếp xăng, 6 bước) qua simulator host BTC: [script](../../experiments/luat-nhat-ban-20261218/q6_check.py).

| # | Luật | Nhật (Q&A chính thức) | Công cụ của mình | Kết quả với ví dụ Q6 |
|---|---|---|---|---|
| 1 | **Kiểm tra xăng** | Kiểm ở **lúc trừ xăng, khi tới nơi**. Xe được *bắt đầu* đi khi còn thiếu xăng, miễn là xe tiếp xăng tới nạp vào ô xuất phát trước khi nước đi xong (Q6, xe A: còn 1 xăng, đi ô đường tốn 2, được nạp ở bước 2, trừ ở bước 3) | Host BTC, `day.py` của HEXA và `hexudon/core/simulator.py` đều kiểm **lúc bắt đầu nước đi** | **Host từ chối ví dụ chính thức** (`insufficient_fuel`, xe A, bước 2) |
| 2 | **Đếm giao thông** | Đếm vị trí **sau mỗi bước 1..N**, gồm bước cuối, không đếm bước 0; mọi xe kể cả xe tiếp xăng; xe đang đi tính ở ô xuất phát (Q27) | Host BTC và `hexudon`: vị trí **đầu bước 0..N−1**. HEXA (`Game.server_stays`, trọng tài và HEXA4U dùng): **sau bước 2..N** (bỏ bước 1). Ghi chú HEXA nói cách này khớp replay server Việt Nam | Nhật: ô 0 = 12, ô 1 = 17. Host: 14, 14. HEXA: 9, 16 |
| 3 | Trừ xăng | Khi tới nơi, theo địa hình ô xuất phát (Q25, Q10) | Giống (host chế độ `server`, HEXA, `hexudon`) | Khớp |
| 4 | Tiếp xăng | Ở cùng ô vào lúc tiếp xăng của bước, sau khi di chuyển; tới nơi cùng bước là được nạp ngay; xe tuần tra đi kèm xe tiếp xăng luôn đầy; nếu cả hai cùng đi thì xét vị trí sau khi đi (Q22, Q48) | Giống | Khớp |
| 5 | Nhặt udon | Theo **có mặt** sau mỗi bước, gồm đứng sẵn trên quán từ đầu ngày (nhặt ở bước 1, Q7, Q8, Q17); nhiều xe tới cùng lúc thì xe có chỉ số nhỏ được trước (Q26) | Giống (host chế độ `server`) | Khớp. Chế độ `cli` của host **không khớp**: nhặt khi tới nơi, trừ xăng lúc bắt đầu |
| 6 | Không nộp hoặc nộp sai | Không chọn vai trò thì **mọi xe là xe tuần tra** (Q53). Không có kế hoạch hợp lệ thì **mọi xe đứng chờ cả ngày** (Q55) | BTC Việt Nam: tình huống đầu đã xảy ra ở match 7 | — |
| 7 | Thời gian phản hồi (TC4) | Tổng thời gian tới lần nộp hợp lệ cuối mỗi ngày (Q56); đơn vị giây (Q32) | Giống | — |

Khi tôi sửa riêng luật 1 trong một bản sao host (chuyển kiểm xăng sang lúc tới nơi), chế độ `server` khớp **đúng** đáp án Nhật về vị trí, xăng và udon của cả 7 xe. Như vậy chỉ còn hai điểm khác: **thời điểm kiểm xăng** và **cách đếm giao thông**.

**Hệ quả:**

- **Xăng (luật 1):** luật Nhật *rộng hơn*. Mọi kế hoạch hợp lệ theo công cụ của mình cũng hợp lệ ở Nhật, nên không có nguy cơ bị từ chối.
  - Mình bỏ lỡ một loại nước đi: xe tuần tra cạn xăng xuất phát trước, xe tiếp xăng tới sau trong lúc nó đang đi (đặc biệt trên núi 3 bước hoặc đường tắc 4 bước).
  - Điều này có lợi cho hẹn tiếp xăng, là điểm yếu đã ghi ("fuel ceiling", P4).
  - Cần sửa bộ kiểm hợp lệ, simulator, và phần hẹn xe tiếp xăng trong ALNS/HEXA4U.
  - Chưa biết server Việt Nam kiểm theo kiểu nào. Mọi công cụ của mình đều kiểm kiểu chặt, và không có log nào cho thấy server Việt Nam từ chối kế hoạch vì xăng.
- **Giao thông (luật 2):** mỗi xe mỗi ngày lệch một bước.
  - Ở Nhật, ngưỡng thường là busy 1 / jammed 2 (cả ba map Takamatsu), và lượng giao thông chia cho khoảng 10 đội.
  - Lệch một bước của cả trận (mỗi đội một xe) đủ đổi trạng thái một ô.
  - Cách đếm của server Việt Nam **chưa kiểm chứng được**. Replay còn lưu chỉ có khung cuối ngày, không đủ để dựng lại.
  - Nếu ghi chú HEXA đúng (bỏ bước 1) thì server Việt Nam khác Nhật. Trong mọi trường hợp, dự báo kẹt đường phải chuyển sang cách đếm của Nhật trước khi thi ở Nhật.
- **Map:** cả 15 map thi Việt Nam đều nằm trong giới hạn Q&A Nhật đặt ra. Giới hạn đó: xăng tối đa 1–3 lần số bước ngày 1 (Q14, Q60); ngưỡng busy 1–5, jammed 2–10 (Q13); số bước mỗi ngày từ W+H tới 4(W+H) (Q20); số quán từ số xe tới max(W, H) (Q15). Nhưng có hai khác biệt:
  - **Tồn kho:** map Việt Nam gần như luôn đặt tồn kho bằng số xe, trừ M13-G1. Map Nhật đặt **1–6, có quán chỉ 1 phần**, nên các xe tuần tra của chính mình tranh nhau và thứ tự chỉ số xe (Q26) có tác dụng.
  - **Số loại:** map Việt Nam nhiều loại so với số quán (M13-G4, M15-G3, M19-G3/G4 có 32 loại / 32 quán). Map Nhật có 10–14 loại / 16 quán ở vòng 1 và 20–28 / 32 ở chung kết.
- **Map chung kết Nhật** (README chính thức):
  - Vòng 1 và vòng vớt: 16×16, 4 xe, 16 quán, 10–14 loại, chọn vai trò 60 s.
  - Bán kết: 24×24, 5 xe, 24 quán, 14–20 loại, 90 s.
  - Chung kết: 32×32, 7 xe, 32 quán, 20–28 loại, 120 s.
  - Mọi trận 60 s/ngày.
  - Map giữ kín tới lúc thi. Mọi đội có cùng vị trí xuất phát (Q38), không xe nào trùng ô (Q37).
- **Server Nhật:** chỉ HTTP/1.1 (Q41), khoảng 5 yêu cầu/giây (Q42), đồng hồ đồng bộ NTP của NICT (Q57). Hết hạn mỗi ngày thì ngày sau mở ngay (Q54). Đối thủ chỉ lộ vị trí và xăng cuối ngày (Q39).

Kết luận: solver, trọng tài và hạ tầng **dùng lại được**, nhưng phải sửa trước khi thi ở Nhật:

1. Kiểm xăng lúc tới nơi, trong simulator, bộ kiểm hợp lệ trước khi nộp, và planner.
2. Đếm giao thông theo Q27.
3. Thêm test hồi quy bằng ví dụ Q6.

Client cũng cần sửa theo API server Nhật.

## 3. Thể thức và tổ chức: khác nhiều

| Mục | Nhật (Takamatsu 2026) | Việt Nam (chung kết 10/12/2026) | Ý nghĩa cho mình |
|---|---|---|---|
| Số người mỗi đội | **2–3 sinh viên** + 1 giáo viên hướng dẫn; được đổi người sau vòng loại nhưng không được đổi giáo viên | Đội IUH 4 sinh viên + 2 HLV (theo bài báo về Brainiac) | Nếu luật NAPROCK 2027 giống vậy, phải rút còn 2–3 người |
| Vòng loại | Chấm hồ sơ PDF: ý tưởng và tính khả thi của thuật toán | Thi online | Cần viết hồ sơ thuật toán tốt |
| Số đội ở vòng chung kết | 56 đội Nhật + 3 đội nước ngoài | Khoảng 24 đội (match 2 có 24 ID) | |
| Cấu trúc | Vòng 1: 6 trận. Vớt: 3 trận. Bán kết: 4 trận. Chung kết: 1 trận. Hạng giải chỉ tính **theo trận chung kết** | Nhiều match, mỗi match 2–4 game (4, 8 rồi 10 đội); xếp hạng cộng điểm nhiều game | Ở Nhật một trận hỏng là bị loại (còn một lần vớt). Vận hành ổn định còn quan trọng hơn ở Việt Nam |
| Số đội mỗi trận | Khoảng 10 (fixture: vòng 1 10 đội, bán kết 9 đội, chung kết 10 đội) | 4 / 8 / 10 | Trận nào cũng đông như match 20, là chỗ mình yếu nhất |
| Thời gian chọn vai trò | **Khoảng 1 phút** | 30–45 s | Có thêm thời gian để mô phỏng thử đội hình |
| Thời gian mỗi ngày | **Khoảng 1 phút** | 30 / 45 / 60 s | Ngân sách giống match 20 |
| Thời lượng mỗi trận | 10–15 phút, kể cả vào và ra | Gần giống | |
| Thiết bị | Tối đa **3 thiết bị lập trình được, loại mang theo được**. Ít nhất 1 máy có cổng RJ45 có dây | 2 máy (Phú + KAI) qua hub | Máy để bàn có thể không hợp lệ. Hai máy của Vũ (20 luồng và laptop 32 luồng) phải là máy xách tay |
| Mạng | Mỗi đội 1 dây LAN, HTTP GET/POST; được dùng hub riêng; **cấm Wi-Fi**, cho phép Bluetooth; không được liên lạc ra ngoài | BTC cấm Wi-Fi/4G, mình dùng hub | Bộ 2 máy qua hub dùng lại được |
| Điện | 500 W mỗi đội (要項 ghi 4 ổ, 本選要項 ghi 2 ổ) | — | Hai laptop mạnh chạy hết tải có thể vượt 500 W |
| Tản nhiệt | Chỉ được mang quạt đã khai trong hồ sơ; cấm nước, đá, chai nước | — | Phải khai trước |
| Gửi lại kế hoạch | Được, nhưng gửi quá nhiều sẽ bị loại; lấy bản hợp lệ cuối | Giống | Client nộp liên tục cần giới hạn tốc độ (hexclient của Vũ: 4 GET/s, 2 POST/s) |
| Dữ liệu sau trận | Ban tổ chức có thể công bố toàn bộ dữ liệu trận | — | Có thể có log đối thủ để học |
| Giải thưởng | Hạng 1–3 theo trận chung kết; tối đa 3 giải đặc biệt theo hồ sơ, mã nguồn, giao diện | — | Phải nộp hồ sơ hệ thống và mã nguồn trước |

## 4. Nên làm trước khi luật 2027 được công bố

1. **Sửa luật theo Q&A Nhật (mục 2b)**: kiểm xăng lúc tới nơi, đếm giao thông sau bước 1..N, thêm ví dụ Q6 làm test hồi quy cho simulator của mình, host và HEXA. Việc này không phụ thuộc trò chơi 2027 có đổi hay không, nếu vẫn là HEXUDON.
2. **Theo dõi** procon.gr.jp và naprock.jp từ tháng 3–4/2027. Xác nhận trò chơi 2027, luật NAPROCK cho đội nước ngoài (số người, tư cách), và Việt Nam được mấy suất.
3. **Nếu vẫn là HEXUDON:** tập trung vào chỗ yếu đã đo được ([Vì sao top 4](../chung-ket-20261210/VI_SAO_TOP4.md)):
   - Trận 10 đội với 60 s/ngày: mô hình đối thủ để dự báo kẹt đường; trọng tài có nhiều kế hoạch hơn.
   - Vị trí xe cuối ngày.
   - Thể thức loại trực tiếp làm lỗi vận hành phải trả giá đắt. Cần: kiểm tra token, tự chờ trận mở, tự nộp đội hình dự phòng hợp lệ ngay khi mở trận.
4. **Nếu đổi trò chơi:**
   - Phần dùng lại được là hạ tầng: client có giới hạn tốc độ, cơ chế 2 máy, trọng tài chọn kế hoạch, công cụ đo offline có kiểm tra A/A.
   - Phần HEXUDON cần lưu trữ, có sẵn trong `chung_ket/`.
5. **Phần cứng:** chuẩn bị tối đa 3 laptop có cổng LAN có dây hoặc bộ chuyển đổi, tổng công suất dưới 500 W, khai quạt tản nhiệt trong hồ sơ.

## Nguồn

Bản lưu ba PDF chính thức: [docs/reference/kosen37-takamatsu/](../../docs/reference/kosen37-takamatsu/)

- 第37回 募集要項, phần 競技部門「ヘキサうどん」: https://www.procon.gr.jp/uploads/download/Bbh9vPjAVAA
- 第37回 本選実施要項 (mục 1.2 số đội, 3.1 thể thức, 3.3 giải): https://www.procon.gr.jp/uploads/download/BfY2yxbAVAA
- Định dạng dữ liệu ヘキサうどん: https://www.procon.gr.jp/uploads/download/BcgL66tAVAA
- Q&A その1/その2/その3, tài liệu bổ sung Q6 và README map chung kết (bản lưu công khai trong kho của một đội Nhật): https://github.com/KabutoEbi/Procon37_Kyogi/tree/be24aff8c504e137563ad54a06c1292983caf628/docs
- Mô phỏng công khai của Sendai KOSEN (cùng thứ tự xử lý): https://raw.githubusercontent.com/nitsc-proclub/procon37_kyogi_public/387e5a5fbc510fa9f46d93c2a08ad32938494c50/lib/rules.py
- Trang chủ 高専プロコン: https://www.procon.gr.jp/
- NAPROCK PROCON: https://www.naprock.jp/intprocon/
- Bài báo Procon Việt Nam 2026: https://giaoduc.net.vn/vo-dich-procon-viet-nam-2026-sinh-vien-iuh-huong-den-dau-truong-nhat-ban-nam-2027-post264669.gd
- NAPROCK 2026 tại Hà Nội: https://en.nhandan.vn/36-teams-compete-in-the-naprock-international-programming-contest-post159846.html
- Fixture Takamatsu (số đội mỗi trận): [docs/history/RESEARCH_HEXUDON_TAKAMATSU.md](../../docs/history/RESEARCH_HEXUDON_TAKAMATSU.md)

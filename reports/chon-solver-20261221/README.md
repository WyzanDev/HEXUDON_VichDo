# Chọn một solver và phân tích các vấn đề của đề HEXUDON (21/12/2026)

## Kết luận

- **Chọn HEXA4U làm lõi duy nhất.** Đây là bộ giải C++ mà cả IUH.Brainiac lẫn IUH.Vichdo đều dùng. Nên chạy nó trong phần vỏ của gói `hexthi`, gồm chọn xe FLEET3, mô hình đối thủ, nhiều lượt HEXA4U song song và trọng tài 2 ngày. Bỏ M3 (Brainiac) và ALNS (mình) khỏi đường chạy chính.
- **Lý do:** trên cùng buổi sáng và cùng thời gian, HEXA4U cho kết quả trong ngày tốt hơn M3 ở 105/238 ngày, M3 chỉ tốt hơn ở 13 ngày. HEXA4U cũng tốt hơn ALNS ở 29/136 ngày, ALNS tốt hơn ở 13 ngày.
- **Cái giá phải trả:** M3 thỉnh thoảng cho trạng thái cuối ngày tốt hơn. Khi biết đường kẹt thật, bỏ M3 làm mất khoảng 4,5 TC2 (tính theo 2 ngày) trên 6 ván khó. Các biến thể HEXA4U đóng góp gần gấp đôi mức đó (8 TC2), nên phần của M3 có thể bù bằng thêm biến thể HEXA4U. Việc bù này chưa được thử.
- **Chưa đo trọn ván.** Toàn bộ so sánh ở trên là theo từng ngày. Phép so trọn ván (HEXA4U một lõi so với hexthi hai lõi, cùng ngân sách một máy) cần khoảng 4 giờ máy và chưa chạy.

## 1. So sánh các solver

### Nguồn số liệu

- **Luật Nhật, arena** (`artifacts/jp-rules-20261218/brainiac` và H1 bước 0): 35 ván, 238 ngày.
  - Mỗi ngày, trọng tài của hexthi chạy 4 lượt HEXA4U song song (mỗi lượt 2 luồng) trong nửa đầu thời gian, rồi M3 với cả 8 luồng trong nửa sau. Trung bình mỗi bên được 52,5 s và 52,2 s.
  - Mọi kế hoạch đều xuất phát từ cùng buổi sáng và được phát lại chính xác.
- **Luật Việt Nam, chung kết 10/12** (`chung_ket/logs/trongtai_state/arbiter.jsonl`): 136 ngày.
  - HEXA4U (máy KAI) và ALNS (máy chính) chạy cùng lúc, cùng thời gian.

### Kết quả trong ngày (TC2 rồi TC3 của chính ngày đó)

| Cặp so sánh | Số ngày | HEXA4U hơn | Bằng | Bên kia hơn | Chênh trung bình mỗi ngày (loại; phần) |
|---|---|---|---|---|---|
| Tốt nhất trong 4 lượt HEXA4U vs M3 | 238 | **105** | 120 | 13 | +0,11; +0,67 |
| Chỉ lượt HEXA4U chính (2 luồng) vs M3 (8 luồng) | 238 | 92 | 120 | 26 | +0,11; +0,52 |
| Chỉ map Nhật: 4 lượt HEXA4U vs M3 | 94 | 54 | 36 | 4 | +0,22; +0,79 |
| HEXA4U vs ALNS (chung kết, luật VN) | 136 | 29 | 94 | 13 | +0,02; +0,55 |

- Chỉ một lượt HEXA4U với 1/4 sức tính vẫn thắng M3 chạy đủ 8 luồng.
- **Giá trị 2 ngày** theo ước lượng của trọng tài:
  - 4 lượt HEXA4U hơn M3 ở 146 ngày, kém ở 25 ngày.
  - HEXA4U hơn ALNS ở 50 ngày, kém ở 31 ngày.
- **Trọng tài hexthi chọn:**
  - Nhóm HEXA4U 191 lần: A 117, A2 31, A3 18, A4 25.
  - M3 26 lần.
  - Kế hoạch tạm (I) 21 lần.
- **Trọng tài của mình ở chung kết** chọn ALNS 84 lần, HEXA4U 52 lần. Phần lớn là ngày hòa, mà khi hòa trọng tài chọn ALNS.

### Bỏ M3 thì mất gì (6 ván khó, 34 quyết định, biết đường thật)

Bảng dưới tính giá trị 2 ngày bị mất khi trọng tài không còn các ứng viên tương ứng:

| Bỏ khỏi trọng tài | TC1 | TC2 | TC3 |
|---|---|---|---|
| M3 | −0,5 | **−4,5** | −3,5 |
| 3 biến thể HEXA4U (A2–A4) | 0 | **−8** | −6,5 |
| Cả hai | −0,5 | −13,5 | −10,5 |

- **Cái quý là sự đa dạng.** Khi trọng tài có nhiều trạng thái cuối ngày khác nhau để chọn, nó chọn được tốt hơn. Thêm thời gian cho HEXA4U thì gần như không giúp gì: lượt tốt nhất trong 4 lượt chỉ hơn lượt chính ở 29/238 ngày, trung bình +0,008 loại mỗi ngày.
- **Vì vậy, khi dùng một lõi,** phần thời gian trước đây dành cho M3 nên dùng để chạy thêm biến thể HEXA4U, khác nhau về cách nhìn ngày mai. Không nên dùng nó để chạy lâu hơn cùng một cấu hình.
- **Giới hạn:** các con số là tổng giá trị 2 ngày của từng quyết định riêng lẻ, chưa phải chênh lệch trọn ván.

### Vì sao không chọn M3, ALNS hay `hexudon/`

- **M3 và ALNS** cùng xuất phát từ mã của Team alpha. Cả hai đều thua HEXA4U trong ngày, và hiện chỉ có giá trị như nguồn đa dạng.
- **`hexudon/`** (Python, Stage 3 Exact) là bộ nghiên cứu cũ. Không đội nào mang nó đi thi chung kết.

## 2. Các vấn đề của đề và mức đã giải

"Đã đạt" là số đo với solver hexthi theo luật Nhật, trừ khi ghi khác. Cột "Cơ sở" cho biết số đó đo bằng gì. Những gì chưa đo được ghi rõ là chưa đo.

| # | Vấn đề trong đề | Chỉ số | Đã đạt | Cơ sở |
|---|---|---|---|---|
| 1 | Thu đủ mọi loại udon trong trận (TC1) | loại lấy được / tổng số loại | **100%** | 35/35 ván |
| 2 | Lộ trình trong ngày: đi qua nhiều quán, chịu ràng buộc địa hình, kho, số bước | lượt HEXA4U chính đạt kế hoạch tốt nhất đã biết | **83%** số ngày, hụt trung bình 0,03 loại mỗi ngày | 238 ngày; so với 4 lượt HEXA4U và M3 từ cùng buổi sáng. Không phải cận trên chứng minh được |
| 3 | Độ phủ loại theo ngày (TC2), kết quả gộp của mục 2, 4, 5, 6 | TC2 / trần thô (số loại × số ngày) | VN 4–8 đội **99,8%**; VN 10 đội **95,4%**; Nhật **84,4%** (78–94%) | 29 ván. Trần thô bỏ qua kho, xăng và quãng đường nên không đạt được; tỉ lệ thật cao hơn |
| 4 | Trạng thái cuối ngày: vị trí, xăng, đường mình để lại cho ngày sau | số quyết định chọn đúng ứng viên tốt nhất khi biết đường thật | **56%** (19/34); mất khoảng 1,2 TC2 mỗi ván | H1 bước 0, 6 ván 9–10 đội |
| 5 | Dự báo giao thông: lượt dừng của đối thủ và của chính mình trong 2 ngày | số ô đường đoán đúng trạng thái | **78%** (71–85%). Đoán gần đúng tổng số ô tắc (45 so với 44) nhưng sai chỗ. Lợi ích bắt được: **0%** | H1 bước 0, pha 1 và 2 |
| 6 | Nhiên liệu và xe tiếp xăng theo luật Nhật (kiểm xăng khi tới, đếm giao thông sau bước 1..N) | phần nào của solver biết luật mới | Trọng tài và mô phỏng: có. Lõi tìm kiếm HEXA4U: **chưa** | bản vá 18/12; chưa đo giá trị |
| 7 | Kho ít, nhiều xe mình tranh một quán (đặc trưng map Nhật) | — | **chưa đo riêng** | map Nhật có quán chỉ 1 phần |
| 8 | Chọn vai trò xe (tuần tra / tiếp xăng) | đã so với phương án khác chưa | **chưa đo** (FLEET3 chưa từng được kiểm theo luật Nhật) | — |
| 9 | TC4, thời gian phản hồi | lúc nộp kế hoạch hợp lệ cuối cùng | **91%** thời gian ngày (trung vị 97%) | 198 ngày benchmark |
| 10 | Vận hành: token, mạng, nộp đúng hạn | ván không sự cố | **93%** (13/14 ván chung kết) | ván 1 match 7 dùng sai token |

Chi tiết từng mục:

- **Mục 9 có hậu quả thật.** Ở chung kết Việt Nam, hạng nhất được quyết định bằng TC4 trong 5/15 game. Brainiac mất 3 hạng chỉ vì TC4, mình mất 1. Ở Nhật, TC2 còn xa trần nên ít hòa hơn, nhưng vẫn có thể xảy ra.
- **Mục 3, map Nhật** là chỗ còn nhiều điểm nhất: hụt 6–22% so với trần thô. Chưa biết phần hụt nào lấy lại được, vì chưa có cận trên tốt hơn.
- **Mục 4 và 5 là cùng một gốc:** muốn chọn trạng thái cuối ngày tốt thì phải dự báo đúng đường ngày mai. Chơi thử lâu hơn với dự báo hiện tại không giúp gì (pha 2).

## 3. Cần làm gì, với HEXA4U làm lõi

Xếp theo giá trị dự kiến cho vòng Nhật:

| Ưu tiên | Việc | Giải mục | Cách đo | Chi phí |
|---|---|---|---|---|
| 1 | **Tách bản một lõi:** bỏ M3, dồn thời gian cho thêm biến thể HEXA4U khác nhau về trọng số ngày mai và điểm dừng cuối ngày. Kế hoạch tạm lấy từ HEXA4U | 4, nền cho mọi việc sau | trọn ván, 12 map Nhật + 3 map M20, so với hexthi hai lõi cùng ngân sách một máy; kèm phép đo oracle theo ngày | ~2 giờ làm, ~4 giờ máy |
| 2 | **Đưa luật Nhật vào lõi C++ HEXA4U** (kiểm xăng khi tới, đếm lượt dừng sau bước 1..N) | 6, 3 | khớp với `jp_rules` trên kế hoạch ngẫu nhiên; benchmark map Nhật | ~1 ngày |
| 3 | **Dự báo giao thông tốt hơn,** rồi cho trọng tài chấm theo nhiều kịch bản | 5, 4 | độ chính xác trên log thật (12 ván VN + 2 ván Nhật, tránh bẫy đối thủ giả cũng là HEXA4U); trần +1,2 TC2/ván | 1–2 ngày |
| 4 | **Phân tích ngày hụt loại trên map Nhật,** tách nguyên nhân: kho, xăng, đường, quãng đường | 3, 7 | đọc log 14 ván Nhật đã có, không cần chạy thêm | vài giờ |
| 5 | **Kiểm chọn vai trò xe** theo luật Nhật | 8 | chạy ngắn các tổ hợp xe trên map Nhật | ~nửa ngày máy |
| 6 | **Tìm ra kế hoạch tốt sớm hơn** | 9 | thời điểm nộp cuối và TC3 trên cùng map | sau mục 1–3 |
| 7 | **Diễn tập vận hành theo thể thức Nhật** (HTTP/1.1, ~5 yêu cầu/giây, đấu loại trực tiếp) | 10 | chạy thử trọn trận với server giả | ~nửa ngày |
| 8 | **Nhiều máy:** máy thứ 2–3 chạy thêm biến thể HEXA4U. hexthi đã có sẵn đường gửi việc HEXA4U sang máy khác | 4 | chỉ làm khi mục 1 cho thấy thêm biến thể có giá trị | sau mục 1 |

Các giả thuyết cũ được xếp lại như sau:

- **H1** (trọng tài biết đường) trở thành mục 3.
- **H2** (giá trị ngày mai trong M3) đổi thành biến thể HEXA4U có giá trị ngày mai, nằm trong mục 1.
- **H3** (nhiều máy) là mục 8.

## 4. Goal nháp cho mục 1 (chưa kích hoạt)

| Mục | Nội dung |
|---|---|
| Giả thuyết | HEXA4U một lõi, dùng phần thời gian của M3 để chạy thêm biến thể, không kém hexthi hai lõi khi cùng ngân sách một máy |
| Baseline | `versions/hexthi-jp-20261218` (hai lõi), 1× thời gian ngày, 8 luồng |
| Thay đổi nhỏ nhất | một biến môi trường tắt M3; dùng phần thời gian đó cho thêm 2–4 lượt HEXA4U; kế hoạch tạm lấy từ HEXA4U |
| Phép thử | 15 map (12 Nhật + M20-G1..G3), đối thủ giả, luật Nhật, cùng seed. So từng map theo TC1 > TC2 > TC3 |
| Giữ khi | TC1 không giảm ở map nào và tổng TC2 không kém baseline quá độ nhiễu A/A (±2 TC2 mỗi map) |
| Dừng khi | bản một lõi kém hơn ở từ 3 map trở lên với chênh lệch quá độ nhiễu. Khi đó giữ M3 như một nguồn ứng viên phụ, chạy ngắn |
| Ngân sách | ~4 giờ máy cho 2 nhánh × 15 map |

## Dữ liệu và tái lập

- Trích số liệu so sánh: `python3 -I experiments/chon-solver-20261221/extract_duo.py`. Kết quả nằm ở `artifacts/chon-solver-20261221/duo_days.jsonl` và `arbiter_days.jsonl`.
- Số liệu oracle: `artifacts/khoang-cach-brainiac-20261218/step0/<map>/oracle.json` và `oracle_forecast.json`.
- Benchmark luật Nhật: `reports/jp-rules-20261218/README.md`. H1 bước 0: `reports/khoang-cach-brainiac-20261218/BUOC-0-H1.md`.

# Vì sao IUH.Vichdo thua IUH.Brainiac, và ba ý tưởng cho mùa sau

Viết ngày 18/12/2026. Đây là báo cáo nghiên cứu: chưa sửa solver nào và chưa chạy thử nghiệm mới. Benchmark luật Nhật của solver Brainiac vẫn đang chạy nền (dự kiến xong khoảng 03:00 ngày 19/12), nên mọi phép đo đề xuất ở đây chỉ bắt đầu sau đó.

Số có dấu ᴹ lấy từ ghi chú nghiên cứu cũ. Artifact gốc của chúng đã bị xóa khi dọn thư mục ngày 18/12, nên không đối chiếu lại được.

[Phân tích top 4](../chung-ket-20261210/VI_SAO_TOP4.md) · [Bảng điểm từng game](../../chung_ket/logs/bang_xep_hang_tung_game.txt) · [Dự báo + beam 14/12](../tt-vn26b-20261214/README.md) · [Giữ TC2 14/12](../tc2-20261214/README.md) · [Luật Nhật](../luat-nhat-ban-20261218/README.md)

## Kết luận ngắn

1. **Không thua ở lõi giải trong ngày.**
   - Hai đội dùng cùng họ mã: lõi ALNS/m2 của mình và M3 của Brainiac đều mở đầu bằng `Team alpha HEXUDON solver entry point`, và cả hai đều chạy HEXA4U.
   - Đo cũ: tăng tính toán từ x16 lên x64 chỉ thêm 0,2–0,7% TC3ᴹ. Từ cùng một trạng thái buổi sáng, lõi nào cũng lấy được cùng số loạiᴹ.
2. **Phần thua về thuật toán nằm ở trận 10 đội, và ở trạng thái xe cuối ngày.**
   - 8 game có cả hai đội: TC2 mình kém −1, −4, −3, +2 (tổng −6). Bốn game còn lại hòa TC2, mình thua TC3 1, 1, 6 phần và thắng một game nhờ thời gian phản hồi.
   - Thử offline ngày 14/12: khoảng một nửa số loại-ngày bị hụt đã không thể lấy được ngay từ sáng, do vị trí và xăng cuối ngày hôm trước cộng với đường kẹt.
   - 14 trong 15 ngày như thế không có ứng viên nào trọng tài từng xét cứu được. Nghĩa là chọn khéo hơn trong 2–3 ứng viên cũ không đủ.
3. **Brainiac khác mình đúng ở tầng đó:**
   - mỗi ngày tối đa 8 ứng viên, cố ý khác nhau về kịch bản traffic, seed và trọng số hôm nay so với ngày mai;
   - mô phỏng đối thủ từ vị trí xe sáng nay để đoán đường kẹt;
   - M3 có giá trị "ngày mai của cả đội" trước ngày ngắn.

   Mình có 2 ứng viên, một dự báo traffic đơn giản, và m2 không có giá trị ngày mai.
4. **Ba ý tưởng của bạn:**
   - **Beam + mô hình:** nhắm đúng chỗ (trạng thái cuối ngày). Nhưng beam đã thử 3 lần; thứ hỏng là hàm chấm điểm, không phải beam. Chỉ nên làm mô hình sau khi phép thử "trọng tài biết trước" cho thấy còn điểm để lấy.
   - **Một solver hợp nhất:** không nên làm bây giờ. Nên hợp nhất tầng quyết định (một trọng tài, nhiều kịch bản, kho lời giải chung) và giữ nhiều lõi để có ứng viên khác nhau.
   - **2–3 máy:** chỉ đáng làm cho phần chưa bão hòa: thêm ứng viên, chấm ngày mai dưới nhiều kịch bản, mô phỏng đối thủ đủ lâu. Thử trước bằng cách cho một máy gấp 3 thời gian, rồi mới xây hệ thống mạng.
5. **Việc chắc chắn có lợi nhất cho vòng Nhật là vận hành.** Nhật thi loại trực tiếp: hỏng một trận là bị loại. Game 1 của match 7 mất trọn vì sai token; client của Brainiac tự chờ và tự vào trận.

## 1. Mất điểm ở đâu

| Game | Số đội | Mình TC2 / TC3 | Brainiac TC2 / TC3 | Chênh TC2 | Đội hình xe (mình / Brainiac) |
|---|---:|---|---|---:|---|
| M19-G1 `1e4346be` | 8 | 192 / 445 | 192 / 446 | 0 | 1R4P / 1R4P |
| M19-G2 `daec7f25` | 8 | 192 / 429 | 192 / 430 | 0 | 1R4P / 1R4P |
| M19-G3 `2ba7ba37` | 8 | 320 / 543 | 320 / 543 | 0 | 1R4P / 1R4P |
| M19-G4 `509dac28` | 8 | 317 / 394 | 318 / 396 | −1 | 1R4P / 1R4P |
| M20-G1 `00b5fda6` | 10 | 124 / 156 | 124 / 162 | 0 | 1R4P / 1R4P |
| M20-G2 `600eeb6a` | 10 | 116 / 145 | 120 / 149 | **−4** | 1R4P / 1R4P |
| M20-G3 `3795681f` | 10 | 192 / 233 | 195 / 222 | **−3** | **1R6P / 2R5P** |
| M20-G4 `d966d315` | 10 | 203 / 265 | 201 / 257 | +2 | 1R6P / 1R6P |

R là xe tiếp xăng, P là xe tuần tra. Đội hình của mình lấy từ [arbiter.jsonl](../../chung_ket/logs/trongtai_state/arbiter.jsonl). Đội hình của Brainiac lấy từ xe của họ trong `others` mà server gửi mỗi sáng ([environments](../../experiments/jp-rules-20261218/environments/)).

- Mọi đội đều hụt TC2 ở trận 10 đội, kể cả Brainiac (hụt 6, 13, 7 ở M20-G2..G4). Đường kẹt do 10 đội cùng đi là điều kiện chung; khác nhau ở chỗ ai hụt ít hơn.
- Đội hình chỉ khác nhau ở M20-G3. Ở game này, hai đội đầu (Brainiac 195, PKA 194) đều dùng 2 xe tiếp xăng. TC2 trung bình của 4 đội dùng 2 xe tiếp xăng là 193,3; của 6 đội dùng 1 xe là 175,7. Đây là tương quan trên một game, chưa phải bằng chứng nhân quả.

## 2. Bảng nút thắt

| # | Nút thắt | Bằng chứng | Nguyên nhân nghi ngờ | Phép thử phân biệt | Độ chắc |
|---|---|---|---|---|---|
| N1 | Vận hành | Match 7 game 1: token cũ, vào trận ở ngày 2, TC2 74/150, đứng cuối. Mỗi match có 2–8 phiên client; nhiều phiên phải dừng tay khi gặp `Config not found` | Không kiểm token trước trận; client không tự chờ trận mở | Diễn tập trên server giả: sai token, vào giữa trận, game chưa mở, mất mạng giữa ngày | Cao |
| N2 | Vị trí và xăng cuối ngày trong trận đông đội | tt-vn26b: 26–31 trong 49–54 loại-ngày hụt đã ngoài tầm với từ sáng (cận đã bỏ ràng buộc xăng). Ghi chú "Vu gap = end state": trong ngày ngang Vũ, mất ở ngày sau (E2: −49 loại, −393 phần)ᴹ | m2 không có giá trị ngày mai. POSV của HEXA4U tính riêng từng xe; chính Vũ ghi rằng trước ngày ngắn các xe phải chia loại cho nhau, nên giá trị riêng từng xe không thấy được | (a) So cận buổi sáng của Brainiac và của mình, từ vị trí xe sáng trong log (dùng lại `coverage.py` 14/12, cần sửa đường dẫn). (b) Tắt và bật `wTom` của M3 trên arena | Vừa–cao rằng trạng thái cuối ngày quan trọng. Thấp rằng đây là lý do Brainiac hơn mình (không có log của họ) |
| N3 | Tập ứng viên hẹp | 14/15 ngày có cận thấp không ứng viên nào cứu được. Beam đuôi ngày chỉ nâng cận 2 trong 107 lần chuyển ngày. R2: 8 lần giải độc lập cho +1,40 TC3 mỗi quyết định, so với +0,40 khi lấy 8 ứng viên từ các luồng của một lần giảiᴹ | 2 ứng viên từ 2 lõi có cùng mục tiêu trong ngày nên kết thúc ở các trạng thái giống nhau | Trọng tài biết trước: với mỗi ứng viên trong pool của Brainiac, chơi ngày mai dưới traffic thật (ghost) và đếm số loại-ngày cứu được | Vừa |
| N4 | Chấm ngày mai bằng một dự báo traffic | Dự báo bằng mô phỏng đối thủ giảm 47,8% sai số nhưng TC2 chỉ +2, trong khi nhiễu giữa hai lần chạy là 5. 96/104 tuyến dự kiến cho ngày sau vượt số bước khi gặp traffic thật. Brainiac cũng chỉ dùng một dự báo | Ứng viên tốt theo dự báo nhưng mong manh khi đường lệch khỏi dự báo | Chấm dưới 3 kịch bản và chọn theo kịch bản xấu nhất, so cặp với cách chấm một dự báo | Thấp–vừa (chưa thử) |
| N5 | Chọn đội hình khi traffic nặng | M20-G3 (mục 1) | ALNS chọn xe bằng mô phỏng không có đối thủ. Brainiac chơi thử cả trận bằng M3 (`m3fleet.py`) | Arena ghost M20-G3: ép 2R5P so với 1R6P, cùng solver | Thấp |
| N6 | TC3 khi hòa TC2 | Thua 1, 1, 6 phần ở 3 game hòa TC2 | Phần lớn là nhiễu: hai lần chạy cùng gói chênh hàng chục TC3 | So cặp nhiều seed trên cùng map và traffic | Thấp |
| N7 | Ít luồng hơn | 16 luồng so với 20 + 32 | Chỉ có ý nghĩa qua số ứng viên và số lần chơi thử, vì trong ngày đã bão hòa | Pool + trọng tài ở 1× và 3× thời gian trên một máy | Thấp |

Riêng mô hình đối thủ: Brainiac ghi trong [opp_model.py](../../chung_ket/vu/hexthi/solver/opp_model.py) rằng số ô đoán sai trạng thái giảm từ 4192 xuống khoảng 2000 trên 15 game thật. Lượt B ngày 14/12 của mình tái tạo được mức giảm đó nhưng không đổi được thành TC2. Vậy độ chính xác dự báo tự nó không phải nút thắt; điều quan trọng là dùng dự báo để sinh và chọn ứng viên thế nào (N3, N4).

**Tồn đọng tính đến 18/12** (xếp theo ảnh hưởng ước tính):

1. Vận hành: kiểm token tự động trước trận, client tự chờ và tự vào trận, diễn tập sự cố. Chưa làm.
2. Trạng thái cuối ngày trong trận đông đội: đã chẩn đoán hai lần (đầu tháng 12 và 14/12), chưa có cách sửa nào qua được kiểm chứng.
3. Tập ứng viên và cách chấm ngày mai: chưa thử chấm nhiều kịch bản; chưa thử pool kiểu Brainiac.
4. Chọn đội hình xe khi có đối thủ và traffic nặng: chưa thử.
5. Luật Nhật: solver của mình và bộ nghiên cứu `hexudon/` chưa vá. Mới chỉ bản sao solver Brainiac được vá.
6. Chưa biết Brainiac hơn mình nhờ phần nào: chưa tắt từng thành phần của `hexthi` để đo.
7. Nhiều máy: mới có cặp 2 máy chạy độc lập, chưa có cách giao việc giữa các máy.

## 3. So kiến trúc hai đội

| Thành phần | IUH.Vichdo (thi 10/12) | IUH.Brainiac (`hexthi`) |
|---|---|---|
| Lõi giải trong ngày | HEXA4U và ALNS/m2 (nhánh alpha, bản 6/12) | HEXA4U và M3 (nhánh alpha, mặc định từ 04/12 theo chú thích trong mã) |
| M3 có mà m2 không có ([planner.hpp](../../chung_ket/vu/hexthi/alpha/src/planner.hpp#L126)) | — | SA và ALNS chạy song song, chia sẻ lời giải tốt (`m3Share`). Bước sửa mạnh dùng beam rộng 8 (`m3Beam`). 4 luồng khởi đầu từ lời giải chia loại cho từng xe (`dcmp`). Điểm dẫn đường về phía loại chưa từng ăn ở xa (`farWay`). Giá trị ngày mai cho cả đội (`wTom`), chỉ bật khi ngày mai ngắn hơn 0,7 lần hôm nay. Không thấy chỗ nào trong `hexthi` ghi đè các mặc định này |
| m2 có mà M3 không có | Phá rồi dựng lại (`rr*`), chơi thử cuối ngày (`roll*`), `cyc`, trọng số TC1 | — |
| Ứng viên mỗi ngày | 2 (một của mỗi lõi) | Tối đa 8 ([duo2_host.py](../../chung_ket/vu/hexthi/solver/duo2_host.py#L88)): 4 lượt HEXA4U trên máy chính, 3 lượt trên máy M3, cộng M3. Các lượt khác nhau ở kịch bản traffic (mô phỏng đối thủ hoặc kịch bản của HEXA), seed, và trọng số hôm nay so với ngày mai (5, 2 hoặc 1) |
| Traffic ngày mai | Kịch bản HEXA: tắc cũ phai dần và lan ngẫu nhiên | `opp_model`: lập kế hoạch thử cho các đối thủ từ vị trí xe sáng nay (tổng 2–2,8 s, chạy ngắn cả HEXA4U và M3), cộng phần tải hôm qua khớp với trạng thái đường server báo |
| Trọng tài | Chơi thử 2 ngày; ngày mai do cả hai lõi lập lại; một dự báo traffic | Cùng cách đó, cho tối đa 8 ứng viên, 3,5 s. Xếp theo: loại toàn trận, loại-ngày của 2 ngày, phần ăn. Vẫn một dự báo traffic |
| Chọn đội hình xe | ALNS chọn, 28–79 s | FLEET2M h3, chơi thử cả trận bằng M3 rồi gộp kết quả; README ghi hơn M3 một mình +3,05 TC3/trận |
| Máy | Máy chính và máy KAI 16 luồng | Máy chính 20 luồng và laptop 32 luồng |
| Client | Chạy tay `./thi N`, khởi động lại khi gặp `Config not found` | Tự chờ trận, chọn xe sau 0,1–0,2 s |

## 4. Đánh giá ba ý tưởng

### 4.1 Beam search và mô hình dự đoán

Những gì đã thử trong dự án:

| Lần thử | Beam xét gì | Chấm bằng gì | Kết quả |
|---|---|---|---|
| O1 (5/12)ᴹ | Trạng thái bàn giao giữa các ngày | Chơi tiếp | +61 TC3 so với best-of-64, +69 so với greedy64; chỉ trên map thiếu xăng; chưa đóng gói |
| tt-vn26 (14/12) | 13 bước cuối ngày | Ước lượng 16 bước đầu ngày sau | REJECTED |
| tt-vn26b C (14/12) | 28 bước cuối, tối đa 4 xe | Hai lượt tham lam cho cả ngày sau, traffic dự báo | REJECTED: TC2 −1 (M20-G4 −7). Nâng cận 2/107 lần; chỉ 1 điểm hai ngày xác nhận được |
| ROLL của HEXA4 (Vũ) | Các phương án hôm nay (cửa sổ, trọng số 5:1, 2:1, 1:1…) | Chơi ngày mai bằng chính lõi giải ngày | Giữ: thêm loại-ngày trên map thiếu xăng, có cặp thua |
| Chơi thêm ngày i+2 (Vũ) | Như trên | Thêm một ngày nữa | Gỡ: trong nhiễu, và thua ở đúng map mà ROLL lợi nhất |
| POSV (Vũ), proxy P2ᴹ | Giá trị vị trí cuối cửa sổ | Hàm tính tay | Không bật; P2 bị loại vì bị tối ưu lách (Goodhart) |

Quy luật: cách nào **chấm bằng cách chơi thật ngày mai với lõi giải thật** thì giữ được. Cách nào chấm bằng proxy rẻ hoặc tham lam thì thua.

Tài liệu:

- **SGBS** ([Choo et al., NeurIPS 2022](https://arxiv.org/abs/2207.06190)). Mục 3.2 (Algorithm 1): mỗi nút trong beam mở γ con tốt nhất theo policy, mỗi con được chơi thử tham lam đến cuối, rồi giữ β con có kết quả chơi thử tốt nhất. Mục 1 lập luận rằng beam thường đi theo dự đoán của mạng bất kể đúng sai. Bảng 1: trên CVRP 100 điểm, SGBS(4,4) cách HGS 0,62% sau 10 phút.
- **Học "phần thưởng" thay cho học giá trị** ([Baty et al., arXiv 2304.00789](https://arxiv.org/abs/2304.00789); bản tạp chí Transportation Science 2024). Đây là đội đứng nhất bản động của EURO Meets NeurIPS 2022, theo chính bài báo.
  - Mục 3: mô hình chỉ dự đoán một phần thưởng cho mỗi yêu cầu.
  - Mục 4: HGS sửa đổi giải bài định tuyến có thưởng.
  - Mục 5.1: nhãn huấn luyện là quyết định của chính sách biết trước, dựng lại khi đã biết hết thông tin.
  - Mục 6.3: kém lời giải biết trước 5,15%. Các cách so sánh: Monte-Carlo 9 kịch bản bỏ phiếu đa số 6,97%, cuộn ngang 7,12%, tham lam 20,99%.
- **Rollout với trạng thái sau quyết định** ([Goodson, Thomas, Ohlmann, EJOR 2017](https://doi.org/10.1016/j.ejor.2016.09.040); chỉ đọc tóm tắt): khung rollout cho bài toán ngẫu nhiên nhiều giai đoạn có số giai đoạn hữu hạn.

Chuyển sang HEXUDON:

- **Beam đặt đúng chỗ là trạng thái cuối ngày, nhưng điểm của mỗi nút phải đến từ việc chơi thử ngày mai bằng lõi giải thật**, như SGBS. Việc này đắt, và đó cũng là chỗ nhiều máy có ích.
- **Mô hình không nên dự đoán TC2 cả trận từ trạng thái**: các proxy kiểu đó đã thua nhiều lần. Cách của Baty hợp hơn: mô hình cho điểm thưởng hoặc phạt cho ô và loại lúc cuối ngày, rồi lõi giải ngày hiện có tối ưu "hôm nay + thưởng".
  - Nhãn là phản thực tế: lấy từ chơi thử 2 ngày của nhiều ứng viên, hoặc phương án 2 ngày tốt nhất tìm được khi biết trước traffic.
  - Đặc trưng đủ giàu; mô hình phi tuyến; kiểm định chéo theo nhóm map (bỏ hẳn một map khi kiểm).
- **Trước khi làm mô hình:** chạy bước 0 của H1. Nếu ngay cả trọng tài biết trước traffic cũng không lấy thêm được từ một pool giàu ứng viên, thì mô hình cũng không lấy được.

**Đánh giá:** giữ ý tưởng nhưng đổi dạng. Beam hoặc pool sinh nhiều trạng thái cuối ngày, chấm bằng chơi thử. Mô hình là bước sau, dùng để làm phép chấm rẻ đi.

### 4.2 Một solver hợp nhất thay cho hai solver và trọng tài

Bằng chứng trong dự án:

- **Trong ngày đã bão hòa:** x64 so với x16 chỉ +0,2–0,7% TC3ᴹ.
- **Danh mục solver + trọng tài chỉ lợi nhỏ.**
  - HEXA5duo (HEXA4U + M2 + trọng tài 2 ngày) so với HEXA4U một mình: 10 thắng, 6 thua, ΣΔTC2 −2, ΣΔTC3 +50. Đây là đo của Vũ: 4 map × 4 seed, một đội ([PROJECT_STATUS.md](../../chung_ket/vu/procon2026-hexa/PROJECT_STATUS.md)).
  - P2: K lần giải độc lập + chọn theo 2 ngày được +0,46 TC3 mỗi quyết định, trong đó +0,33 chỉ là chọn tốt nhất trong K. Kết quả âm khi giữ nguyên tổng tính toánᴹ.
- **Ghép tuyến của hai lời giải (5/12):** lợi TC3 trong ngày không giữ được qua cả trậnᴹ.
- **M3 vốn đã là một lõi hợp nhất** (SA + ALNS + beam sửa + kho lời giải tốt trong một tiến trình). Vậy mà đội vô địch vẫn chạy HEXA4U bên cạnh và chọn bằng trọng tài.

Tài liệu:

- **Crainic & Toulouse** ([Parallel Meta-Heuristics, CIRRELT-2009-22](https://www.cirrelt.ca/DocumentsTravail/CIRRELT-2009-22.pdf)).
  - Mục 5: chạy độc lập nhiều lần hiệu quả chủ yếu nhờ lượng tính toán thêm; Taillard chỉ ra rằng điều kiện để bản song song hơn bản tuần tự khi cùng tổng thời gian là khá chặt.
  - Mục 6: cho các lượt tìm chia sẻ thông tin trong lúc tìm, trong nhiều trường hợp, cho lời giải tốt hơn chạy độc lập. Không nên trao đổi quá dày, để tránh tốn chi phí và hội tụ sớm vào cực trị địa phương.
- **ManySAT** ([Hamadi, Jabbour, Sais, JSAT 2009](https://www.cril.univ-artois.fr/~jabbour/ManySAT-Page/pdf/jsatmanysat.pdf); chỉ đọc trang giới thiệu và tóm tắt): chạy song song nhiều cấu hình bổ sung cho nhau và chia sẻ mệnh đề học được. Lý do họ nêu: một solver đơn lẻ nhạy với tham số và thiếu ổn định. ManySAT thắng hạng song song SAT-Race 2008.

**Đánh giá:**
- Giá trị của danh mục solver nằm ở chỗ các ứng viên **kết thúc ngày ở những trạng thái khác nhau**. Gộp hai lõi thành một lần tìm sẽ làm mất phần đó, trong khi chất lượng trong ngày đã bão hòa.
- Chi phí gộp cũng cao: lời giải của HEXA mang lịch hẹn tiếp xăng, còn alpha lập kế hoạch theo chặng; đây là hai bộ mã C++ khác nhau.

**Khuyến nghị: hợp nhất tầng quyết định, không hợp nhất lõi.**
1. Một trạng thái và một bộ replay chung (đã có `day_replay`).
2. Một trọng tài chung, chấm mọi ứng viên dưới cùng tập kịch bản traffic.
3. Một kho lời giải tốt dùng chung: lõi này có thể khởi động lại từ lời giải tốt của lõi kia, trao đổi thưa, theo mục 6 của Crainic và cách của ManySAT.
4. Chỉ đo việc chia sẻ này sau khi H1 cho thấy pool có giá trị.

### 4.3 Dùng 2–3 máy để tìm nhiều hơn

Bằng chứng trong dự án:

- Thêm luồng cho cùng một lần giải gần như không thêm gì (x64 so với x16)ᴹ.
- Thêm lần giải độc lập để có thêm ứng viên cho trọng tài: +1,40 TC3 mỗi quyết định, so với +0,40 khi lấy ứng viên từ các luồng của một lần giải (R2)ᴹ.
- Brainiac dùng máy thứ hai chủ yếu để có thêm ứng viên (3 lượt HEXA4U trên máy M3) và để M3 chạy đủ thời gian. Mô phỏng đối thủ của họ chỉ được 2–2,8 s, vì phải chia máy chính với hai lõi.
- Luật Nhật: tối đa 3 máy mang theo được, tổng 500 W mỗi đội, ít nhất một máy cắm LAN dây, cấm Wi-Fi.

Tài liệu:

- [Crainic & Toulouse 2009](https://www.cirrelt.ca/DocumentsTravail/CIRRELT-2009-22.pdf).
  - Mục 3.3: song song ở mức thấp (chia việc đánh giá cho nhiều bộ xử lý) thường ít tác dụng, trừ khi mỗi lần đánh giá đắt.
  - Mục 6: các lượt tìm hợp tác qua một bộ nhớ trung tâm và trao đổi bất đồng bộ.
- [Bent & Van Hentenryck, Operations Research 2004](https://doi.org/10.1287/opre.1040.0124) (chỉ đọc tóm tắt): lập kế hoạch cho nhiều kịch bản tương lai, rồi chọn quyết định bằng hàm đồng thuận. Cách này tốt hơn các cách bỏ qua thông tin ngẫu nhiên.
- ["Regrets Only!", AAAI 2004](https://mlanthology.org/aaai/2004/bent2004aaai-regrets) (chỉ đọc tóm tắt): cách xấp xỉ khi giới hạn thời gian chỉ cho phép rất ít lần tối ưu cho mỗi quyết định.

Ở HEXUDON, việc đắt là chơi thử ngày mai cho từng ứng viên dưới từng kịch bản. Đó đúng là trường hợp "mỗi lần đánh giá đắt", nên đáng chia cho nhiều máy. Chia một lần tìm trong ngày cho nhiều máy thì không đáng.

Thiết kế đề xuất, chỉ làm sau khi H1 hoặc H2 cho kết quả dương:

| Máy | Việc | Nếu máy này hỏng |
|---|---|---|
| A (chủ, cắm LAN dây) | Client, lõi chính, trọng tài, quyết định cuối | Không được hỏng: A phải tự đủ một mình |
| B | Sinh thêm ứng viên: HEXA4U và M3 với seed, kịch bản traffic và trọng số ngày mai khác nhau | A dùng ứng viên của mình |
| C | Mô phỏng đối thủ đủ thời gian; chơi thử ngày mai cho các ứng viên dưới nhiều kịch bản | A quay về một dự báo như hiện nay |

- Giao tiếp bất đồng bộ; A cắt đúng hạn và không chờ máy khác.
- Có thể dùng lại kiểu HTTP của `m3server.py` trong `hexthi`.

**Đánh giá:** chỉ xây khi một máy được gấp 3 thời gian cho TC2 tốt hơn trên map 10 đội (bước 0 của H3).

## 5. Ba giả thuyết, xếp theo ưu tiên

Cả ba đều thử trên bản sao solver Brainiac đã vá luật Nhật (`versions/hexthi-jp-20261218`), vì đây là bản vô địch, đã vá luật Nhật, và benchmark nền đang cho baseline. Có nên lấy bản này làm nền cho mùa sau hay không là lựa chọn của bạn (mục 8).

### H1. Chọn trạng thái cuối ngày bền trước sai lệch traffic

- **Cơ chế.** Ở trận đông đội, loại-ngày bị mất từ sáng là do hôm trước chọn kế hoạch dựa trên một dự báo traffic, giữa ít ứng viên giống nhau. Một pool có trạng thái cuối ngày khác nhau, chấm bằng chơi thử 2 ngày dưới vài kịch bản traffic và chọn theo kịch bản xấu nhất, sẽ giữ được nhiều loại hơn vào những ngày đường lệch khỏi dự báo.
- **Bước 0: trọng tài biết trước.** Bước này quyết định hướng đi.
  - Ghi lại kế hoạch của mọi ứng viên mỗi ngày. Bản chạy nền hiện chỉ lưu kế hoạch được chọn và điểm dự kiến của từng ứng viên trong `day-XX.solver.log`, nên cần thêm khoảng 10 dòng vào bản sao `duo2_host.py`.
  - Sau đó, với mỗi ứng viên: tính traffic thật của ngày mai (ghost cộng tải của chính ứng viên đó), lập lại ngày mai bằng đủ thời gian, rồi đếm loại-ngày của 2 ngày.
  - Khoảng cách giữa ứng viên tốt nhất và ứng viên được chọn là phần chọn khéo có thể lấy lại.
- **Thay đổi nhỏ nhất.** Trong trọng tài, thay một dự báo bằng 3 kịch bản: dự báo của `opp_model`, các đường chưa chắc chắn tăng một mức, và giảm một mức. Xếp ứng viên theo: loại toàn trận, loại-ngày 2 ngày nhỏ nhất qua các kịch bản, trung bình, rồi phần ăn. Tổng thời gian mỗi ngày giữ như baseline.
- **Baseline.** `hexthi-jp-20261218` không đổi, chạy cùng harness, cùng file ghost, cùng seed và cùng luật thời gian.
- **Phép thử bác bỏ.**
  - Bước 0: trung bình cứu được dưới 1 loại-ngày mỗi game trên map ≥ 9 đội, hoặc cứu được ở dưới một nửa số map. Khi đó dừng H1 và chuyển sang H2: vấn đề nằm ở khâu sinh ứng viên, không phải khâu chọn.
  - Bước 1: ΣΔTC2 ≤ 0 khi sàng lọc, hoặc có game nào TC1 thấp hơn.
- **Rủi ro.**
  - Các kịch bản cùng sinh từ `opp_model` có thể không phủ được sai lệch thật.
  - Thêm thời gian cho trọng tài thì bớt thời gian của các lõi giải.
  - Chế độ traffic ghi lại (recorded) không dùng được cho phép thử này (mục 6).
- **Chi phí.** Bước 0 khoảng 4–5 giờ máy cho 6 map. Bước 1 khoảng 5 giờ máy cho sàng lọc và 4 giờ cho xác nhận.
- **Dừng khi** gặp phép thử bác bỏ ở trên, hoặc hết ngân sách trong Goal.

### H2. Đưa giá trị ngày mai vào mục tiêu của bộ giải ngày

- **Cơ chế.** Phần mất từ sáng đến từ những trạng thái cuối ngày mà bộ giải ngày không bao giờ đề xuất, vì mục tiêu của nó bỏ qua ngày mai (m2) hoặc chỉ tính riêng từng xe (POSV). M3 đã có giá trị ngày mai cho cả đội: mỗi điểm kết thúc giữ các tập loại không bị lấn át, rồi phân cho các xe bằng tham lam và leo dốc theo tọa độ. Nhưng giá trị này chỉ bật khi ngày mai ngắn hơn 0,7 lần hôm nay.
- **Bước 0, chỉ đổi tham số.** So M3 mặc định với `wTom=0`, rồi lần lượt `farWay=0` và `dcmp=0`. Đếm cả số lần trọng tài chọn M3, vì thay đổi trong M3 chỉ có tác dụng khi M3 được chọn.
- **Bước 1.** Bật giá trị ngày mai cho mọi ngày trong trận ≥ 8 đội (`tomShort` lớn hơn 1), và kiểm xem nó có dùng traffic dự báo của ngày mai hay không.
- **Bước 2: ý tưởng mô hình của bạn.**
  - Học điểm thưởng cho ô và loại lúc cuối ngày bằng nhãn phản thực tế lấy từ bước 0 của H1, theo cách của Baty.
  - Kiểm định chéo bỏ hẳn một map khi kiểm.
  - Chỉ làm khi bước 0 hoặc 1 cho thấy giá trị ngày mai có tác dụng.
- **Baseline.** M3 mặc định trong `hexthi-jp-20261218`.
- **Phép thử bác bỏ.** Bước 0 không đổi TC2 vượt nhiễu, và số ngày có cận thấp không giảm. Khi đó giá trị ngày mai làm bằng tay không phải đòn bẩy.
- **Rủi ro.**
  - Tối ưu lách proxy (Goodhart): đẹp điểm ngày mai nhưng mất loại hôm nay.
  - TC3 hôm nay giảm.
- **Chi phí.** Bước 0–1 khoảng 4 giờ máy mỗi biến thể trên 6 map. Bước 2 cần nhiều giờ máy để tạo nhãn, nên cần thêm máy hoặc chạy qua đêm.

### H3. Nhiều máy để sinh và chấm ứng viên (phụ thuộc H1 hoặc H2)

- **Cơ chế.** H1 và H2 cần nhiều lần chơi thử (K ứng viên × S kịch bản) và nhiều nguồn ứng viên khác nhau. Trên một máy, các phần này phải chia nhau thời gian; 2–3 máy bỏ được việc chia đó.
- **Bước 0.** Một máy chạy cùng pool và trọng tài với thời gian ×3 so với ×1 (arena đã có tham số `scale`). Đây là trần của những gì 3 máy có thể mang lại. Nếu ×3 không hơn ×1 vượt nhiễu trên map 10 đội thì dừng, không xây hạ tầng.
- **Bước 1.** Xây theo bảng ở mục 4.3. A phải tự đủ một mình. Diễn tập mất mạng và chậm máy.
- **Rủi ro.** Mạng tại địa điểm thi, giới hạn 500 W, thời gian lệch giữa các máy.
- **Chi phí.** Bước 0 khoảng 4 giờ máy. Bước 1 khoảng 1–2 ngày công.

Ý tưởng "một solver hợp nhất" không có trong ba giả thuyết, vì lý do ở mục 4.2. Phần nên làm của nó (trọng tài chung, kho lời giải chung) đã nằm trong H1 và H3.

## 6. Benchmark và tiêu chí chung

- **Harness:** [arena.py](../../experiments/jp-rules-20261218/arena.py), luật Nhật, **chỉ dùng chế độ ghost** cho H1–H3.
  - Ở chế độ recorded, trạng thái đường lấy nguyên từ trận thật, và kế hoạch của mình không làm đổi traffic. Như vậy không đo được chuyện chọn trạng thái cuối ngày.
- **Map:** 12 map Nhật có ghost, 3 map VN M15. Cần tạo thêm ghost cho VN M19 và M20 bằng `ghosts_jp.py` (rẻ).
  - Tập sàng lọc gồm 6 map ≥ 9 đội, chọn và ghi lại trước khi chạy.
  - Các map còn lại để xác nhận.
- **Nhiễu:** chạy baseline hai lần trên 2 map trước (A/A). Ghi chú cũ cho độ lệch chuẩn 5–6 TC2 mỗi cặp map-seedᴹ.
- **So sánh:** từng game theo TC1, rồi TC2, rồi TC3. Báo chênh lệch theo từng map; không dùng tổng có trọng số.
- **Giữ** khi đủ cả bốn điều kiện:
  - không game nào TC1 thấp hơn;
  - ΣΔTC2 > 0, và số game thắng ≥ số game thua;
  - không ngày nào kế hoạch không hợp lệ, không lần nộp nào bị từ chối;
  - thời gian mỗi ngày trong giới hạn.

  Sau đó xác nhận trên các map chưa dùng khi sàng lọc.
- **Bỏ** khi ΣΔTC2 ≤ 0 lúc sàng lọc, hoặc có TC1 thua.
- **Thứ tự:** chỉ bắt đầu khi benchmark nền xong, để không làm lệch thời gian của nó.

## 7. Goal nháp cho H1 (chưa kích hoạt)

**Mục tiêu:** hoàn thành một đánh giá có giới hạn, tái lập được của H1 trên `hexthi-jp-20261218`, và đưa ra quyết định ACCEPTED, REJECTED, INCONCLUSIVE hoặc BLOCKED. Báo cáo kèm so sánh với baseline, các thay đổi đã thử, bằng chứng hợp lệ và thời gian, bài học, và khuyến nghị.

| Trường | Nội dung |
|---|---|
| Giả thuyết | H1 (mục 5). Bước 0 đo phần trọng tài biết trước cứu được. Bước 1 là trọng tài 3 kịch bản, xếp theo kịch bản xấu nhất. Chỉ sửa bản sao `versions/hexthi-jp-20261218-h1/solver/duo2_host.py` và các script trong `experiments/khoang-cach-brainiac-20261218/` |
| Baseline | `versions/hexthi-jp-20261218` (ghi md5 các binary và mã Python lúc bắt đầu). Kết quả seed 0 có sẵn trong `artifacts/jp-rules-20261218/brainiac/summary.jsonl`; chạy thêm seed 1. Cùng file ghost (ghi dấu vân tay), luật thời gian 2 × daySeconds + 5 s, 8 luồng |
| Đo | `arena.py` ở chế độ ghost. Sàng lọc: 6 map ≥ 9 đội × 2 seed, có A/A trên 2 map trước. Xác nhận: các map ghost còn lại, cộng ghost mới cho M20-G2..G4. Ghi TC1/TC2/TC3, ngày không hợp lệ, lần nộp bị từ chối, thời gian mỗi ngày (p95 và lớn nhất) |
| Chấp nhận | Bước 0: đi tiếp khi trung bình cứu được ≥ 1 loại-ngày mỗi game, và cứu được ở ít nhất một nửa số map; nếu không thì REJECTED cho phần chọn và khuyến nghị H2. Bước 1: theo tiêu chí giữ ở mục 6, rồi xác nhận trên map chưa dùng |
| Ngân sách | Bắt đầu sau khi benchmark nền xong. Sàng lọc gồm cả cài đặt ≤ 10 giờ máy và ≤ 40 lượt game. Dự kiến chỉ 2 biến thể (xếp theo xấu nhất và theo trung bình); dừng sớm nếu cả hai thua. Xác nhận ≤ 5 giờ máy; viết báo cáo khoảng 1 giờ |

Goal chỉ kích hoạt khi bạn yêu cầu.

## 8. Lựa chọn cho bạn

1. **Chạy H1 từ bước 0** sau khi benchmark nền xong. Khoảng 4–5 giờ máy cho bước 0; kết quả cho biết nên đi tiếp phần chọn (H1) hay phần sinh ứng viên (H2). Tôi khuyến nghị cách này.
2. **Chạy bước 0 của H2 trước.** Chỉ đổi tham số M3, khoảng 4 giờ máy mỗi biến thể, nhưng không tách được phần chọn khỏi phần sinh.
3. **Làm phần vận hành trước:** kiểm token, client tự vào trận, vá luật Nhật cho bộ của mình. Không phải nghiên cứu, nhưng giá trị chắc chắn nhất cho thể thức loại trực tiếp.
4. **Chọn nền cho mùa sau:** `hexthi` đã vá luật Nhật (vô địch, đủ thành phần), hay gói HEXA4U + ALNS của mình. Nếu chọn `hexthi`, chỉ đưa các phần riêng của mình (`rr`, `roll`, `cyc`) vào khi chúng thắng trên arena.

## Nguồn

Tài liệu đã đọc toàn văn hoặc các mục được dẫn:
- Crainic, Toulouse. [Parallel Meta-Heuristics](https://www.cirrelt.ca/DocumentsTravail/CIRRELT-2009-22.pdf), CIRRELT-2009-22, mục 3.3, 5, 6, 7.
- Choo et al. [Simulation-guided Beam Search for Neural Combinatorial Optimization](https://arxiv.org/abs/2207.06190), NeurIPS 2022, mục 1, 3.2, Bảng 1.
- Baty, Jungel, Klein, Parmentier, Schiffer. [Combinatorial Optimization enriched Machine Learning to solve the Dynamic Vehicle Routing Problem with Time Windows](https://arxiv.org/abs/2304.00789), mục 3, 4, 5.1, 6.3.

Chỉ đọc tóm tắt hoặc trang giới thiệu:
- Bent, Van Hentenryck. [Scenario-Based Planning for Partially Dynamic Vehicle Routing with Stochastic Customers](https://doi.org/10.1287/opre.1040.0124), Operations Research 52(6), 2004.
- Bent, Van Hentenryck. [Regrets Only! Online Stochastic Optimization under Time Constraints](https://mlanthology.org/aaai/2004/bent2004aaai-regrets), AAAI 2004.
- Goodson, Thomas, Ohlmann. [A rollout algorithm framework for heuristic solutions to finite-horizon stochastic dynamic programs](https://doi.org/10.1016/j.ejor.2016.09.040), EJOR 258(1), 2017.
- Hamadi, Jabbour, Sais. [ManySAT: a Parallel SAT Solver](https://www.cril.univ-artois.fr/~jabbour/ManySAT-Page/pdf/jsatmanysat.pdf), JSAT 6, 2009.

Trong dự án:
- [VI_SAO_TOP4.md](../chung-ket-20261210/VI_SAO_TOP4.md), [tt-vn26b](../tt-vn26b-20261214/README.md) và [RESULTS](../tt-vn26b-20261214/RESULTS.md), [tc2-20261214](../tc2-20261214/README.md).
- Mã của Brainiac: [duo2_host.py](../../chung_ket/vu/hexthi/solver/duo2_host.py), [opp_model.py](../../chung_ket/vu/hexthi/solver/opp_model.py), [planner.hpp](../../chung_ket/vu/hexthi/alpha/src/planner.hpp).
- Lịch sử nghiên cứu HEXA của Vũ: [solver-research-history.md](../../chung_ket/vu/procon2026-hexa/docs/solver-research-history.md), [PROJECT_STATUS.md](../../chung_ket/vu/procon2026-hexa/PROJECT_STATUS.md).
- Đội hình xe: [arbiter.jsonl](../../chung_ket/logs/trongtai_state/arbiter.jsonl) và [environments](../../experiments/jp-rules-20261218/environments/).

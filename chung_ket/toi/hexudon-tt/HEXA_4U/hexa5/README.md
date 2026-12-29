# HEXA5 – HEXA4U với cách chọn xe FLEET3 h3, FBUD, HEXA5f và F1 + F2

HEXA5 là bản sao của HEXA4U (`hexa4u/`, commit 3e9628a), dùng làm gốc cho các sửa đổi tiếp theo của nhánh `hexa`.
HEXA4U giữ nguyên, đóng băng.

- **Lõi:** `hexa5/core/hexa5.cpp` là lõi HEXA4U, biến môi trường đổi từ `HEXA4U_*` sang `HEXA5_*`, thêm các khối
  bật mặc định FBUD của FIBO3, HEXA5f và F1 + F2 (xem dưới), cùng hai khối đang thử, mặc định tắt (WAYP, RORD).
  Cùng cửa sổ, trọng số và dòng `final` như HEXA4U. Với `HEXA5_FBUD=0 HEXA5_STRAND=0 HEXA5_ENDV=0`, HEXA5 giải từng
  ngày y như HEXA4U.
- **Chọn xe:** engine `hexa5` mặc định chọn xe bằng FLEET3 nhánh `h3` (`hexa/fleet.py`, `Engine.fleet = "3"`), còn
  HEXA4 và HEXA4U vẫn dùng cách cũ (v1).
  - `HEXA4_FLEET` vẫn đè lên mặc định cho mọi engine: `HEXA4_FLEET=1` cho HEXA5 chọn xe như HEXA4U.
  - `HEXA4_FLEET3` chọn nhánh khác của FLEET3.
- **Trình điều khiển Python:** dùng chung với `hexa/`.

## h3 làm gì

1. **Bước A:** chơi cả trận bộ 0 xe tiếp xăng và mọi bộ 1 xe tiếp xăng.
2. **Bước B:** mọc bộ 2 xe từ bộ 1 xe tốt nhất. Nếu bộ 2 xe hơn bộ 1 xe, mọc tiếp bộ 3 xe từ bộ 2 xe tốt nhất.
3. **Bước C:** chơi lại các bộ dẫn đầu với seed mới.
4. **Chọn:** ưu tiên bộ ít xe tiếp xăng hơn khi brand toàn trận không thấp hơn và brand/ngày, servings chênh trong
   δ = 2%.

Mọi lần chơi thử thấy tắc đường của chính đội mình chia cho 1 (như FLEET2). h3 chỉ chạy khi có ít nhất 6 s chọn xe
và từ 2 xe trở lên. Nếu không chạy được, nó quay về cách cũ với thời gian còn lại.

## FBUD: chia xăng cho cả trận (`HEXA5_FBUD`, mặc định 1)

Lấy từ FIBO3 (#7, nhánh `fibo3`, 27/11). Chỉ chạy khi đội **không có xe tiếp xăng** và cửa sổ chưa kết thúc trận:
1. xăng còn lại cuối cửa sổ được so với phần chia đều theo số bước còn lại của trận; thiếu x% thì coi như mất x% số
   ngày còn lại của xe;
2. lõi chỉ dừng sớm khi cả bát lẫn xăng đều chạm trần;
3. không cắt ngắn cửa sổ khi kế hoạch "ngày i một mình" đã chạm trần;
4. xe không đi tiếp khi phía trước không còn điểm lấy được bát trong hôm nay (trước đây xe đi luôn tuyến ngày sau
   ngay trong ngày rồi hôm sau đi lại).

- **Bằng chứng:** A/B 1 đội trên 16 bản đồ tổng hợp mới, 2 seed, 15 s/ngày, mỗi bên tự chọn xe: hơn 5 / thua 4 /
  hòa 23, TC2 +3, servings +234. Ở cặp có bộ không xe tiếp xăng: 4 / 0 / 10. 4 trận thua đều ở bộ có xe tiếp xăng,
  nơi FBUD không chạy (nhiễu).
- **Bật mặc định là quyết định của chủ dự án (01/12)**, chưa đủ bước của `BENCHMARK_PROTOCOL.md`: chưa đối chứng
  có traffic nhiều đội, chưa kiểm trên bảng BTC, chưa đo riêng 4 phần.
- **Rủi ro đã thấy:** cuối trận còn thừa 3–34% xăng (có thể mất servings ở map chặt hơn); một map trả lời chậm hơn
  (0,5 → 4,8 s/ngày) vì dừng sớm phải chờ cả xăng chạm trần.
- Với h3, bộ không xe tiếp xăng được chơi thử bằng chính lõi có FBUD, nên FBUD cũng ảnh hưởng tới việc chọn xe
  (ở A/B 27/11 nó bỏ được một xe tiếp xăng thừa 4 lần, chưa lần nào thêm).

## HEXA5f: xe kẹt được đổ xăng trước (`HEXA5_STRAND`, mặc định 0,25 từ 03/12)

- **Lỗi** (bạn cùng đội thấy ở `h_e07_0`; ở bs_08 một trận cạn xăng nhiều hơn hẳn đội khác cũng 1 xe xăng): xe
  tuần tra bị tìm kiếm bỏ hết quán trên tuyến và cạn bình thì bộ dự đoán coi là "không bao giờ hết xăng
  giữa đường", nên xe xăng chỉ đổ cho nó cuối ngày, sau mọi xe khác; trong lúc đó lịch hẹn đưa xe xăng đi đổ cho xe
  còn gần đầy. Xe kẹt nhất ngồi cả ngày.
- **Luật:** (1) xe hết tuyến và còn dưới 25% bình là "hết xăng ngay bây giờ"; (2) bỏ lịch hẹn đổ cho xe còn ≥ 85%
  bình (`HEXA5_STRANDFULL`) khi có xe khác đang kẹt hoặc đã cạn mà chưa xe xăng nào nhận.
- **Bằng chứng (02/12, 6 bản đồ, 2 seed, trước F1 + F2):** bước hết xăng trên 2 bản đồ lỗi −20% (luật ghi trước cần
  −30%: không đạt); 4 bản đồ còn lại không hại (không mất TC1, ΔTC2 trung bình −0,4). Ba phần tư số bước hết xăng là
  xe chờ giữa tuyến rồi đi tiếp, không phải kiểu kẹt này.
- **Bật mặc định là quyết định của chủ dự án (03/12)**, chưa qua bộ giữ riêng của `BENCHMARK_PROTOCOL.md`.

## F1 + F2: giá trị cuối cửa sổ tính theo xe xăng (`HEXA5_ENDV`, mặc định 1 từ 02/12)

Khi đội có xe xăng và cửa sổ chưa hết trận, thay hai số hạng cuối cửa sổ của HEXA4U (`HEXA5_TFUEL`: xăng tính theo
khoảng cách tới xe xăng gần nhất; `HEXA5_POSV`: vị trí):
- **F1:** cuối cửa sổ mỗi xe xăng đi một vòng phục vụ các xe tuần tra không đủ xăng cho ngày sau; mỗi xe tuần tra
  được `TFUEL × (phần ngày sau không bị cạn)` × phần bát một ngày của nó.
- **F2:** giá trị vị trí của xe nhân với phần ngày sau nó không bị cạn.

- **Bằng chứng (02/12, đội hình cố định theo mốc, 2 seed):** 2 bản đồ lỗi: bước hết xăng −46%, TC1 bằng mốc; 4 bản
  đồ khác không hại; gộp 6 bản đồ TC2 +14, bước hết xăng −44%.
- **Bật mặc định là quyết định của chủ dự án (02/12)**, chưa qua bộ giữ riêng. Q1–Q5 BTC chơi một mình, seed 1, so
  HEXA4U (khi HEXA5f còn tắt): thắng 1, hòa 1, thua 3, toàn chênh nhỏ (TC2 −2 ở Q4, servings −6, −7 ở Q2, Q3).

## Đang thử, mặc định tắt

- `HEXA5_WAYP`: điểm phụ trên tuyến không phải quán (chỗ gặp xe xăng). Một mình không giảm bước hết xăng (−1%).
- `HEXA5_RORD`: tìm thứ tự đổ xăng hai tầng. Bước hết xăng −10 đến −16%, TC2 trong nhiễu.
- `HEXA5_DE=1` (HEXA5de, nhánh phòng thủ, thiết kế của chủ dự án 03/12; đo 03/12 trên 3 bản đồ lỗi, giao thông 4
  đội, 2 seed: hết gần sạch bước hết xăng ở bản đồ lỗi nhưng thua mặc định về điểm, hại ở bình 18; giữ tắt):
  - Xe xăng không chạy theo luật phản ứng hay lịch hẹn mà theo **điểm dừng**: mỗi ngày của cửa sổ tối đa 4 điểm
    dừng (quán, bước rời đi; tới muộn thì rời ngay); hết điểm dừng thì đứng yên. Ngày chưa có điểm dừng được gán một
    điểm cả ngày: quán gần các lượt ghé sắp tới của xe tuần tra nhất (trọng số theo độ thiếu xăng; nhiều xe xăng thì
    chọn tham lam kiểu k-medoids).
  - Xe tuần tra tự tới đổ: không đi tiếp tới quán kế nếu xăng không đủ đi tiếp về điểm dừng gần nhất, mà về điểm
    dừng đổ trước ("dây xăng" của `HEXA5_SEEK`); hết tuyến mà còn dưới `HEXA5_DETOP` (0,5) bình thì về điểm dừng đổ.
  - ALNS dành `HEXA5_DEP` (0,3) số vòng đổi điểm dừng: quán khác (8 quán gần, hoặc quán có xe ghé ngày đó), dời bước
    rời ±1–10, thêm điểm dừng chia đôi thời gian, bỏ, đổi chỗ hai điểm dừng.
  - Cuối cửa sổ (với `HEXA5_ENDV`) dùng **Fde** thay F1: xe tuần tra có xăng L = 1,5 × xăng < S bước của ngày sau
    mất `min(HEXA5_DEK × d, S − L) / S` ngày, với d là số bước tới điểm dừng gần nhất mà xăng của nó tới được
    (`HEXA5_DEK` = 1); xe không tới được điểm dừng nào được tính như F1 (xe xăng rời điểm dừng đi cứu). F2 giữ nguyên,
    dùng phần cạn mới.
- `HEXA5_DAY=m2` (HEXA5de2, 03/12): **chọn xe vẫn là của HEXA5** (h3, chơi thử bằng lõi HEXA5), còn mỗi ngày giao
  cho M2, bộ lập kế hoạch ngày của bạn cùng đội (`hexa5/m2/`, build ra `hexa5/bin/m2.exe`,
  `HEXA5_M2_BIN` thay được; nối ở `hexa5/m2day.py`).
  - **Cách M2 lập kế hoạch ngày:** một SA chung cho tuyến xe tuần tra và điểm dừng của xe xăng.
    - Lần đổ là một điểm trên tuyến xe tuần tra, ghép với một điểm dừng của xe xăng. Nhiều xe có thể chung một điểm
      dừng, đặt ở quán hoặc ở 40 ô "đầu mối" mà nhiều đường nhanh nhất giữa các quán đi qua.
    - Mô phỏng đúng luật: xe tuần tra chờ ở điểm dừng; xe xăng rời đi khi mọi xe của điểm dừng đó đã tới.
    - Kế hoạch thiếu xăng vẫn được đi qua trong lúc tìm, có phạt; chỉ kế hoạch đủ xăng được giữ.
  - Mỗi ngày M2 nhận:
    - lịch sử trận (brand toàn trận, tổng brand/ngày, servings), dựng lại bằng replay `x_history` vào cùng file
      trạng thái như HEXA5;
    - `players` = số đội đếm từ xe đối thủ;
    - xe và trạng thái đường hôm nay.
  - M2 giữ kế hoạch ấm, lượt đứng đường của mình và cờ rủi ro trong thư mục `.m2` cạnh file trạng thái.
  - M2 chạy tới hạn chót của client trừ `DAY_RESERVE`. Đáp án được replay kiểm trước khi in; không có đáp án hoặc
    kiểm sai thì cả đội đứng yên.
  - **Đo (03–05/12), đội h3 cố định, chơi một mình, thời gian như thi thật:** so với M2 gốc chạy qua harness, cùng
    đầu vào, 7 cặp (bs_08 seed 1–5, Q1 seed 1–2): 3-0-4, ΣΔTC2 −9, ΣΔTC3 −17, trong mức nhiễu chạy lại (M2 không
    tất định: cùng bản, cùng đầu vào, cùng seed vẫn ra kế hoạch khác). `horizon=2` của M2 không rõ hơn.
  - Mã M2 giữ nguyên thuật toán, chỉ sửa 3 chỗ cho Windows (MinGW): ghi đè file đáp án bằng `MoveFileExA`, bỏ macro
    `near`/`far` của `windows.h`, và các vector `thread_local` không giải phóng khi luồng kết thúc (`TLS_VEC`).
    - Lỗi `thread_local`: khoảng 1/5 lần, M2 tự dừng ở ngày 1 với mã 0xC0000374 (hỏng heap trong `run_dtor_list`).
    - Sau khi sửa: 10/10 lần không lỗi, kể cả seed trước đó lần nào cũng lỗi.
- `HEXA5_DAY=duo` (HEXA5duo, thiết kế của chủ dự án 05/12, `hexa5/duo.py`): chọn xe của HEXA5 (h3); mỗi ngày HEXA4U
  rồi M2 lần lượt lập kế hoạch, trọng tài 2 ngày giữ một bản.
  - S = thời gian của ngày như HEXA5. Trọng tài giữ J = Jc + 0,3 s (ngày cuối 0,3 s), Jc = min(2,5; max(1; 0,06 S)).
    A = lõi `hexa4u` với đầu vào như host HEXA4U, đủ luồng, (S − J)/2 giây; B = M2 như HEXA5de2, phần còn lại.
  - Trọng tài: hôm nay replay đúng → brand B0, servings s0, vị trí và xăng cuối ngày. Ngày mai (trừ ngày cuối): từ
    trạng thái cuối của mỗi ứng viên, HEXA4U và M2 mỗi bản lập ngày mai trong Jc giây (4 tiến trình song song, mỗi
    tiến trình 1/4 số luồng), đường ngày mai đoán theo luật server; replay → B1, s1, lấy kế hoạch ngày mai tốt hơn.
    Giá trị (|lịch sử ∪ B0 ∪ B1|, |B0| + |B1|, s0 + s1) so theo thứ tự từ điển; hòa thì hơn ở hôm nay, rồi A.
  - Trạng thái của M2 theo kế hoạch đã nộp: tệp đường `alpha_road.txt` ghi lại từ kế hoạch đó (cách đếm khớp M2);
    A thắng thì xóa kế hoạch ấm `alpha_plan.txt` của M2. Cờ rủi ro của M2 để nguyên.
  - **Đo (05/12), đội h3 cố định, chơi một mình, thời gian như thi thật, 4 bản đồ (bs_07, BTC Q01, bs_08, h_e07_0) ×
    seed 1–4:** so với HEXA4U 10-0-6, ΣΔTC2 −2, ΣΔTC3 +50 (chưa đạt luật "hơn" ghi trước vì TC2 < 0; bước hết xăng
    1471 so với 2530, ngày-xe bỏ 3 so với 11). So với HEXA5de2 9-0-7, +44, +71. Theo bản đồ, lợi nhất ở bs_08
    (thiếu xăng), hơi kém ở h_e07_0 (12 s/ngày, mỗi bên chỉ ~4 s). Trọng tài chọn HEXA4U 109/144 ngày; phần ngày mai
    gần như luôn do HEXA4U thắng (M2 yếu ở 1/4 số luồng và 1–2,5 s). Trả lời sớm hơn HEXA4U ~0,5–0,9 s/ngày.
  - Chưa: bộ bản đồ giữ riêng, trận nhiều đội. Không phải mặc định.

## Vì sao chọn h3 (30/11–01/12)

- **Vòng 1, 6 bảng BTC:** h3 chọn đúng số xe tiếp xăng 24/24 lần, cách cũ 18/24.
- **Vòng 2, 8 bản đồ tổng hợp mà cách cũ chọn sai số xe** (luôn theo hướng thừa): theo đáp án 1 đội, mỗi lần chọn
  h3 kém bộ tốt nhất 0,34 tổng brand/ngày và 14 servings, cách cũ 0,84 và 28.
- **Vòng 3, 23 bảng BTC giữ riêng** (trận 2 đội, thời gian như thi thật): không tách được h3 với cách cũ.
  - Trận: h3 thắng-hòa-thua 7-18-13; ΔTC2 +0,08 [−0,47; +0,63], Δservings −0,7 [−1,8; +0,4].
  - Đáp án 1 đội: hơn-ngang-kém 2-34-2.
  - Trên các bảng này cách cũ hầu như không chọn thừa xe tiếp xăng ở chỗ có hậu quả.
  - Cái giá có hệ thống duy nhất thấy được: h3 chọn 0 xe tiếp xăng trên một bảng TC4 dư xăng, kém 1–3 servings.

Quy tắc ghi trước của vòng 3 (h3 thắng ít nhất bằng số trận thua) không đạt. Chủ dự án chọn h3 vì nó tránh được lỗi
chọn thừa xe tiếp xăng, lỗi hiếm nhưng đắt (khoảng 0,5 TC2 và chục servings mỗi lần), trong khi cái giá trung bình
đo được nằm trong mức nhiễu.

## Giới hạn

- Chưa có bản đồ nào được dựng để làm h3 sai theo hướng chọn quá ít xe tiếp xăng, ví dụ thiếu xăng về cuối trận.
  Bước A chơi trọn trận nên thiếu xăng cuối trận sẽ lộ ra khi chơi thử, nhưng chưa được kiểm.
- Trận chỉ có 2 đội; thi thật 5–6 đội.
- Đáp án 1 đội đo ở 120 giây-CPU/ngày, thấp hơn trận thật.
- h3 và FBUD chưa được đo cùng nhau: vòng 3 đo h3 khi chưa có FBUD.
- HEXA5f và F1 + F2 chưa qua bộ giữ riêng, chưa đo trong trận nhiều đội; đo chung lần đầu ở Q1, Q2, Q4 (03/12).

Chạy:

```
python -m hexa5.offline --question <bản đồ>.json --seconds 15
python hexa5/host_solver.py      # bộ giải ngoài cho host client (hoặc hexa5/hexa5_host.cmd)
HEXA5_DAY=m2 python hexa5/host_solver.py   # HEXA5de2: chọn xe HEXA5, ngày M2
HEXA5_DAY=duo python hexa5/host_solver.py  # HEXA5duo: chọn xe HEXA5, ngày HEXA4U hoặc M2 theo trọng tài 2 ngày
```

# Chung kết 10/12/2026: vì sao IUH.Vichdo được top 4, không vô địch

Viết ngày 18/12/2026. Dựa trên 42 client log và `arbiter.jsonl` lấy từ ổ WSL của máy Phú (`PROCON.zip`), cùng gói `hexthi` của Vũ (IUH.Brainiac, đội vô địch). Không có log của IUH.Brainiac. Mọi so sánh với họ chỉ dựa vào điểm cuối trận mà server trả cho mình.

[Bảng xếp hạng đủ từng game](bang_xep_hang_tung_game.txt) · [Kế hoạch dọn thư mục](KE_HOACH_DON_DEP.md) · Log gốc: [chung_ket/logs/](../../chung_ket/logs/)

## 1. Kết quả từng game

Thứ hạng xét theo TC1, rồi TC2, rồi TC3. Nếu vẫn hòa thì xét tổng thời gian phản hồi (ít hơn thắng). Ở game 1 của match 11, SonicBusters và HUTECH cùng TC3 541; SonicBusters xếp trên vì thời gian 36 so với 162.

| Match · game | Số đội | Hạng mình | Hạng Brainiac | Mình TC2 / TC3 | Brainiac TC2 / TC3 | Mình mất ở đâu |
|---|---:|---:|---:|---|---|---|
| 7 · 40da70bd | 4 | **4** | — | **74** / 197 | — | **Vào trễ, bỏ lỡ chọn xe và ngày 0–1** (xem mục 2) |
| 7 · 632cd70a | 4 | 2 | — | 132 / 489 | — | TC3 kém BKDN 2 phần |
| 11 · b2b8cf8a | 4 | 3 | — | 138 / 539 | — | TC3 kém 2 phần |
| 11 · 435903a6 | 4 | **1** | — | 112 / 160 | — | |
| 11 · ba12b3e8 | 4 | 3 | — | 192 / 406 | — | TC3 kém 1 phần |
| 11 · 1a2cfb3e | 4 | **1** | — | 319 / 448 | — | |
| 17 · 454388e4… | — | — | — | — | — | BTC hủy match 17 (không tính) |
| 19 · 1e4346be | 8 | 4 | 2 | 192 / 445 | 192 / 446 | TC3 kém 1 phần |
| 19 · daec7f25 | 8 | 3 | 2 | 192 / 429 | 192 / 430 | TC3 kém 1 phần |
| 19 · 2ba7ba37 | 8 | **1** | 2 | 320 / 543 | 320 / 543 | Thắng nhờ thời gian phản hồi (248 so với 411) |
| 19 · 509dac28 | 8 | 3 | **1** | 317 / 394 | 318 / 396 | TC2 kém 1 |
| 20 · 00b5fda6 | 10 | 8 | 6 | 124 / 156 | 124 / 162 | TC3 kém 6; đội nhất có TC2 125 |
| 20 · 600eeb6a | 10 | 7 | **1** | **116** / 145 | **120** / 149 | **TC2 kém 4** |
| 20 · 3795681f | 10 | 3 | **1** | **192** / 233 | **195** / 222 | **TC2 kém 3** |
| 20 · d966d315 | 10 | **1** | 6 | 203 / 265 | 201 / 257 | Hơn TC2 2 |

TC1 luôn bằng nhau: mọi đội lấy đủ loại. Thắng thua nằm ở TC2 và TC3.

Trong 8 game có cả hai đội (match 19 và 20):
- Hạng trung bình của mình là 3,75; của Brainiac là 2,6.
- Brainiac đứng nhất 3 lần; mình đứng nhất 2 lần.
- Tổng TC2 mình kém họ 6 (−1, −4, −3, +2).
- Ở các game hòa TC2, mình kém TC3 1–6 phần.

## 2. Mất điểm do vận hành (không phải thuật toán)

1. **Match 7, game 1: sai token, vào trận trễ.**
   - 08:01 client chạy với token cũ `IUH_1` và nhận HTTP 401.
   - Sửa `token.txt` xong thì trận đã sang ngày 2. Client bỏ qua pha chọn xe, giữ 7 xe đều là xe ăn mì, không có xe tiếp xăng, và không nộp ngày 0–1.
   - Kết quả: TC2 **74/150**, đứng cuối, trong khi 3 đội kia đều 150.
   - Đây là game mất nhiều nhất cả ngày.
2. **Match 17:** BTC đã hủy trận (bạn xác nhận ngày 18/12). Việc bấm Ctrl+C lúc 09:51 không làm mất điểm.
3. **Khởi động lại client nhiều lần.**
   - Mỗi match có 2–8 phiên. Nhiều phiên kết thúc bằng `Config not found`, khi client hỏi game chưa mở, rồi người chạy phải bấm Ctrl+C.
   - Gói của Vũ tự chờ trận mở và vào chọn xe sau 0,1–0,2 s, không cần người thao tác.
4. **Thời gian phản hồi cao.** Mình dùng gần hết hạn mỗi ngày (thường 40–57 s/ngày). Tiêu chí này chỉ dùng khi hòa cả ba TC nên ảnh hưởng nhỏ. Mình thua Brainiac ở tiêu chí này ở 0 game và thắng 1 game.

## 3. Mất điểm do thuật toán

1. **Trận đông đội (match 20, 10 đội, 60 s/ngày): kẹt đường làm hụt TC2.**
   - Trọng tài của mình dự báo số loại lấy được trong ngày giảm mạnh ở giữa trận:
     - `600eeb6a`: ngày 2 còn 15/18, ngày 3 còn 14/18.
     - `3795681f`: ngày 3 và 4 chỉ còn 22/26.
   - Brainiac lấy hơn mình 3–4 TC2 ở đúng hai game này.
   - Gói của Vũ có `solver/opp_model.py`: mỗi sáng giải thử khoảng 2 s cho từng đối thủ, từ vị trí xe của họ, để đoán đường nào sẽ kẹt. README của họ ghi trên 15 trận thật, số ô đường đoán sai giảm từ 4192 xuống khoảng 2000.
   - Trọng tài của mình chỉ dùng dự báo đường kẹt đơn giản, không giải thử cho đối thủ.
2. **Có ít kế hoạch để chọn.**
   - Của mình: 2 kế hoạch mỗi ngày (HEXA4U và ALNS), máy KAI 16 luồng chạy HEXA4U.
   - Của Vũ: tối đa 8 kế hoạch (4 lượt HEXA4U trên máy 20 luồng; M3 và 3 lượt HEXA4U trên laptop 32 luồng). Trọng tài của họ chơi thử ngày hôm sau cho từng kế hoạch với đường kẹt đã đoán, rồi mới chọn.
3. **Lõi giải trong ngày.**
   - Mình dùng ALNS/m2 (bản 6/12).
   - Vũ dùng M3 production và chọn đội hình xe bằng cách cho M3 chơi thử cả trận (`m3fleet.py`, `fleet_merge.py`). Họ đo được hơn M3 chạy một mình +3,05 TC3/trận.
   - Ở các game hòa TC2, mình thua 1–2 phần TC3. Phần chênh nhỏ này đủ đổi hạng.
4. **Trạng thái cuối ngày.** Memory "Vu gap = end state" đã ghi từ trước: trong một ngày mình gần bằng Vũ, nhưng vị trí xe lúc hết ngày làm ngày sau kém hơn. Lỗi này chưa sửa trước ngày thi.

## 4. Đã làm

| Việc | Kết quả |
|---|---|
| Baseline → portfolio → Stage 3 exact (11/11) | Vượt Reference trên Practice |
| Gói PvP h3s / wb / x10 / m2fast / m2cyc (16/11–5/12) | wb hơn R9 (p≈0,005), x10, m2fast được dùng |
| ALNS (nghiên cứu cách làm của Kiệt), 7/12 | +0,9% TC3 ở x16, TC2 không đổi rõ |
| HEXA4U + ALNS + trọng tài 2 ngày, 2 máy (9/12) | Bản đi thi |
| Client BTC: tự căn hạn ngày, nộp liên tục, nộp sẵn đội hình dự phòng | Không game nào bị trễ nộp sau khi đã vào trận |
| Nghiên cứu nhiên liệu, chọn vai trò xe, ghép tuyến, beam O1 | Phần lớn bị loại vì không bền qua cả trận |
| Sau thi (14/12): dự báo đường kẹt + beam trên 15 map thi | REJECTED: TC2 +2 / −1, chưa ổn định |

## 5. Chưa làm hoặc làm chưa tới (xếp theo ảnh hưởng)

1. **Kiểm tra trước trận:** token, đúng tên đội, server. Theo `.bash_history`, trước match 7 chỉ chạy `kiemtra_2may.sh` không kèm số match, nên token không được kiểm tra; `kiemtra_2may.sh <MATCH>` mới kiểm tra token. Cũng chưa có cảnh báo khi vào trận giữa chừng mà chưa chọn xe.
2. **Tự chờ và tự vào trận** như `hexclient.py` của Vũ. Mình vẫn phải chạy tay `./thi N` và Ctrl+C khi gặp `Config not found`.
3. **Mô hình đối thủ** để dự báo kẹt đường. Đến 14/12 mới thử offline, và chưa có lịch sử hành động thật của các đội nên không kiểm chứng được.
4. **Tăng số kế hoạch cho trọng tài** (nhiều seed HEXA4U, chạy trên cả hai máy) và chơi thử ngày sau với đường kẹt dự báo.
5. **Sửa vị trí xe cuối ngày và lúc rạng sáng cho ngày ngắn** ("Vu gap = end state", "dawn positions"). Đã chẩn đoán, chưa có bản sửa vượt kiểm chứng.
6. **Lõi M3.** Chưa đánh giá M3 so với ALNS/m2 trong khung 2 máy của mình.
7. **Hậu cần nhiên liệu (P4):** tạm dừng từ 7/12.
8. **Máy mạnh:** máy phụ của mình 16 luồng; Vũ có 20 + 32 luồng. Memory đã ghi là laptop quá yếu để đo thời gian.

## 6. Những gì chưa xác định được

- **Cách BTC cộng hạng thành điểm tổng.** Log không có bảng tổng, nên chưa tính được top 4 thiếu bao nhiêu điểm so với hạng 1.
- **15 ảnh chụp lúc 08:49 ngày 10/12** trong Thùng rác (`My Documents [10-12-2026 15_49].zip`): có thể là bảng điểm, chưa mở.

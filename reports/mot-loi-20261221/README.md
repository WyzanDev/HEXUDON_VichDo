# HEXA4U một lõi so với hexthi hai lõi trên máy yếu (21–22/12/2026)

Hợp đồng: [experiments/mot-loi-20261221/CONTRACT.md](../../experiments/mot-loi-20261221/CONTRACT.md).

## Cách chạy

- 15 map, gồm 12 map Nhật và 3 map M20, chạy theo luật Nhật với đối thủ giả.
- Mỗi nhánh dùng 4 lõi ở mức ưu tiên thấp, mỗi ngày đúng 1× thời gian.
- Hai nhánh chạy xen kẽ theo map, mỗi map một seed.
- **duo:** `versions/hexthi-jp-20261218`, gồm HEXA4U và M3.
- **one:** `versions/hexthi-jp-1core-20261221` với `HEX_ONE_CORE=1`, chỉ dùng HEXA4U.

Kết quả từng ván ở `artifacts/mot-loi-20261221/`. Bảng dưới tạo bằng `python3 -I experiments/mot-loi-20261221/compare.py`.

## Kết quả (TC1/TC2/TC3)

| Map | duo | one | one − duo |
|---|---|---|---|
| jp-r1-2 | 10/47/55 | 10/46/55 | 0/−1/0 |
| jp-r1-3 | 10/43/50 | 10/41/49 | 0/−2/−1 |
| jp-r1-4 | 10/41/53 | 10/41/57 | 0/0/+4 |
| jp-r1-5 | 10/41/52 | 10/44/51 | 0/+3/−1 |
| jp-r1-6 | 10/43/51 | 10/42/55 | 0/−1/+4 |
| jp-rep-1 | 12/51/59 | 12/51/55 | 0/0/−4 |
| jp-rep-2 | 12/49/61 | 12/46/55 | 0/−3/−6 |
| jp-rep-3 | 12/53/60 | 12/53/61 | 0/0/+1 |
| jp-sf-2 | 18/98/108 | 18/98/111 | 0/0/+3 |
| jp-sf-3 | 18/83/92 | 18/88/103 | 0/+5/+11 |
| jp-sf-4 | 18/95/107 | 18/95/110 | 0/0/+3 |
| jp-final-1 | 25/154/168 | 25/144/158 | 0/**−10**/−10 |
| vn-M20-G1 | 18/125/168 | 18/126/164 | 0/+1/−4 |
| vn-M20-G2 | 18/120/149 | 18/120/154 | 0/0/+5 |
| vn-M20-G3 | 26/196/231 | 26/194/232 | 0/−2/+1 |
| **Tổng** | **227/1239/1464** | **227/1229/1470** | **0/−10/+6** |

- Tính hợp lệ: không ngày nào sai, không bài nộp nào bị từ chối, không lỡ pha chọn xe.
- TC1 bằng nhau ở cả 15 map.
- Tổng TC2 thấp hơn 10. Nếu bỏ jp-final-1 thì hai nhánh bằng nhau (0 trên 14 map).
- Hai map kém vượt độ nhiễu: jp-rep-2 (−3) và jp-final-1 (−10). Theo hợp đồng, kết quả là **chưa kết luận**: chưa tới 3 map để bác bỏ, nhưng tổng TC2 kém quá 2 nên chưa giữ được.

## jp-final-1

- Ba ngày đầu, hai nhánh ngang nhau: TC2 theo ngày là 25/22/21 (duo) và 25/22/22 (one).
- Từ ngày 3, bản one tụt: 20/17/17/21 so với 21/21/20/24 của duo.
- Ở ngày 4, mọi ứng viên của bản one chỉ được 16–17 loại, trong khi ứng viên của duo được 21. Như vậy bản one bị kẹt vì vị trí cuối các ngày trước, chứ không phải chọn sai trong số các ứng viên của ngày đó.
- Map này có 10 đội nên đường kẹt phản ứng mạnh với kế hoạch của mình. Một seed không đủ để biết đây là nhiễu, kiểu như một lần trượt dây chuyền, hay là điểm yếu thật khi thiếu M3.

## Tranh CPU

- Chrome chiếm CPU trong lúc chạy cả hai nhánh ở jp-r1-2 và jp-rep-1..3, nên ảnh hưởng gần như đều nhau.
- jp-r1-6 chỉ bị tranh ở nhánh one, jp-sf-2 chỉ ở nhánh duo.
- jp-final-1 sạch ở cả hai nhánh, nên mức −10 không phải do tranh CPU.

## Thêm seed cho hai map kém (22/12, 01:44–03:00)

Chạy lại jp-final-1 và jp-rep-2 với seed 2 và 3 ở cả hai nhánh. Đối thủ giả và cách chạy giữ nguyên.

| Map | Seed | duo | one | one − duo |
|---|---|---|---|---|
| jp-final-1 | 1 | 25/154/168 | 25/144/158 | 0/−10/−10 |
| jp-final-1 | 2 | 25/154/166 | 25/154/168 | 0/0/+2 |
| jp-final-1 | 3 | 25/151/166 | 25/151/166 | 0/0/0 |
| jp-rep-2 | 1 | 12/49/61 | 12/46/55 | 0/−3/−6 |
| jp-rep-2 | 2 | 12/45/60 | 12/49/56 | 0/+4/−4 |
| jp-rep-2 | 3 | 12/49/57 | 12/49/61 | 0/0/+4 |

- Mức −10 ở jp-final-1 không lặp lại: hai seed mới cho 0 và 0.
- Bản duo cũng dao động: TC2 jp-rep-2 qua 3 seed là 49, 45, 49.
- Lấy trung bình theo seed cho hai map này rồi cộng với 13 map còn lại, chênh lệch tổng của bản one so với duo trên 15 map là **TC1 0, TC2 0,0, TC3 +17,3**.
- Cả 8 ván mới đều hợp lệ.

## So với cấu hình lúc thi (22/12, 02:46–06:50)

Lúc thi, solver hai lõi chạy trên hai máy mạnh, tổng 52 luồng (20 + 32), với 1× thời gian. Ở đây có hai mốc để so:

- **Mốc sức tính lúc thi:** hexthi hai lõi chạy 4 lõi × 12× thời gian, tương đương khoảng 48 luồng × 1×. Chạy trên 2 map khó nhất, cùng đối thủ giả. Script: `experiments/mot-loi-20261221/run_exam_compute.sh`.
- **Mốc 2×:** benchmark luật Nhật cùng bước 0 của H1, chạy 8 luồng × (2× thời gian + 5 s). Có đủ 15 map, cùng file đối thủ giả (đã kiểm md5).

| Map | Hai lõi, 1× (4 lõi) | Hai lõi, 2× (8 luồng) | Hai lõi, sức tính lúc thi | **Một lõi, 1× (4 lõi)** |
|---|---|---|---|---|
| jp-final-1 TC2 | 154, 154, 151, 145, 139 (5 seed, tb 148,6) | 154, 152 | 154 | 144, 154, 151, 156, 149 (5 seed, tb **150,8**) |
| jp-sf-3 TC2 | 83 | 89 | 87 | **88** |

- **Tăng sức tính không thêm điểm.** Chạy hai lõi với sức tính gấp 6 lần mốc 2× không cho điểm cao hơn (154 so với 153, 87 so với 89). Vậy mốc 2× đủ đại diện cho lúc thi.
- **jp-final-1 kém hơn mốc nhưng trong độ nhiễu.** Trung bình bản một lõi thấp hơn mốc khoảng 2–3 TC2. Độ lệch chuẩn giữa các seed của bản này khoảng 4,5. Seed 4 và 5 chạy thêm đều hơn hai lõi cùng ngân sách: +11 và +10.

**Bản một lõi 1× (4 lõi) so với mốc 2× trên 15 map** (tính bằng `experiments/mot-loi-20261221/vs_exam_proxy.py`; với mỗi map lấy trung bình các seed):
- TC1 bằng nhau ở 15/15 map.
- Tổng TC2 +5,3, tổng TC3 −4,8.
- Chỉ jp-final-1 thấp hơn quá 2 TC2 (−2,2).

**Cùng ngân sách 1× (4 lõi), trung bình theo seed, 21 cặp ván:** bản một lõi so với hai lõi là TC1 0, TC2 +5,5, TC3 +24,2. Không ván nào của bản một lõi bị lỗi.

## So trực tiếp với sức tính lúc thi trên 6 map (22/12, 06:44–13:29)

Thêm 4 map đông đội cho mốc sức tính lúc thi (hai lõi, 4 lõi × 12×). Cả 6 ván mốc đều hợp lệ mọi ngày, không bài nộp nào bị từ chối, không lỡ pha chọn vai trò.

| Map | Hai lõi, sức tính lúc thi (1 seed) | **Một lõi, 1× (4 lõi)** | Chênh TC2 | Chênh TC3 |
|---|---|---|---|---|
| jp-final-1 | 25/154/164 | 25/150,8/166,4 (tb 5 seed) | −3,2 | +2,4 |
| jp-sf-2 | 18/97/109 | 18/98/111 | +1 | +2 |
| jp-sf-3 | 18/87/100 | 18/88/103 | +1 | +3 |
| jp-sf-4 | 18/96/101 | 18/95/110 | −1 | +9 |
| vn-M20-G1 | 18/126/164 | 18/126/164 | 0 | 0 |
| vn-M20-G3 | 26/193/233 | 26/194/232 | +1 | −1 |
| **Tổng** | | | **−1,2** | **+15,4** |

- TC1 bằng nhau ở 6/6 map. 5/6 map chênh TC2 trong ±1.
- Chỉ jp-final-1 (10 đội) còn hụt khoảng 3 TC2, so với **một** seed của mốc. Hai lõi cùng ngân sách 1× trên map này dao động 139–154, nên một seed mốc chưa đủ để biết hụt thật hay không. Đang chạy thêm: một lõi ở sức tính lúc thi (seed 1, 2) và hai lõi ở sức tính lúc thi seed 2.

## Kết luận

HEXA4U một lõi trên máy yếu (4 lõi, 1× thời gian, tức khoảng 1/12 sức tính lúc thi) **mạnh ngang solver lúc thi chạy ở sức tính lúc thi** trên 5/6 map đông đội; tổng 6 map TC1 0, TC2 −1,2, TC3 +15,4. Cùng ngân sách thì nhỉnh hơn hexthi hai lõi (TC2 +5,5, TC3 +24,2 trên 21 cặp ván).
- Phần cải thiện thật: cùng sức mạnh với 1/12 sức tính, và không cần máy M3 thứ hai.
- Còn mở: jp-final-1 hụt khoảng 3 TC2 so với một seed mốc; đang chạy kiểm.

Vì vậy chọn `versions/hexthi-jp-1core-20261221` với `HEX_ONE_CORE=1` làm solver gốc để phát triển tiếp.

**Giới hạn:**
- Sức tính lúc thi được mô phỏng bằng 4 lõi × 12× thời gian, không phải hai máy thật.
- Đường kẹt là của đối thủ giả.
- Mốc chỉ có một seed mỗi map; chênh dưới khoảng ±3 TC2 mỗi map không phân biệt được.

## Luật xăng Nhật trong lõi HEXA4U: không đáng làm (22/12)

Luật Nhật kiểm xăng lúc xe tới nơi, nên xe được xuất phát khi còn thiếu xăng, miễn là xe tiếp xăng tới nạp ở ô xuất phát trước khi nước đi xong.

Tôi ước tính lợi ích tối đa trên 21 ván một lõi đã chạy: cứ mỗi lần xe tuần tra đứng chờ vì thiếu xăng rồi được nạp trong lúc chờ, nước đi kế tiếp có thể bắt đầu sớm hơn tối đa (thời gian nước đi − 1) bước. Script: `experiments/luat-xang-20261222/dry_wait.py`.

- Tổng số bước có thể tiết kiệm chỉ **0–11 bước mỗi ván**, cộng tất cả xe và tất cả ngày, trên 0–7 lần chờ.
- Mức này gần như chắc chắn dưới 1 TC2 mỗi ván, nên không đáng sửa lõi C++.

## jp-final-1 theo từng ngày (22/12, chỉ đọc log)

Số loại mỗi ngày (ngày 0–6), từ `days[].types` trong result.json:

| Ván | Ngày 0–6 | Tổng |
|---|---|---|
| Hai lõi, sức tính lúc thi | 25 22 24 22 20 18 23 | 154 |
| Một lõi 1×, seed 1–5 | 25 22 22 20 17 17 21 / 25 22 24 22 19 19 23 / **21** 22 21 22 21 19 25 / 25 22 20 23 23 20 23 / 25 23 22 19 20 17 23 | 144 / 154 / 151 / 156 / 149 |
| Hai lõi 1×, seed 1–5 | 25 22 21 21 21 20 24 / 25 22 22 23 20 18 24 / 25 22 22 23 22 17 20 / 25 23 21 21 18 16 21 / 24 23 **15** 22 17 15 23 | 154 / 154 / 151 / 145 / 139 |

- Hai bản dao động như nhau từ ngày 2 trở đi (đường bắt đầu kẹt, `jammed` 69–74 ở ngày 2). Không có ngày nào bản một lõi thua có hệ thống.
- Ngày 0 không có kẹt đường, nhưng một lõi seed 3 chỉ lấy 21/25 loại (hai lõi seed 5 lấy 24). Đây là chỗ mất điểm rẻ nhất để kiểm: trọng tài so `(|hist∪b0∪b1|, b0+b1, …)` nên có thể đã chủ ý đổi loại ngày 0 lấy vị trí cho ngày 1. Cần đọc dòng DUO2 của ngày 0 trong log ván đó trước khi coi là lỗi.

**Ngày 0 của một lõi seed 3 (đã kiểm, không phải nguyên nhân hụt):** ván này chọn đội có 2 xe tiếp xăng (`types` = [1,0,0,0,1,0,0]); 10 ván còn lại trên map chỉ có 1. Khâu chọn đội (h3 trong `host_solver.choose_fleet`, cả hai bản đều dùng khi không có máy M3; lúc thi `fleet_merge` cũng giữ số xe tiếp xăng do h3 chọn) chấm mỗi đội bằng 1 seed, và đội 2 xe được 148 so với 145 của đội 1 xe tốt nhất. Nhưng cả ván vẫn đạt 151 TC2, cao hơn seed 1 (144) và seed 5 (149): ngày 0 mất 4 loại thì ngày 6 lấy đủ 25. Vậy đội 2 xe không làm ván kém hơn, và không có sửa rẻ nào ở khâu chọn đội. Mức hụt khoảng 3 TC2 ở jp-final-1 vẫn chưa phân biệt được với nhiễu (độ lệch chuẩn giữa seed của một lõi khoảng 4,6; mốc lúc thi mới 1 seed).

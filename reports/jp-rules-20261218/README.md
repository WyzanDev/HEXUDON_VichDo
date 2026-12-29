# Benchmark solver IUH.Brainiac theo luật Nhật (18–19/12/2026)

## Tóm tắt

- Solver `hexthi` của IUH.Brainiac, đã vá theo luật Nhật, chơi hết 29 ván. Lần chạy bắt đầu 19:42 ngày 18/12 và xong 02:52 ngày 19/12.
- Cả 29 ván đều hợp lệ. Không có ngày nào bị loại, không có bài nộp nào bị từ chối, và solver không lần nào lỡ pha chọn vai trò.
- Ở map Việt Nam, khi chơi với luật Nhật, solver đạt 93–100% trần thô TC2. Mức thấp nhất rơi vào các trận 10 đội (M20).
- Ở map Nhật, solver chỉ đạt 78–94% trần thô.
  - Lý do: map Nhật cho mỗi quán ít phần (1–6), và mỗi trận có 9–10 đội nên đường kẹt hơn.
  - Đây là nơi còn nhiều chỗ để cải thiện nhất.
- So với đội Nhật KabutoEbi trên 2 map có log thật (mục 3), solver đạt TC2 39 so với 32, và 94 so với 67. Có hai lý do khiến con số này chỉ là tham khảo:
  - Ở chế độ phát lại, đường kẹt không thay đổi theo kế hoạch của mình.
  - Mỗi map chỉ chạy một lần.

## 1. Cách chạy

**Luật**

Trọng tài `experiments/jp-rules-20261218/jp_rules.py` làm theo thứ tự Q6 của Nhật:

1. Trừ xăng và kiểm tra xăng khi xe tới nơi.
2. Di chuyển.
3. Nhặt udon. Nếu nhiều xe cùng tới, xe có số thứ tự nhỏ hơn được trước.
4. Tiếp xăng.
5. Đếm lượt dừng trên đường sau các bước 1..N.

Nếu kế hoạch sai, cả đội đứng chờ cả ngày. Chi tiết luật xem `reports/luat-nhat-ban-20261218/README.md`, mục 2b.

**Solver**

- Bản dùng là `versions/hexthi-jp-20261218`, chép từ `chung_ket/vu/hexthi`, bỏ `config.json`.
- Chỉ vá phần mô phỏng mà trọng tài của hexthi dùng.
- Phần tìm kiếm bên trong vẫn lập kế hoạch theo luật xăng chặt kiểu cũ. Vì vậy solver chưa tận dụng được điều luật Nhật cho phép: xe được xuất phát khi chưa đủ xăng.

**Thời gian**

- Một ngày có 2 × daySeconds + 5 giây. Mỗi lúc chỉ chạy một ván.
- Trong ngày đó, HEXA4U và M3 chạy lần lượt, mỗi bên khoảng thời gian của một ngày thi. Trọng tài dùng 5 giây dư.
- Pha chọn vai trò cũng được nhân đôi thời gian.

**Máy**

- Máy chạy có 8 luồng. Lúc thi, Brainiac dùng một máy 20 luồng và một máy 32 luồng.
- Ba lượt HEXA4U phụ vốn chạy trên máy M3 không chạy được ở đây. Vì vậy điểm trong báo cáo có thể thấp hơn sức thật của solver.

**Đường kẹt**

- **Phát lại** (12 map Việt Nam và 2 map Nhật):
  - Phát lại trạng thái đường và xe đối thủ của trận thật, lấy từ log.
  - Trạng thái đường không đổi theo kế hoạch của mình.
  - Các ván Việt Nam vốn được đánh theo luật Việt Nam, nên trạng thái đường đã ghi cũng sinh ra theo luật Việt Nam.
- **Đối thủ giả** (3 map M15 và 12 map Nhật):
  - Đối thủ là các bản HEXA4U chạy rất ngắn, đúng số đội của từng trận.
  - Đường kẹt tính từ lượt dừng của đối thủ cộng với lượt dừng của mình, theo luật Nhật.

Kết quả từng ván nằm trong `artifacts/jp-rules-20261218/brainiac/<ván>/result.json`. Bảng tổng nằm trong `summary.jsonl`.

## 2. Kết quả

- TC1 là số loại udon lấy được trên tổng số loại.
- TC2 có trần thô bằng số loại × số ngày. Trần này bỏ qua giới hạn tồn kho, nên có thể không đạt được.

| Ván | Đường kẹt | Số đội | Xe | Ngày | TC1 | TC2 (so với trần thô) | TC3 |
|---|---|---|---|---|---|---|---|
| vn-M13-G1 | phát lại | 4 | 7 | 6 | 23/23 | 138/138 (100%) | 542 |
| vn-M13-G2 | phát lại | 4 | 4 | 7 | 16/16 | 112/112 (100%) | 160 |
| vn-M13-G3 | phát lại | 4 | 5 | 8 | 24/24 | 192/192 (100%) | 408 |
| vn-M13-G4 | phát lại | 4 | 5 | 10 | 32/32 | 319/320 (99,7%) | 446 |
| vn-M15-G1 | giả | 6 | 4 | 7 | 16/16 | 112/112 (100%) | 189 |
| vn-M15-G2 | giả | 6 | 5 | 8 | 24/24 | 192/192 (100%) | 427 |
| vn-M15-G3 | giả | 6 | 5 | 10 | 32/32 | 318/320 (99,4%) | 440 |
| vn-M19-G1 | phát lại | 8 | 5 | 8 | 24/24 | 192/192 (100%) | 445 |
| vn-M19-G2 | phát lại | 8 | 5 | 8 | 24/24 | 192/192 (100%) | 425 |
| vn-M19-G3 | phát lại | 8 | 5 | 10 | 32/32 | 320/320 (100%) | 546 |
| vn-M19-G4 | phát lại | 8 | 5 | 10 | 32/32 | 317/320 (99,1%) | 395 |
| vn-M20-G1 | phát lại | 10 | 5 | 7 | 18/18 | 124/126 (98,4%) | 163 |
| vn-M20-G2 | phát lại | 10 | 5 | 7 | 18/18 | 119/126 (94,4%) | 146 |
| vn-M20-G3 | phát lại | 10 | 7 | 8 | 26/26 | 194/208 (93,3%) | 227 |
| vn-M20-G4 | phát lại | 10 | 7 | 8 | 26/26 | 199/208 (95,7%) | 255 |
| jp-r1-1 | phát lại | 10 | 4 | 5 | 10/10 | 39/50 (78%) | 57 |
| jp-r1-2 | giả | 10 | 4 | 5 | 10/10 | 47/50 (94%) | 56 |
| jp-r1-3 | giả | 10 | 4 | 5 | 10/10 | 40/50 (80%) | 53 |
| jp-r1-4 | giả | 10 | 4 | 5 | 10/10 | 41/50 (82%) | 61 |
| jp-r1-5 | giả | 10 | 4 | 5 | 10/10 | 40/50 (80%) | 44 |
| jp-r1-6 | giả | 9 | 4 | 5 | 10/10 | 42/50 (84%) | 55 |
| jp-rep-1 | giả | 10 | 4 | 5 | 12/12 | 49/60 (81,7%) | 56 |
| jp-rep-2 | giả | 9 | 4 | 5 | 12/12 | 49/60 (81,7%) | 62 |
| jp-rep-3 | giả | 10 | 4 | 5 | 12/12 | 53/60 (88,3%) | 63 |
| jp-sf-1 | phát lại | 9 | 5 | 6 | 18/18 | 94/108 (87%) | 109 |
| jp-sf-2 | giả | 9 | 5 | 6 | 18/18 | 96/108 (88,9%) | 109 |
| jp-sf-3 | giả | 9 | 5 | 6 | 18/18 | 89/108 (82,4%) | 101 |
| jp-sf-4 | giả | 9 | 5 | 6 | 18/18 | 94/108 (87%) | 109 |
| jp-final-1 | giả | 10 | 7 | 7 | 25/25 | 152/175 (86,9%) | 165 |

Mọi ván đều đạt TC1 tối đa. Khác biệt giữa các ván chỉ nằm ở TC2 và TC3.

## 3. So với điểm thật (chỉ để tham khảo)

**Map Việt Nam**

Điểm thật là của trận chung kết 10/12, đánh theo luật Việt Nam, lấy từ `chung_ket/logs/bang_xep_hang_tung_game.txt`.

| Ván | Ở đây (luật Nhật) | Brainiac thật | Vichdo thật |
|---|---|---|---|
| M13-G1..G4 (match 11, Brainiac không đánh) | 138 / 112 / 192 / 319 | – | 138 / 112 / 192 / 319 |
| M19-G4 | 317 | 318 | 317 |
| M20-G1 | 124 | 124 | 124 |
| M20-G2 | 119 | 120 | 116 |
| M20-G3 | 194 | 195 | 192 |
| M20-G4 | 199 | 201 | 203 |

Các cột TC2 gần nhau, chênh nhau 0–2 điểm. Không nên kết luận từ những chênh lệch này, vì ba lý do:

- Luật khác nhau.
- Máy ở đây yếu hơn.
- Đường kẹt chỉ là phát lại, không thay đổi theo kế hoạch.

Với M15 (match 17 bị BTC hủy), không có điểm thật để so.

**Map Nhật**

Đội KabutoEbi đạt TC1/TC2/TC3 là 10/32/40 ở vòng 1 trận 1, và 18/67/72 ở bán kết trận 1. Solver Brainiac ở đây đạt:

| Ván | Brainiac (ở đây) | KabutoEbi (thật) |
|---|---|---|
| jp-r1-1 | 10/39/57 | 10/32/40 |
| jp-sf-1 | 18/94/109 | 18/67/72 |

Kết quả này cho thấy solver mạnh ở loại map này. Nhưng vẫn chưa thể nói nó thắng đội Nhật, vì:

- Ở chế độ phát lại, các đội khác không phản ứng với kế hoạch của mình.
- Chỉ có dữ liệu của 2 trận.
- Chưa biết điểm của các đội xếp đầu ở Nhật.

## 4. Nhận xét

1. **Map Việt Nam đã gần chạm trần.** TC2 chỉ hụt ở các ván nhiều ngày hoặc nhiều đội (M13-G4, M19-G4, M20). Vì vậy phần lớn chênh lệch giữa các đội nằm ở TC3. Điều này khớp với các phân tích trước.
2. **Map Nhật còn nhiều chỗ trống, 6–22%.** Map Nhật có 4–5 xe, mỗi quán chỉ 1–6 phần, và 9–10 đội cùng gây kẹt đường. Nếu đi Nhật, việc cải thiện nên đo trên các map này, không nên đo trên map Việt Nam.
3. **jp-r1-1 phát lại đạt 39, còn các map vòng 1 dùng đối thủ giả đạt 40–47.** Không so được vì đây là các map khác nhau. Trước đó đã kiểm tra rằng đối thủ giả gây kẹt hơi nhiều hơn thật một chút trên map 16×16.
4. **Mỗi map chạy một lần, chưa đo độ nhiễu.** Bước 0 của H1 đang chạy lại jp-r1-2, jp-sf-2 và jp-final-1 với cùng đối thủ giả. Lần chạy lại đó sẽ cho một phép so A/A trên 3 map.

## 5. Giới hạn

- Phần tìm kiếm trong solver chưa biết luật xăng mới. Chưa có bản solver nào lập kế hoạch dựa trên luật đó.
- Máy chạy có 8 luồng, và thiếu 3 lượt HEXA4U phụ.
- Ở chế độ phát lại, đường kẹt không phản ứng với kế hoạch. Đối thủ giả không phải đội thật.
- Các bộ giải của mình (HEXA4U + ALNS) chưa được chạy theo luật này.

## 6. Tái lập

```bash
cd experiments/jp-rules-20261218 && python3 -I run_all.py
```

Kiểm thử trọng tài luật Nhật: `experiments/jp-rules-20261218/test_jp_rules.py`.

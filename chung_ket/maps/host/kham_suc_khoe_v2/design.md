# Bộ benchmark thiết kế v2 — 100 map

32 tổ hợp × 3 seed địa hình + 4 map tham chiếu kiểu BTC. Thiết kế 2^(10-5) độ phân giải IV: ảnh hưởng chính của mỗi yếu tố không lẫn với tương tác hai yếu tố. Sinh bằng `tools/profile/design_benchmark_v2.py`.

| Yếu tố | Mức thấp (−1) | Mức cao (+1) |
|---|---|---|
| Xăng | 50 | 140 |
| Tỉ lệ đường bộ | 10 % | 48 % |
| Địa hình | rải đều | phân cụm |
| Kích thước | nhỏ ~250 ô (8×32, 12×24, 16×16…), 18 quán | lớn 640-1024 ô (32×32, 24×32, 20×32…), 36 quán |
| Quán cùng loại | mỗi loại 1 quán | mỗi loại 3 quán |
| Số xe | 4 | 7 |
| Kho mỗi quán | 1 phần | = số xe |
| Độ dài ngày (bước) | 55-80 | 90-140 |
| Ngưỡng đông/tắc | 1/2 (dễ tắc) | 4/8 (ít tắc) |
| Số ngày | 4-6 | 8-10 |

**Thời gian mỗi ngày** không phải yếu tố mà thay đổi trong từng map: mỗi ngày một giới hạn 5–60 s (luôn có ít nhất 1 ngày 5–8 s và 1 ngày 55–60 s), độc lập với độ dài ngày. Nhờ vậy so được cùng một đội trên ngày gấp và ngày thong thả của cùng map (chiều "Tốc độ (TC4)" trong `scorecard.py`).

**Thời gian chọn xe** cũng khác nhau giữa các map: 5–60 s, rải đều trên cả bộ (mỗi khoảng 0,55 s có đúng 1 map).

Map tham chiếu: 32×32, 5 xe, 32 quán / 32 loại, kho 5, xăng 100, 10 ngày 64-112 bước, ngưỡng 2/5 (họ map đề thật), thời gian ngày cũng biến thiên 5–60 s.

Tổng giới hạn thời gian (chọn xe + các ngày) của cả bộ: 7.4 giờ (trận thật thường ngắn hơn nếu đội nộp sớm).

| Tổ hợp | fuel | road | layout | size | brands | agents | stock | days | traffic | ndays |
|---|---|---|---|---|---|---|---|---|---|---|
| c01 | − | − | − | − | − | + | + | + | + | + |
| c02 | − | − | − | + | − | + | − | − | − | − |
| c03 | − | − | − | − | + | − | + | − | − | − |
| c04 | − | − | − | + | + | − | − | + | + | + |
| c05 | − | − | + | − | − | − | − | + | − | − |
| c06 | − | − | + | + | − | − | + | − | + | + |
| c07 | − | − | + | − | + | + | − | − | + | + |
| c08 | − | − | + | + | + | + | + | + | − | − |
| c09 | − | + | − | − | − | − | − | − | + | − |
| c10 | − | + | − | + | − | − | + | + | − | + |
| c11 | − | + | − | − | + | + | − | + | − | + |
| c12 | − | + | − | + | + | + | + | − | + | − |
| c13 | − | + | + | − | − | + | + | − | − | + |
| c14 | − | + | + | + | − | + | − | + | + | − |
| c15 | − | + | + | − | + | − | + | + | + | − |
| c16 | − | + | + | + | + | − | − | − | − | + |
| c17 | + | − | − | − | − | − | − | − | − | + |
| c18 | + | − | − | + | − | − | + | + | + | − |
| c19 | + | − | − | − | + | + | − | + | + | − |
| c20 | + | − | − | + | + | + | + | − | − | + |
| c21 | + | − | + | − | − | + | + | − | + | − |
| c22 | + | − | + | + | − | + | − | + | − | + |
| c23 | + | − | + | − | + | − | + | + | − | + |
| c24 | + | − | + | + | + | − | − | − | + | − |
| c25 | + | + | − | − | − | + | + | + | − | − |
| c26 | + | + | − | + | − | + | − | − | + | + |
| c27 | + | + | − | − | + | − | + | − | + | + |
| c28 | + | + | − | + | + | − | − | + | − | − |
| c29 | + | + | + | − | − | − | − | + | + | + |
| c30 | + | + | + | + | − | − | + | − | − | − |
| c31 | + | + | + | − | + | + | − | − | − | − |
| c32 | + | + | + | + | + | + | + | + | + | + |

Chia 2 buổi: `maps/half1/` (50 map) và `maps/half2/` (50 map); mỗi nửa cân bằng mọi yếu tố.
Sau khi đấu: `scorecard.py` (bảng điểm, có chiều TC4) và `factor_effects.py --manifest manifest.csv` (ảnh hưởng từng yếu tố).

# Bộ benchmark thiết kế — 90 map

16 tổ hợp × 5 seed địa hình + 10 map cơ sở kiểu BTC. Thiết kế 2^(8-4) độ phân giải IV: ảnh hưởng chính của mỗi yếu tố không lẫn với tương tác hai yếu tố. Sinh bằng `tools/profile/design_benchmark.py`.

| Yếu tố | Mức thấp (−1) | Mức cao (+1) |
|---|---|---|
| A. Xăng | 50 | 140 |
| B. Tỉ lệ đường bộ | 10 % | 48 % |
| C. Địa hình | rải đều | phân cụm |
| D. Số brand (32 quán) | 32 (mỗi quán 1 brand) | 16 (2 quán/brand) |
| F. Số xe | 4 | 7 |
| E. Kho mỗi quán | 1 phần | = số xe |
| G. Độ dài ngày (bước) | 55-80 | 90-140 |
| H. Ngưỡng đông/tắc | 1/2 (dễ tắc) | 4/8 (ít tắc) |

Map cơ sở: 32×32, 5 xe, 32 quán / 32 brand, kho 5, xăng 100, ngày 64-112 bước, ngưỡng 2/5 (giống họ map đề thật).

| Tổ hợp | A | B | C | D | F | E | G | H |
|---|---|---|---|---|---|---|---|---|
| c01 | − | − | − | − | − | − | − | − |
| c02 | − | − | − | + | + | + | − | + |
| c03 | − | − | + | − | + | + | + | − |
| c04 | − | − | + | + | − | − | + | + |
| c05 | − | + | − | − | − | + | + | + |
| c06 | − | + | − | + | + | − | + | − |
| c07 | − | + | + | − | + | − | − | + |
| c08 | − | + | + | + | − | + | − | − |
| c09 | + | − | − | − | + | − | + | + |
| c10 | + | − | − | + | − | + | + | − |
| c11 | + | − | + | − | − | + | − | + |
| c12 | + | − | + | + | + | − | − | − |
| c13 | + | + | − | − | + | + | − | − |
| c14 | + | + | − | + | − | − | − | + |
| c15 | + | + | + | − | − | − | + | − |
| c16 | + | + | + | + | + | + | + | + |

Chia 2 buổi: `maps/half1/` (45 map) và `maps/half2/` (45 map); mỗi tổ hợp có ít nhất 2 map ở mỗi nửa.
Mỗi map đấu 1 trận với cả 5 đội, thời gian ngày như thi thật. Sau đó: `scorecard.py` cho bảng điểm từng đội, `manifest.csv` để tính ảnh hưởng từng yếu tố lên từng đội.

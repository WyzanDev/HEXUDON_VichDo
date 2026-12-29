# Bộ map theo hạng đề BTC — họ khắt khe v1 — 20 map

Họ thông số ẩn: strict.

Sinh bằng `tools/profile/benchmark_btc_tiers.py` (seed0 310001). Tham số cố định theo bảng BTC (30/11/2026); điểm ván = hệ số đề × điểm hạng P..1. Thông số BTC không cho được rút ngẫu nhiên trong khuôn 5 map BTC chính thức + mock, mỗi hạng nửa họ official (bước 60–115, xăng 95–110, mỗi quán một loại) nửa họ mock (bước 59–255, xăng 68–526, loại/quán 0,5–0,8). Không chạy solver để gắn nhãn.

| Hạng | Kích thước | Ngày | Giây/ngày | Xe | Chọn xe (s) | Hệ số | Số map |
|---|---|---:|---:|---:|---:|---:|---:|
| easy | 14×14 | 5 | 60 | 4 | 60 | 1 | 5 |
| medium | 20×20 | 7 | 45 | 4 | 45 | 1.25 | 5 |
| hard | 26×26 | 8 | 45 | 5 | 45 | 1.5 | 5 |
| very_hard | 32×32 | 10 | 45 | 6 | 45 | 1.75 | 5 |

Thứ tự chơi: mỗi "vòng" 4 map easy → medium → hard → very_hard.

## So với đề BTC thật (min / trung vị / max)

| Đặc trưng | Bộ mới | BTC chính thức + mock |
|---|---|---|
| clust | 0.24 / 0.276 / 0.336 | 0.252 / 0.266 / 0.327 |
| plain% | 20 / 22.8 / 50.5 | 21 / 21.1 / 46.2 |
| road% | 20.4 / 32.7 / 37 | 24 / 34 / 34 |
| mount% | 12.8 / 18.2 / 21.7 | 14.9 / 19.9 / 20 |
| pond% | 11.8 / 23.5 / 28.3 | 14.9 / 25 / 25 |
| spots/100 cells | 2.73 / 3.18 / 3.7 | 2.67 / 3.12 / 3.33 |
| spots/brand | 1 / 1 / 1 | 1 / 1.25 / 2 |
| fuel | 68 / 74.5 / 79 | 68 / 161 / 526 |
| days | 5 / 7.5 / 10 | 7 / 10 / 10 |
| steps | 61.1 / 65.4 / 68.2 | 77 / 123 / 190 |
| busy | 1 / 3 / 5 | 1 / 3 / 5 |
| jam | 2 / 6.5 / 10 | 2 / 6 / 10 |
| cars | 4 / 4.5 / 6 | 4 / 5 / 6 |

| Map | Hạng | Họ | Hệ số | Xe | Quán/loại | Kho | Xăng | Bước | Busy/jam | Trần TC1/TC2/TC3 |
|---|---|---|---:|---:|---|---|---:|---|---|---|
| bs_01_easy | easy | strict | 1 | 4 | 7/7 | 3-4 | 68 | 62-66 | 2/7 | 7/35/130 |
| bs_02_medium | medium | strict | 1.25 | 4 | 13/13 | 3-4 | 75 | 61-69 | 3/8 | 13/91/301 |
| bs_03_hard | hard | strict | 1.5 | 5 | 25/25 | 4-5 | 68 | 62-67 | 4/10 | 25/200/896 |
| bs_04_very_hard | very_hard | strict | 1.75 | 6 | 29/29 | 5-6 | 78 | 60-67 | 1/6 | 29/290/1590 |
| bs_05_easy | easy | strict | 1 | 4 | 7/7 | 3-4 | 79 | 63-70 | 3/4 | 7/35/115 |
| bs_06_medium | medium | strict | 1.25 | 4 | 12/12 | 3-4 | 70 | 63-69 | 5/10 | 12/84/301 |
| bs_07_hard | hard | strict | 1.5 | 5 | 22/22 | 4-5 | 70 | 61-67 | 5/9 | 22/176/816 |
| bs_08_very_hard | very_hard | strict | 1.75 | 6 | 28/28 | 5-6 | 69 | 64-73 | 2/7 | 28/280/1500 |
| bs_09_easy | easy | strict | 1 | 4 | 6/6 | 3-4 | 69 | 60-67 | 1/2 | 6/30/110 |
| bs_10_medium | medium | strict | 1.25 | 4 | 12/12 | 3-4 | 72 | 64-70 | 5/6 | 12/84/308 |
| bs_11_hard | hard | strict | 1.5 | 5 | 22/22 | 4-5 | 77 | 64-68 | 5/8 | 22/176/800 |
| bs_12_very_hard | very_hard | strict | 1.75 | 6 | 28/28 | 5-6 | 69 | 59-62 | 2/5 | 28/280/1500 |
| bs_13_easy | easy | strict | 1 | 4 | 7/7 | 3-4 | 74 | 64-71 | 3/8 | 7/35/125 |
| bs_14_medium | medium | strict | 1.25 | 4 | 11/11 | 3-4 | 79 | 63-70 | 1/6 | 11/77/273 |
| bs_15_hard | hard | strict | 1.5 | 5 | 21/21 | 4-5 | 79 | 64-71 | 5/6 | 21/168/744 |
| bs_16_very_hard | very_hard | strict | 1.75 | 6 | 36/36 | 5-6 | 76 | 63-68 | 3/5 | 36/360/1980 |
| bs_17_easy | easy | strict | 1 | 4 | 6/6 | 3-4 | 72 | 59-65 | 1/7 | 6/30/100 |
| bs_18_medium | medium | strict | 1.25 | 4 | 14/14 | 3-4 | 75 | 60-65 | 3/7 | 14/98/329 |
| bs_19_hard | hard | strict | 1.5 | 5 | 21/21 | 4-5 | 77 | 64-67 | 1/2 | 21/168/760 |
| bs_20_very_hard | very_hard | strict | 1.75 | 6 | 35/35 | 5-6 | 77 | 61-71 | 1/4 | 35/350/1910 |

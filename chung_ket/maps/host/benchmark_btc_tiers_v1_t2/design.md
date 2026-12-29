# Bộ map theo hạng đề BTC v1 — bản thời gian t2

Giống hệt `maps/benchmark_btc_tiers_v1/` (địa hình, quán, xe, trọng số), chỉ đổi thời gian: easy 30 s/ngày + chọn xe 30 s (3 phút/map), very_hard 60 s/ngày + chọn xe 60 s (11 phút/map); medium/hard giữ 45/45. Bộ 40 map đấu thật: 4 h 27 phút 30 s.


Sinh bằng `tools/profile/benchmark_btc_tiers.py` (seed0 300001). Tham số cố định theo bảng BTC (30/11/2026); điểm ván = hệ số đề × điểm hạng P..1. Thông số BTC không cho được rút ngẫu nhiên trong khuôn 5 map BTC chính thức + mock, mỗi hạng nửa họ official (bước 60–115, xăng 95–110, mỗi quán một loại) nửa họ mock (bước 59–255, xăng 68–526, loại/quán 0,5–0,8). Không chạy solver để gắn nhãn.

| Hạng | Kích thước | Ngày | Giây/ngày | Xe | Chọn xe (s) | Hệ số | Số map |
|---|---|---:|---:|---:|---:|---:|---:|
| easy | 14×14 | 5 | 60 | 4 | 60 | 1 | 10 |
| medium | 20×20 | 7 | 45 | 4 | 45 | 1.25 | 10 |
| hard | 26×26 | 8 | 45 | 5 | 45 | 1.5 | 10 |
| very_hard | 32×32 | 10 | 45 | 6 | 45 | 1.75 | 10 |

Thứ tự chơi: mỗi "vòng" 4 map easy → medium → hard → very_hard.

## So với đề BTC thật (min / trung vị / max)

| Đặc trưng | Bộ mới | BTC chính thức + mock |
|---|---|---|
| clust | 0.235 / 0.268 / 0.338 | 0.252 / 0.266 / 0.327 |
| plain% | 18.4 / 23 / 50.1 | 21 / 21.1 / 46.2 |
| road% | 20.6 / 33 / 37.2 | 24 / 34 / 34 |
| mount% | 12.5 / 17.9 / 23.5 | 14.9 / 19.9 / 20 |
| pond% | 12.8 / 23.1 / 27.6 | 14.9 / 25 / 25 |
| spots/100 cells | 2.73 / 3.08 / 3.7 | 2.67 / 3.12 / 3.33 |
| spots/brand | 1 / 1.13 / 2 | 1 / 1.25 / 2 |
| fuel | 84 / 109 / 508 | 68 / 161 / 526 |
| days | 5 / 7.5 / 10 | 7 / 10 / 10 |
| steps | 74 / 120 / 201 | 77 / 123 / 190 |
| busy | 1 / 3.5 / 5 | 1 / 3 / 5 |
| jam | 2 / 7 / 10 | 2 / 6 / 10 |
| cars | 4 / 4.5 / 6 | 4 / 5 / 6 |

| Map | Hạng | Họ | Hệ số | Xe | Quán/loại | Kho | Xăng | Bước | Busy/jam | Trần TC1/TC2/TC3 |
|---|---|---|---:|---:|---|---|---:|---|---|---|
| bt_01_easy | easy | official | 1 | 4 | 7/7 | 3-4 | 97 | 80-109 | 5/9 | 7/35/125 |
| bt_02_medium | medium | mock | 1.25 | 4 | 12/7 | 3-4 | 170 | 104-235 | 4/10 | 7/49/287 |
| bt_03_hard | hard | official | 1.5 | 5 | 21/21 | 4-5 | 109 | 65-101 | 3/4 | 21/168/768 |
| bt_04_very_hard | very_hard | mock | 1.75 | 6 | 30/20 | 5-6 | 296 | 127-211 | 5/8 | 20/200/1640 |
| bt_05_easy | easy | official | 1 | 4 | 7/7 | 3-4 | 98 | 72-94 | 1/3 | 7/35/130 |
| bt_06_medium | medium | mock | 1.25 | 4 | 13/7 | 3-4 | 204 | 117-239 | 4/10 | 7/49/322 |
| bt_07_hard | hard | official | 1.5 | 5 | 23/23 | 4-5 | 97 | 67-102 | 1/4 | 23/184/840 |
| bt_08_very_hard | very_hard | mock | 1.75 | 6 | 30/23 | 5-6 | 307 | 132-238 | 5/9 | 23/230/1670 |
| bt_09_easy | easy | mock | 1 | 4 | 6/3 | 3-4 | 84 | 124-182 | 2/6 | 3/15/110 |
| bt_10_medium | medium | mock | 1.25 | 4 | 13/9 | 3-4 | 163 | 117-198 | 4/8 | 9/63/322 |
| bt_11_hard | hard | mock | 1.5 | 5 | 25/14 | 4-5 | 96 | 90-204 | 3/7 | 14/112/864 |
| bt_12_very_hard | very_hard | mock | 1.75 | 6 | 34/25 | 5-6 | 308 | 75-250 | 5/7 | 25/250/1860 |
| bt_13_easy | easy | mock | 1 | 4 | 7/4 | 3-4 | 183 | 120-239 | 4/8 | 4/20/125 |
| bt_14_medium | medium | official | 1.25 | 4 | 12/12 | 3-4 | 95 | 90-112 | 5/7 | 12/84/301 |
| bt_15_hard | hard | official | 1.5 | 5 | 23/23 | 4-5 | 109 | 70-96 | 1/2 | 23/184/832 |
| bt_16_very_hard | very_hard | official | 1.75 | 6 | 32/32 | 5-6 | 103 | 74-95 | 4/8 | 32/320/1770 |
| bt_17_easy | easy | official | 1 | 4 | 6/6 | 3-4 | 100 | 71-104 | 5/9 | 6/30/105 |
| bt_18_medium | medium | mock | 1.25 | 4 | 11/6 | 3-4 | 393 | 125-183 | 5/9 | 6/42/273 |
| bt_19_hard | hard | mock | 1.5 | 5 | 19/15 | 4-5 | 121 | 69-233 | 1/2 | 15/120/712 |
| bt_20_very_hard | very_hard | official | 1.75 | 6 | 31/31 | 5-6 | 97 | 75-103 | 3/6 | 31/310/1750 |
| bt_21_easy | easy | mock | 1 | 4 | 6/4 | 3-4 | 381 | 105-179 | 2/8 | 4/20/105 |
| bt_22_medium | medium | mock | 1.25 | 4 | 11/6 | 3-4 | 508 | 101-185 | 3/4 | 6/42/266 |
| bt_23_hard | hard | mock | 1.5 | 5 | 25/17 | 4-5 | 215 | 128-245 | 4/9 | 17/136/912 |
| bt_24_very_hard | very_hard | mock | 1.75 | 6 | 28/21 | 5-6 | 343 | 96-201 | 4/10 | 21/210/1530 |
| bt_25_easy | easy | mock | 1 | 4 | 6/4 | 3-4 | 428 | 114-242 | 5/10 | 4/20/105 |
| bt_26_medium | medium | official | 1.25 | 4 | 14/14 | 3-4 | 95 | 69-91 | 4/8 | 14/98/308 |
| bt_27_hard | hard | official | 1.5 | 5 | 21/21 | 4-5 | 98 | 61-87 | 4/6 | 21/168/768 |
| bt_28_very_hard | very_hard | official | 1.75 | 6 | 36/36 | 5-6 | 109 | 65-88 | 3/7 | 36/360/1960 |
| bt_29_easy | easy | mock | 1 | 4 | 6/4 | 3-4 | 361 | 133-167 | 1/4 | 4/20/110 |
| bt_30_medium | medium | official | 1.25 | 4 | 14/14 | 3-4 | 98 | 79-114 | 3/4 | 14/98/336 |
| bt_31_hard | hard | mock | 1.5 | 5 | 21/12 | 4-5 | 358 | 90-213 | 4/6 | 12/96/752 |
| bt_32_very_hard | very_hard | official | 1.75 | 6 | 33/33 | 5-6 | 101 | 61-113 | 1/5 | 33/330/1830 |
| bt_33_easy | easy | official | 1 | 4 | 6/6 | 3-4 | 106 | 67-97 | 2/7 | 6/30/95 |
| bt_34_medium | medium | official | 1.25 | 4 | 12/12 | 3-4 | 99 | 71-92 | 1/6 | 12/84/308 |
| bt_35_hard | hard | official | 1.5 | 5 | 20/20 | 4-5 | 105 | 62-93 | 3/8 | 20/160/728 |
| bt_36_very_hard | very_hard | mock | 1.75 | 6 | 30/16 | 5-6 | 133 | 84-218 | 4/9 | 16/160/1580 |
| bt_37_easy | easy | official | 1 | 4 | 6/6 | 3-4 | 104 | 74-88 | 3/9 | 6/30/95 |
| bt_38_medium | medium | official | 1.25 | 4 | 11/11 | 3-4 | 96 | 70-93 | 1/2 | 11/77/266 |
| bt_39_hard | hard | mock | 1.5 | 5 | 22/15 | 4-5 | 401 | 101-231 | 3/7 | 15/120/824 |
| bt_40_very_hard | very_hard | official | 1.75 | 6 | 35/35 | 5-6 | 110 | 71-110 | 4/10 | 35/350/1970 |

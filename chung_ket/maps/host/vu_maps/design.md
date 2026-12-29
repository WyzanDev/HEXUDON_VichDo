# Bộ map theo họ — 18 map

Mục đích: giúp đội vu cải thiện solver. Bằng chứng (Khám sức khỏe v2, 23/11, vu cùng luc và huy): tổ hợp c10 vu thua rõ cả 3/3 seed (TC2 hụt 11, 31, 18 so với đội tốt nhất); vu thua rõ 8/48 map khi 8-10 ngày (so với 1/48 khi 4-6 ngày) và 8/48 khi mỗi loại 1 quán (so với 1/48 khi 3 quán). Tổ hợp c12, c32, c16: vu đứng nhất cả 3/3 seed (hơn 2-18 TC3 khi hòa TC2). Cách dùng: giữ nguyên bộ 18 map và phiên bản luc, huy trong mọi vòng sửa; vòng đầu cho 6 map c10 đấu 2 lần để đo dao động của vu; so khoảng hụt TC2/TC3 của vu với đội tốt nhất trước và sau khi sửa.

Sinh bằng `tools/profile/family_maps.py` từ bộ thiết kế v2 (cùng trình sinh, cùng cách đặt thời gian ngày 5–60 s và thời gian chọn xe 5–60 s), mỗi map một seed địa hình mới chưa dùng trong bộ v2.

| Vai trò | Họ | Số map | Yếu tố cố định |
|---|---|---:|---|
| yeu | c10 | 6 | đủ 10 yếu tố của tổ hợp c10: Xăng 50; Tỉ lệ đường bộ 48 %; Địa hình rải đều; Kích thước lớn 640-1024 ô (32×32, 24×32, 20×32…), 36 quán; Quán cùng loại mỗi loại 1 quán; Số xe 4; Kho mỗi quán = số xe; Độ dài ngày (bước) 90-140; Ngưỡng đông/tắc 1/2 (dễ tắc); Số ngày 8-10 |
| yeu | KpDm | 6 | Số ngày 8-10; Quán cùng loại mỗi loại 1 quán (các yếu tố còn lại cân bằng ngẫu nhiên) |
| manh | c12 | 2 | đủ 10 yếu tố của tổ hợp c12: Xăng 50; Tỉ lệ đường bộ 48 %; Địa hình rải đều; Kích thước lớn 640-1024 ô (32×32, 24×32, 20×32…), 36 quán; Quán cùng loại mỗi loại 3 quán; Số xe 7; Kho mỗi quán = số xe; Độ dài ngày (bước) 55-80; Ngưỡng đông/tắc 4/8 (ít tắc); Số ngày 4-6 |
| manh | c32 | 2 | đủ 10 yếu tố của tổ hợp c32: Xăng 140; Tỉ lệ đường bộ 48 %; Địa hình phân cụm; Kích thước lớn 640-1024 ô (32×32, 24×32, 20×32…), 36 quán; Quán cùng loại mỗi loại 3 quán; Số xe 7; Kho mỗi quán = số xe; Độ dài ngày (bước) 90-140; Ngưỡng đông/tắc 4/8 (ít tắc); Số ngày 8-10 |
| manh | c16 | 2 | đủ 10 yếu tố của tổ hợp c16: Xăng 50; Tỉ lệ đường bộ 48 %; Địa hình phân cụm; Kích thước lớn 640-1024 ô (32×32, 24×32, 20×32…), 36 quán; Quán cùng loại mỗi loại 3 quán; Số xe 4; Kho mỗi quán 1 phần; Độ dài ngày (bước) 55-80; Ngưỡng đông/tắc 1/2 (dễ tắc); Số ngày 8-10 |

| Map | Kích thước | Quán/loại | Xe | Xăng | Kho | Ngày | Bước/ngày | Giây/ngày | Chọn xe |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| vu_yeu_c10_01 | 32x20 | 36/36 | 4 | 50 | 4 | 8 | 96-135 | 59.5 53.5 20.5 36.5 60 23 36.5 7.5 | 28.5 |
| vu_yeu_c10_02 | 24x32 | 36/36 | 4 | 50 | 4 | 8 | 93-138 | 21 31.5 57 15 6.5 42.5 23 40 | 6 |
| vu_yeu_c10_03 | 32x24 | 36/36 | 4 | 50 | 4 | 9 | 97-139 | 59 6.5 57.5 37.5 56.5 29 7 38.5 9 | 50 |
| vu_yeu_c10_04 | 32x32 | 36/36 | 4 | 50 | 4 | 10 | 95-139 | 58 31.5 14.5 20.5 38.5 22.5 6 11 50.5 54 | 56.5 |
| vu_yeu_c10_05 | 20x32 | 36/36 | 4 | 50 | 4 | 8 | 96-133 | 6 40.5 51.5 39.5 7.5 32 57 40 | 42 |
| vu_yeu_c10_06 | 32x20 | 36/36 | 4 | 50 | 4 | 8 | 93-139 | 40 29.5 56.5 9.5 17 55.5 5.5 8.5 | 35.5 |
| vu_yeu_KpDm_01 | 24x32 | 36/36 | 7 | 140 | 1 | 8 | 93-138 | 44 22.5 31.5 18 32 14.5 6.5 59.5 | 45 |
| vu_yeu_KpDm_02 | 12x24 | 18/18 | 7 | 50 | 7 | 8 | 90-136 | 20.5 7.5 16 48.5 58.5 57 26.5 50 | 38 |
| vu_yeu_KpDm_03 | 8x32 | 18/18 | 4 | 140 | 4 | 9 | 59-79 | 12 14.5 33.5 58.5 6.5 16 31.5 21.5 48 | 11.5 |
| vu_yeu_KpDm_04 | 10x28 | 18/18 | 4 | 140 | 4 | 9 | 61-73 | 56 7.5 56.5 15 32.5 55 25 49.5 36 | 15 |
| vu_yeu_KpDm_05 | 32x20 | 36/36 | 4 | 50 | 1 | 8 | 95-134 | 16 29 36 50.5 6.5 35.5 58.5 49.5 | 24 |
| vu_yeu_KpDm_06 | 32x24 | 36/36 | 7 | 50 | 1 | 8 | 55-79 | 43 25.5 18.5 23.5 7 55.5 5.5 35 | 52.5 |
| vu_manh_c12_01 | 32x24 | 36/12 | 7 | 50 | 7 | 5 | 55-72 | 32.5 57 16.5 5 43 | 10.5 |
| vu_manh_c12_02 | 32x32 | 36/12 | 7 | 50 | 7 | 5 | 57-77 | 32.5 41 55.5 7.5 46 | 57.5 |
| vu_manh_c32_01 | 32x20 | 36/12 | 7 | 140 | 7 | 10 | 109-137 | 7 49 7 29.5 10 16 41.5 56.5 14 49.5 | 22.5 |
| vu_manh_c32_02 | 20x32 | 36/12 | 7 | 140 | 7 | 9 | 98-140 | 11.5 58.5 26.5 34 8 7.5 13 56 57.5 | 20 |
| vu_manh_c16_01 | 28x28 | 36/12 | 4 | 50 | 1 | 10 | 57-76 | 55 7.5 30 18.5 40.5 29.5 51.5 30 52 35.5 | 39 |
| vu_manh_c16_02 | 32x24 | 36/12 | 4 | 50 | 1 | 10 | 55-78 | 55.5 35 38 44.5 13 55 16.5 5 57 32 | 31 |

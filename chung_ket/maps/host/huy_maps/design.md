# Bộ map theo họ — 16 map

Mục đích: giúp đội huy cải thiện solver. Bằng chứng (Khám sức khỏe v2, 23/11, huy cùng luc và vu): huy thua rõ về chất lượng ở 33/100 map và không hơn rõ đội tốt nhất ở map nào. Hai kiểu yếu: (1) thua TC2 ở map lớn, xăng 50, mỗi loại 1 quán: tổ hợp c10 thua 3/3 seed (hụt 24, 10, 35 TC2); thua TC2 ≥ 5 ở 7/48 map xăng 50 (so với 1/48 xăng 140), 7/48 map lớn (1/48 map nhỏ), 7/48 khi mỗi loại 1 quán (1/48 khi 3 quán). (2) thua TC3 khi hòa TC2 ở map lớn, kho = số xe: c08 hụt 147/114/39, c12 hụt 89/97/55 TC3; thua rõ ở 25/48 map lớn (6/48 map nhỏ) và 23/48 khi kho = số xe (8/48 khi kho 1). Điểm mạnh duy nhất là tốc độ (TC4) trên map mà cả 3 đội hòa TC1-3: map nhỏ, kho 1 phần; c07 hòa 3/3 seed và huy đứng nhất 2/3. Cách dùng: giữ nguyên bộ 16 map và phiên bản luc, vu qua các vòng sửa; 12 map yếu phải giảm khoảng hụt, 4 map mạnh phải vẫn hòa TC1-3 và vẫn nộp nhanh.

Sinh bằng `tools/profile/family_maps.py` từ bộ thiết kế v2 (cùng trình sinh, cùng cách đặt thời gian ngày 5–60 s và thời gian chọn xe 5–60 s), mỗi map một seed địa hình mới chưa dùng trong bộ v2.

| Vai trò | Họ | Số map | Yếu tố cố định |
|---|---|---:|---|
| yeu | c10 | 3 | đủ 10 yếu tố của tổ hợp c10: Xăng 50; Tỉ lệ đường bộ 48 %; Địa hình rải đều; Kích thước lớn 640-1024 ô (32×32, 24×32, 20×32…), 36 quán; Quán cùng loại mỗi loại 1 quán; Số xe 4; Kho mỗi quán = số xe; Độ dài ngày (bước) 90-140; Ngưỡng đông/tắc 1/2 (dễ tắc); Số ngày 8-10 |
| yeu | AmJpDm | 3 | Xăng 50; Kích thước lớn 640-1024 ô (32×32, 24×32, 20×32…), 36 quán; Quán cùng loại mỗi loại 1 quán (các yếu tố còn lại cân bằng ngẫu nhiên) |
| yeu | c08 | 2 | đủ 10 yếu tố của tổ hợp c08: Xăng 50; Tỉ lệ đường bộ 10 %; Địa hình phân cụm; Kích thước lớn 640-1024 ô (32×32, 24×32, 20×32…), 36 quán; Quán cùng loại mỗi loại 3 quán; Số xe 7; Kho mỗi quán = số xe; Độ dài ngày (bước) 90-140; Ngưỡng đông/tắc 1/2 (dễ tắc); Số ngày 4-6 |
| yeu | c12 | 2 | đủ 10 yếu tố của tổ hợp c12: Xăng 50; Tỉ lệ đường bộ 48 %; Địa hình rải đều; Kích thước lớn 640-1024 ô (32×32, 24×32, 20×32…), 36 quán; Quán cùng loại mỗi loại 3 quán; Số xe 7; Kho mỗi quán = số xe; Độ dài ngày (bước) 55-80; Ngưỡng đông/tắc 4/8 (ít tắc); Số ngày 4-6 |
| yeu | JpEp | 2 | Kích thước lớn 640-1024 ô (32×32, 24×32, 20×32…), 36 quán; Kho mỗi quán = số xe (các yếu tố còn lại cân bằng ngẫu nhiên) |
| manh | c07 | 2 | đủ 10 yếu tố của tổ hợp c07: Xăng 50; Tỉ lệ đường bộ 10 %; Địa hình phân cụm; Kích thước nhỏ ~250 ô (8×32, 12×24, 16×16…), 18 quán; Quán cùng loại mỗi loại 3 quán; Số xe 7; Kho mỗi quán 1 phần; Độ dài ngày (bước) 55-80; Ngưỡng đông/tắc 4/8 (ít tắc); Số ngày 8-10 |
| manh | EmJm | 2 | Kho mỗi quán 1 phần; Kích thước nhỏ ~250 ô (8×32, 12×24, 16×16…), 18 quán (các yếu tố còn lại cân bằng ngẫu nhiên) |

| Map | Kích thước | Quán/loại | Xe | Xăng | Kho | Ngày | Bước/ngày | Giây/ngày | Chọn xe |
|---|---|---|---:|---:|---:|---:|---|---|---:|
| huy_yeu_c10_01 | 32x32 | 36/36 | 4 | 50 | 4 | 8 | 91-127 | 51 60 42 57.5 45 32 7 46.5 | 35 |
| huy_yeu_c10_02 | 32x24 | 36/36 | 4 | 50 | 4 | 10 | 93-140 | 40 21 49.5 59.5 6 22 53.5 59.5 15.5 34 | 30 |
| huy_yeu_c10_03 | 32x24 | 36/36 | 4 | 50 | 4 | 10 | 98-137 | 14 33 7 17 56 41.5 25 44.5 17 45.5 | 17.5 |
| huy_yeu_AmJpDm_01 | 28x28 | 36/36 | 7 | 50 | 7 | 4 | 57-77 | 7 55.5 51.5 8 | 8 |
| huy_yeu_AmJpDm_02 | 32x32 | 36/36 | 4 | 50 | 1 | 5 | 92-109 | 16 22 55 7 42.5 | 13 |
| huy_yeu_AmJpDm_03 | 32x20 | 36/36 | 7 | 50 | 7 | 9 | 57-70 | 37.5 30 60 29 38.5 49.5 13 50.5 7.5 | 19.5 |
| huy_yeu_c08_01 | 32x20 | 36/12 | 7 | 50 | 7 | 5 | 95-133 | 58.5 7 13 20.5 44.5 | 49 |
| huy_yeu_c08_02 | 28x28 | 36/12 | 7 | 50 | 7 | 6 | 95-120 | 35.5 5.5 6 56.5 24 29 | 59 |
| huy_yeu_c12_01 | 32x24 | 36/12 | 7 | 50 | 7 | 4 | 59-80 | 42 56 7.5 45 | 27.5 |
| huy_yeu_c12_02 | 20x32 | 36/12 | 7 | 50 | 7 | 6 | 55-78 | 55 33 55 22 5 25 | 45.5 |
| huy_yeu_JpEp_01 | 32x20 | 36/12 | 4 | 50 | 4 | 5 | 99-133 | 8 18.5 27 18 57.5 | 50.5 |
| huy_yeu_JpEp_02 | 28x28 | 36/36 | 7 | 140 | 7 | 10 | 55-80 | 6.5 35.5 56 55.5 48.5 19 7 20.5 21.5 50 | 36 |
| huy_manh_c07_01 | 32x8 | 18/6 | 7 | 50 | 1 | 9 | 55-80 | 33.5 36 43.5 55.5 26 11 16 5.5 57.5 | 40 |
| huy_manh_c07_02 | 32x8 | 18/6 | 7 | 50 | 1 | 9 | 55-76 | 48.5 20.5 5.5 40.5 40 57 13 52.5 18.5 | 24.5 |
| huy_manh_EmJm_01 | 16x16 | 18/18 | 7 | 50 | 1 | 8 | 111-135 | 40.5 5.5 27 21 58.5 33 6.5 21 | 9 |
| huy_manh_EmJm_02 | 8x32 | 18/6 | 4 | 140 | 1 | 4 | 63-78 | 55.5 6 30 39 | 55 |

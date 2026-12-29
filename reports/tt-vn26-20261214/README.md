# IUH.Vichdo còn hụt TC2 khi thêm dự báo traffic và beam search

**Kết luận ngày 14/12/2026 — REJECTED. Giữ bản HEXA4U + ALNS + trọng tài 09/12.** Ứng viên giảm sai số dự báo nhưng hụt thêm 2 TC2 trong lượt đo này. Nó vi phạm [tiêu chí đã chốt](PLAN.md) trên M13-G4 và M15-G3. Mức chênh nhỏ sau một lượt chưa đủ để kết luận beam hoặc dự báo luôn bất lợi. Bản thi và cấu hình đang dùng giữ nguyên.

[Điểm từng map, từng ngày và mã loại thiếu](RESULTS.md) · [Cận thời gian từng ngày](BOUNDS.md) · [Cách chạy và giới hạn](METHOD.md) · [Mã ứng viên](../../experiments/tt_vn26/candidate.py) · [30 trận](../../artifacts/tt-vn26-20261214/paired-final/summary.json) · [Kiểm tra quyết định](audit.json)

## Kết quả trên 15 map

| Chỉ số | Bản cũ | Dự báo + beam |
|---|---:|---:|
| Map lấy đủ TC1 | 15/15 | 15/15 |
| Tổng TC2 trên trần lý thuyết | 3.031/3.078 | 3.029/3.078 |
| Số loại thiếu cộng dồn qua các ngày | 47 | 49 |
| Map lấy đủ TC2 | 8/15 | 8/15 |
| Ngày thiếu ít nhất một loại | 24/122 | 24/122 |
| Tổng TC3 | 5.173 | 5.143 |

Tổng giúp đo lượng hụt. Thứ hạng được so từng trận theo TC1, sau đó TC2 rồi TC3. Bản mới tăng TC2 ở **M20-G3** (191 → 192), giảm ở **M13-G4** (319 → 317) và **M15-G3** (318 → 317), hòa 12 map còn lại. Tính đủ ba tiêu chí, bản mới thắng 4, hòa 1, thua 10 so với bản cũ. Đây là so sánh nội bộ. Hai bản cùng hụt trên đúng bảy map.

| Map | TC2 tối đa theo số loại | Thiếu cũ | Thiếu mới | Trong đó ít nhất bao nhiêu điểm bản mới đã không thể lấy từ đầu ngày |
|---|---:|---:|---:|---:|
| M13-G4 | 320 | 1 | 3 | 2 |
| M15-G3 | 320 | 2 | 3 | 2 |
| M19-G4 | 320 | 3 | 3 | 2 |
| M20-G1 | 126 | 1 | 1 | 0 |
| M20-G2 | 126 | 11 | 11 | 7 |
| M20-G3 | 208 | 17 | 16 | 14 |
| M20-G4 | 208 | 12 | 12 | 2 |

## Điều gì đang giới hạn TC2?

**Vị trí xe và đường lúc sáng.** Với từng ngày hụt, giữ nguyên đường, số bước, vị trí và vai trò, cho xe chạy không giới hạn xăng. [Phép tính cận](BOUNDS.md) cho thấy bản mới có 17/24 ngày không thể lấy hết loại. Ít nhất 29/49 điểm đã nằm ngoài tầm với từ đầu ngày, kể cả 14/16 điểm thiếu trên M20-G3. Bản cũ cũng có tối thiểu 29/47 điểm như vậy trên 16 ngày. Phần chênh tới cận có thể vẫn bị giới hạn bởi xăng và tiếp tế. Thay đổi cách kết thúc ngày trước có thể thay đổi cận.

**Dự báo.** Tính lại cả hai cách dự báo trên cùng trạng thái và tải của bản mới. Trên 8.831 lượt xe rời ô đường trong các ngày kế tiếp, tổng sai số tuyệt đối về số bước giảm từ 3.003 xuống 1.633, tương đương 45,6%. Sai số giảm ở 14/15 map. Trên tất cả 25.798 ô đường tính gộp theo ngày, số lần dự báo sai mức tắc giảm từ 3.976 xuống 2.495. Dự báo chỉ cấp dữ liệu cho beam và trọng tài tính ngày mai. Hai solver vẫn sinh tuyến ban đầu bằng mô hình sẵn có.

**Beam và trọng tài.** Trên 107 ngày có ngày tiếp theo, beam thử 8.437 biến thể đuôi tuyến, 2.684 vượt qua bộ lọc. Trọng tài xét ứng viên beam ở 86 ngày và chọn 10 lần. Cả 86 ứng viên đều không tăng số loại ngay hôm đó so với đề xuất gốc tốt nhất. Lợi ích kỳ vọng nằm ở vị trí ngày sau. Beam chiếm một trong hai suất, đồng thời hai solver có ít thời gian hơn để lập tuyến ban đầu. Một lượt ghép chung chưa tách được ảnh hưởng của từng thay đổi.

Trong 24 ngày bản mới hụt, chỉ một lần một đề xuất gốc lấy được nhiều loại hơn ngay hôm đó. Ngày 5 M20-G3, trọng tài chọn ALNS dự kiến 23 + 25 thay vì HEXA4U 24 + 22. Hai ngày thực tế của nhánh được chọn đạt 23 + 25. Điểm thực tế khi chọn nhánh còn lại vẫn chưa biết. Trên M20-G4, bản mới dẫn 4 TC2 sau ngày 6 rồi hụt 5 và 4 loại trong hai ngày cuối, mất hết lợi thế.

**Độ bền của tuyến ngày sau.** Thử lại hai tuyến ngày sau đã lưu từ hôm trước cho mỗi ngày hụt, giữ các lần di chuyển và chờ giữa đường, chỉ co giãn đoạn chờ cuối cho khớp đường mô phỏng. Với nhánh đã chọn, 43/48 tuyến của bản mới và 47/48 tuyến của bản cũ vượt số bước. Thử cả phương án còn lại, tính lại tải theo đúng phương án đó, có 82/96 tuyến mới vượt bước, 2 không qua kiểm tra và 12 hợp lệ. Không tuyến hợp lệ nào trong phép thử này tăng tổng TC2 hai ngày so với thực tế. [Dữ liệu kiểm tra](audit.json) nằm ở mục `misses[].finalists`. Khi thi, solver lập lại kế hoạch vào sáng hôm sau. Các lần vượt bước này chỉ xảy ra khi cố dùng lại tuyến dự kiến.

## Hướng thử tiếp theo

1. Tách thử dự báo riêng với đủ hai đề xuất gốc. Đo lại trên cả 15 map với cùng chi phí thời gian, ưu tiên M13-G4, M15-G3 và nhóm M20. Đây là cách kiểm tra dự báo tốt hơn có chuyển thành điểm khi cả hai solver giữ suất hay không.
2. Trên M20-G3, cho beam tìm cách bố trí nhiều xe từ ngày trước, ưu tiên phủ các loại khó tới trong **cả ngày sau** dưới vài kịch bản tắc đường. Dùng cận theo thời gian để loại sớm trạng thái quá kém rồi kiểm tra lại xăng và xe bồn. Bản đã thử chỉ sửa 13 bước cuối và ước lượng 16 bước đầu ngày kế.
3. Trên M20-G4, tìm riêng lịch tiếp xăng và tuyến ngày 7–8. Bản mới lấy 21/26 và 22/26, cận khi bỏ giới hạn xăng là 25 và 26. Đây là nơi nên kiểm tra khả năng sửa trong ngày.

## Phạm vi và kiểm chứng

- [Hai ZIP](../tc2-20261214/README.md) không có replay trận quốc gia của IUH.Vichdo. Dùng đủ 15 map gốc, đối thủ HEXA4U mô phỏng theo lịch cố định, cùng xe và seed cho mỗi cặp. Tải do đội mình, vị trí và xăng được tính lại riêng. Đối thủ không đổi tuyến theo ta. Mô hình đối thủ cùng họ với mô hình dự báo. Cách tính lượt chiếm đường theo HEXA4U còn cần xác nhận bằng log BTC. Không thể suy ra kết quả đối đầu thật.
- [Kiểm lại 15 cặp](../../artifacts/tt-vn26-20261214/verified.log) đủ 244 ngày, [đối thủ](../../artifacts/tt-vn26-20261214/ghosts-verified.log) đủ 15 trận tham chiếu. [Kiểm tra trọng tài](../../artifacts/tt-vn26-20261214/audit.log) gồm 488 đề xuất gốc và 856 tuyến ngày kế. Dự báo chạy được 107/107 lần. Một trong 401 lần mô phỏng đội mẫu có cờ `cut` ở M15-G3 ngày 3, vẫn lấy được phương án hoàn chỉnh. Không có lỗi gửi lệnh hoặc quá hạn tiến trình trọng tài trong 30 trận hợp lệ.
- M13-G1 có khóa tên quán làm ALNS gốc báo lỗi ngày đầu. Giữ [lần lỗi](../../artifacts/tt-vn26-20261214/paired-01/summary.json), đo lại [cả cặp](../../artifacts/tt-vn26-20261214/repair/summary.json) sau khi chỉ bỏ tên lúc truyền cho hai bộ giải. Cả hai đạt 138/138. [Phương pháp](METHOD.md) ghi cách chuyển đổi. Đã đối chiếu các map từng byte và kiểm tra 19 tệp trọng tài, solver với gói PROCON_TT.
- Thời gian lập kế hoạch kèm kiểm tra mỗi ngày ở phân vị 95 và tối đa là 9,79 và 10,04 giây cho bản cũ, 9,60 và 9,96 giây cho bản mới. Chạy tuần tự với tham số 7 giây danh nghĩa, tối đa 4 map song song. Chưa kiểm tra deadline thi trên hai máy. Mỗi map một cặp, tìm kiếm phụ thuộc đồng hồ. Không lặp xác nhận do đã giảm TC2 trên hai map.
- [11 kiểm thử riêng](../../artifacts/tt-vn26-20261214/test-tt.log) đạt, gồm so cận với vét cạn trên 100 bộ nhỏ. [Toàn bộ kiểm thử](../../artifacts/tt-vn26-20261214/pytest-final.log) có 332 đạt, 3 bỏ qua. Đường dẫn replay mặc định [thiếu tệp](../../artifacts/tt-vn26-20261214/baseline-verification.log), đã dùng bản lưu `baseline-v1-seed20261108` của cùng trận và [xác minh 10 ngày, 1.726 khung hình, 4 xe](../../artifacts/tt-vn26-20261214/baseline-v1-verified.log).

## Nhật ký nguồn lực

Ngày 14/12/2026, khoảng 15h28–15h47 giờ Việt Nam. Một ứng viên, 30 trận hợp lệ và một lần dừng sau ngày đầu của đối chứng. Lượt đầu mất 599,93 giây, cặp M13-G1 mất 106,07 giây và chạy chồng một phần. Trước đo đã thử hai nhánh ngày đầu M20-G2 và hiệu chỉnh ngân sách dự báo thử từ 0,35 lên 1 giây khi thời gian quá ngắn. Không đổi thuật toán sau khi thấy điểm. Sol High phụ trách dự báo, beam và cận, Sol Medium phụ trách đối thủ và kiểm thử. Phiên chính tích hợp, đo, đối chiếu và quyết định. Không có thông tin xác nhận mức suy luận của phiên chính hoặc mức dùng trước và sau trong cửa sổ 5 giờ và tuần. Không xin tăng quyền, không dùng máy chủ thi.

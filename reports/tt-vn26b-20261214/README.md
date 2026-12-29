# IUH.Vichdo · Dự báo traffic riêng và beam tối ưu vị trí cho ngày kế tiếp

**Giữ bản thi HEXA4U + ALNS + trọng tài 09/12.** Cả hai biến thể còn mất TC2 và đều giảm điểm ở ít nhất một map so với đối chứng cùng lượt. Kết luận sàng lọc cho cả B và C là **REJECTED**. Chưa có bằng chứng cải thiện ổn định để thay gói thi.

[Điểm 15 map, từng ngày và mã loại bị hụt](RESULTS.md) · [Cách đo và lệnh tái lập](METHOD.md) · [Tiêu chí đã chốt trước khi chạy](PLAN.md) · [Dữ liệu tổng hợp](../../artifacts/tt-vn26b-20261214/comparison.json) · [Mã thử nghiệm](../../experiments/tt_vn26b/)

## Kết quả ghép cặp

Các tệp thi có 15 map tĩnh. Do thiếu lịch sử hành động thật của IUH.Vichdo và các đội khác, cả hai lượt dùng cùng đối thủ mô phỏng cố định, seed 20261214. Sau mỗi ngày, tính lại tải đường theo lệnh của từng bản và các đối thủ đó. Solver không được xem trước lệnh, vị trí hoặc tải ngày sau. Đây là kết quả offline trên map thi, chưa thể suy ra điểm vòng quốc gia.

| Lượt và phiên bản | TC1 / TC2 / TC3 | Hụt TC2 trên trần 3.078 | Ngày hụt / 122 | Map đủ TC2 / 15 | Đổi TC2 so với đối chứng |
|---|---:|---:|---:|---:|---:|
| A1 · Bản thi, lượt 1 | 367 / 3.024 / 5.140 | 54 | 26 | 9 | — |
| B · Thêm dự báo | 367 / 3.026 / 5.154 | 52 | 26 | 8 | **+2** |
| A2 · Bản thi, lượt 2 | 367 / 3.029 / 5.180 | 49 | 23 | 8 | — |
| C · Dự báo và beam cả ngày sau | 367 / 3.028 / 5.119 | 50 | 22 | 8 | **−1** |

TC1 đạt trần ở tất cả các trận. TC2 cộng số loại khác nhau đã lấy từng ngày. TC3 là tổng số phần. Trần TC2 chỉ xét số loại có hàng, chưa tính khả năng di chuyển. Tổng trên 15 map dùng để đo lượng hụt. Để so thắng thua, xét lần lượt TC1, TC2, TC3 trên từng map.

- **Dự báo riêng** tăng TC2 ở M19-G4 (+2), M20-G2 (+1), M20-G3 (+1), M20-G4 (+2), giảm ở M20-G1 (−4) và hòa 10 map còn lại. Tính đủ ba tiêu chí, thắng 10, hòa 1, thua 4. M20-G1 từ đủ xuống thiếu khiến số map lấy trọn TC2 giảm một.
- **Dự báo và beam** tăng ở M15-G3 (+1), M19-G4 (+1), M20-G1 (+1), M20-G3 (+3), giảm ở M20-G4 (−7) và hòa 10 map. Tính đủ ba tiêu chí, thắng 5, hòa 3, thua 7. Ít đi một ngày hụt nhưng tổng điểm mất tăng một. Riêng M20-G4, cả 7 điểm chênh lệch đến từ các ngày 4, 5, 6 với mức giảm tương ứng 2, 1, 4.
- **Độ dao động** của chính bản thi là 5 TC2 giữa hai lần chạy, trong đó M20-G4 đổi từ 189 lên 195. C hơn B 2 TC2 và kém 35 TC3 khi cộng thẳng. Hai biến thể có ngân sách sinh tuyến hôm nay khác nhau và các solver dừng theo đồng hồ. Chênh lệch nhỏ trong một lượt mỗi biến thể chưa đủ để quy mức tăng cho beam, hoặc kết luận dự báo luôn tăng điểm. Cả hai đều vi phạm điều kiện giữ TC1 và TC2 trên từng map, do đó dừng ở vòng sàng lọc.

## Dự báo tốt hơn bao nhiêu?

B giữ cả HEXA4U và ALNS, chỉ thay cách trọng tài dự báo tải đối thủ để xét ngày kế tiếp và trừ chi phí dự báo vào thời gian hai solver. C cũng giữ hai đề xuất, có thể thêm một đề xuất từ beam. Hai solver vẫn tự lập tuyến hôm nay theo mô hình nội bộ. Mỗi biến thể chạy đủ 107 lần dự báo với 401 lượt mô phỏng đội mẫu, không bị ngắt.

| Cùng các lần xe rời ô đường của từng biến thể | Lượt rời ô | Tổng sai số tuyệt đối theo mô hình nền, bước | Theo dự báo mới, bước | Giảm | Map giảm sai số |
|---|---:|---:|---:|---:|---:|
| [B](../../artifacts/tt-vn26b-20261214/audit-traffic.json) | 9.021 | 3.135 | 1.638 | 47,8% | 14/15 |
| [C](../../artifacts/tt-vn26b-20261214/audit-beam.json) | 8.823 | 2.975 | 1.810 | 39,2% | 14/15 |

M19-G3 là ngoại lệ ở cả hai lượt. Cùng một lần rời ô, tính chênh lệch giữa thời gian ước lượng và thời gian theo đường mô phỏng, rồi lấy trị tuyệt đối. Hai hàng dùng hai tập đường đi khác nhau. Cả đối thủ và mô hình dự báo đều dùng HEXA4U nên mức giảm với đội khác có thể nhỏ hơn.

## Beam đã đổi được những gì?

[Beam mới](../../experiments/tt_vn26b/fullbeam.py) xét tối đa 28 bước cuối, thay tuyến của tối đa bốn xe, gồm cả xe bồn. Xếp hạng bằng hai lượt lập tuyến tham lam cho toàn bộ ngày kế tiếp, có xét xăng, tồn kho, các loại đã lấy và giao thông. Trên 107 lần chuyển ngày, số bước dùng để đánh giá luôn đúng bằng độ dài ngày kế tiếp, từ 48 đến 111. Cả hai solver giải lại ngày sau cho mỗi phương án được đưa vào trọng tài. [Beam cũ](../tt-vn26-20261214/README.md) chỉ xét 13 bước cuối và ước lượng 16 bước đầu ngày sau.

- Đã phát lại 18.471 phương án chỉnh tuyến, 11.147 hợp lệ và qua bộ lọc. Beam vào vòng xét 90 lần, cả 90 đều giữ số loại hôm nay bằng đề xuất gốc tốt nhất. Trọng tài chọn 13 lần. Cả 13 đều thực sự đổi vị trí đỗ, trong đó hai lần đổi hai xe và ba lần sửa quá 13 bước cuối.
- [Kiểm tra riêng 13 quyết định](../../artifacts/tt-vn26b-20261214/selected-beam.jsonl) bằng cách tính lại tải của mỗi phương án và đường đối thủ cố định. So số loại hôm nay cộng mức tối đa ngày sau khi bỏ giới hạn xăng. Beam nâng cận so với cả hai đề xuất gốc ở hai lần. M15-G3 ngày 5–6 nâng từ 63 lên 64, thực đạt 63. **M20-G4 ngày 2–3 đạt 26 + 25 = 51**. Cả hai đề xuất gốc đều đạt 26 ngày 2 và bị giới hạn ở 24 ngày 3 kể cả khi đủ xăng. Đây là một điểm tăng có thể xác nhận trong hai ngày từ cùng trạng thái. 11 lần còn lại có cùng cận với đề xuất gốc tốt nhất. Cùng cận vẫn có thể khác độ khó khi xét xăng.
- Ở **M20-G1**, B lấy 122/126, thiếu loại 13 ở ngày 3, 5, 6 và loại 8 ở ngày 6. C lấy 125/126, chỉ thiếu loại 8 ở ngày 6. Ngày 1 của C, so với chính tuyến ALNS trước khi sửa, beam đổi điểm đỗ xe bồn từ ô 25 sang 78. Xăng của xe số 2 đầu ngày 2 tăng từ 20 lên 99 và xe số 5 giảm từ 101 xuống 18. Cả hai phương án có cùng cận 36 cho hai ngày. Không thể quy hết ba điểm chênh giữa B và C cho riêng lần sửa này.

## Vì sao vẫn mất TC2?

Giữ vị trí và tải thực của từng nhánh vào đầu ngày, cho xe tuần tra xăng vô hạn và tặng các loại ngay dưới xe. [Cách tính cận](../tt-vn26-20261214/BOUNDS.md) cho biết số điểm tối thiểu đã ngoài tầm với từ lúc đó. Cận phụ thuộc vào quyết định các ngày trước. Phần còn lại có thể vẫn vướng tiếp xăng và điều kiện di chuyển khác.

| Nhánh | Tổng điểm hụt | Ít nhất đã ngoài tầm với đầu ngày | Ngày có cận thấp hơn số loại | Phần chưa giải thích bằng cận |
|---|---:|---:|---:|---:|
| A1 | 54 | 27 | 17 | 27 |
| B | 52 | 29 | 19 | 23 |
| A2 | 49 | 31 | 18 | 18 |
| C | 50 | 26 | 15 | 24 |

**M20-G3** tăng từ 192 lên 195 ở lượt beam. Phần bắt buộc hụt theo cận giảm từ 14 xuống 10, phần còn lại tăng từ 2 lên 3. **M20-G4** giảm từ 195 xuống 188. Phần bắt buộc hụt tăng từ 3 lên 5, phần còn lại tăng từ 10 lên 15. Do đó chỉ tối ưu cận theo vị trí chưa xử lý được toàn bộ vấn đề. Trong 15 ngày C có cận thấp, 14 ngày vẫn không thể lấy đủ dù đổi sang bất kỳ đề xuất nào trọng tài đã xét hôm trước.

### Trường hợp có thể cứu điểm ở M20-G4

[Phát lại từ cùng buổi sáng ngày 5](../../artifacts/tt-vn26b-20261214/recheck-beam.jsonl), giữ các loại đã lấy đến lúc đó. Tính đường ngày 6 riêng cho từng lựa chọn. TC1 đều là 26.

| Tuyến ngày 5 và cách đi ngày 6 | TC2 dự báo hai ngày | TC2 phát lại | TC3 phát lại |
|---|---:|---:|---:|
| HEXA4U được chọn, lập lại tuyến sáng hôm sau | 44 | 21 + 21 = 42 | 46 |
| ALNS, dùng tiếp tuyến ALNS đã lưu | 43 | 20 + 23 = 43 | 46 |
| Beam sửa HEXA4U, dùng tiếp tuyến ALNS đã lưu | 43 | 21 + 22 = 43 | 45 |

Cả hai tuyến ngày 6 dự kiến từ phương án được chọn đều vượt thời lượng khi đổi sang đường mô phỏng. Sáng ngày 6, xe 2 và 6 đều cạn xăng. Xe 2 được tiếp ở bước 30, xe 6 đứng yên cả 76 bước. Ở phương án ALNS không xe tuần tra nào cạn bình lúc sáng. Phương án beam tiếp được cho xe 6 ở bước 23. Hai cách đều cứu **cùng một điểm** trong hai ngày. Chưa chạy lại phần còn lại của trận từ hai trạng thái đó nên không cộng điểm này vào bảng.

Tính trên tất cả các ngày hụt, [B](../../artifacts/tt-vn26b-20261214/recheck-traffic.jsonl) có 96/104 tuyến dự kiến vượt bước khi thử giữ tuyến, 8 hợp lệ, không có tuyến tăng TC2 hai ngày. [C](../../artifacts/tt-vn26b-20261214/recheck-beam.jsonl) có 99/120 vượt bước, 3 không hợp lệ, 18 hợp lệ. Chỉ hai lựa chọn ở bảng trên tăng điểm. Phép thử chỉ co giãn chờ cuối, các lệnh nộp trong 60 trận đều được lập lại mỗi sáng và qua replay.

**Ưu tiên lần thử tiếp theo** là cho trọng tài kiểm tra một vài mức tắc đường quanh dự báo, đo thời gian chờ tiếp xăng của xe cạn bình và ưu tiên phương án vẫn giữ TC2 khi đường thay đổi. Giữ nguyên các đề xuất lúc thử để tách tác động của cách chấm. Dùng ngày 5–6 M20-G4 làm ca chẩn đoán, đồng thời kiểm tra còn giữ được lợi ích ngày 2–3. Đây là giả thuyết cho lượt sau, chưa áp dụng vào gói thi.

## Phạm vi kiểm chứng

- Đã xác minh [15 cặp dự báo](../../artifacts/tt-vn26b-20261214/verify-traffic.log) và [15 cặp có beam](../../artifacts/tt-vn26b-20261214/verify-beam.log), tổng cộng 60 trận hợp lệ, 488 ngày. Kiểm tra cả chuyển ngày, 976 đề xuất gốc và 1.892 tuyến cho ngày sau. Có [15 lịch đối thủ](../../artifacts/tt-vn26b-20261214/ghosts-verified.log) và [19 tệp khớp gói thi](../../artifacts/tt-vn26b-20261214/verified-archive.json). Mã băm nguồn, map, đối thủ, tham số trong manifest [lượt 1](../../artifacts/tt-vn26b-20261214/traffic/manifest.json) và [lượt 2](../../artifacts/tt-vn26b-20261214/beam-final/manifest.json).
- Lượt C đầu tiên có hai cặp thiếu tuyến ALNS ngày sau khi chia thời gian cho ba phương án. Giữ [lỗi gốc](../../artifacts/tt-vn26b-20261214/beam/summary.json), chạy lại cả cặp [M19-G3](../../artifacts/tt-vn26b-20261214/repair-M19-G3.log) và [M15-G3](../../artifacts/tt-vn26b-20261214/repair-M15-G3.log) với cùng mã, seed và tham số, khi tải máy đã giảm. Chỉ hai cặp đo lại này thay cho cặp lỗi. Rủi ro thiếu thời gian cho ALNS vẫn còn. M13-G1 dùng cùng cách bỏ tên quán khi gửi cho solver như lượt thử trước.
- Thời gian tính và kiểm tra mỗi ngày ở phân vị 95 và tối đa lần lượt là 9,74 / 10,01 giây cho A1, 9,78 / 9,98 cho B, 9,71 / 10,07 cho A2, 9,36 / 9,93 cho C. Tham số 7 giây là ngân sách danh nghĩa, hai bộ giải hôm nay chạy tuần tự. Chưa kiểm chứng hạn giờ khi thi.
- [27 kiểm thử liên quan](../../artifacts/tt-vn26b-20261214/focused-v2.log) đạt. [Toàn bộ kiểm thử](../../artifacts/tt-vn26b-20261214/tests-final.log) có 348 đạt, 3 bỏ qua. Hai ca cũ thiếu OR-Tools, một ca thiếu replay ở đường dẫn mặc định. Đã [xác minh bản lưu thay thế](../../artifacts/tt-vn26b-20261214/baseline-verified.log) cùng trận với 10 ngày, 1.726 khung hình và 4 xe. Tính lại cận trên toàn bộ 97 ngày hụt của bốn nhánh, đối chiếu lại bảng và kết quả tổng hợp đều khớp. Thư mục không có lịch sử Git khả dụng nên dùng mã băm nguồn và kiểm tra các tệp được tạo.

## Nhật ký thử nghiệm

Ngày 14/12/2026, khoảng 15h54–16h19 giờ Việt Nam. Dự báo riêng mất 602,52 giây, lượt beam chính mất 557,14 giây. Hai cặp chạy lại mất 179,47 và 180,52 giây, chồng thời gian với cuối lượt chính. Có một phép tính cận cần tăng thời gian riêng ở giai đoạn phân tích. Không chạy vòng xác nhận vì cả hai biến thể đều trượt sàng lọc. Không sửa cấu hình, gói thi hay gửi lệnh lên máy chủ thi.

Phiên chính tích hợp, đo, kiểm chứng và quyết định. Sol High phụ trách beam, Sol Medium kiểm tra quyết định của trọng tài. Sau ba lần chưa đạt mục tiêu gồm cả [beam ngắn](../tt-vn26-20261214/README.md), Astra High đề xuất tách ảnh hưởng của vị trí, dự báo và tiếp xăng bằng cách phát lại từng phương án cùng trạng thái. Đã kiểm tra đề xuất đó bằng các phép thử hai ngày ở trên. Không có số liệu xác nhận mức suy luận phiên chính hoặc hạn mức 5 giờ và tuần trước và sau phiên. Không yêu cầu tăng quyền.

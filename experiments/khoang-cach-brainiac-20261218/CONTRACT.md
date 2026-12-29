# Hợp đồng thí nghiệm: H1 bước 0, trọng tài biết trước đường kẹt

Lập ngày 18/12/2026, trước lần chạy đầu tiên. Giả thuyết gốc: mục H1 trong [báo cáo khoảng cách với Brainiac](../../reports/khoang-cach-brainiac-20261218/README.md).

## Câu hỏi

Trên trận từ 9 đội trở lên, nếu trọng tài của hexthi biết trước trạng thái đường thật của ngày mai, nó có chọn được ứng viên tốt hơn trong pool sẵn có (A, A1–A3, B, có thể có I) không, và hơn bao nhiêu?

## Giả thuyết và cách bác bỏ

- **H1:** một phần điểm mất ở trận 10 đội nằm ở khâu chọn. Pool đã có ứng viên kết thúc ngày ở trạng thái tốt hơn, nhưng trọng tài chọn sai vì chỉ dự báo đường kẹt theo một kịch bản.
- **Bác bỏ:** lợi ích chọn (đo kiểu cross-fitted) không đạt ngưỡng ở mục Chấp nhận. Khi đó khâu chọn không phải nút thắt, nên chuyển sang H2: khâu sinh ứng viên, tức giá trị ngày mai trong M3.

## Baseline

- **Solver:** hexthi đã vá luật Nhật, `versions/hexthi-jp-20261218`.
- **Bản đo:** `versions/hexthi-jp-20261218-h1`. Bản này chỉ khác ở một đoạn ghi ứng viên, bật bằng `HEX_H1_DUMP=1`. Đoạn ghi chạy sau khi trọng tài chọn và trước khi trả lời, mất cỡ vài chục ms.
- **Đối chứng:** lựa chọn thật của trọng tài (`pick`) trong chính ván đó.

## Môi trường

- **Arena:** luật Nhật, chế độ ghost, tức đường kẹt phản ứng theo kế hoạch của mình. Không dùng chế độ recorded, vì ở đó kế hoạch của mình không làm đổi đường kẹt.
- **Thời gian:** giống benchmark 29 ván.
  - Mỗi ngày dài 2 × daySeconds + 5 s; pha chọn vai trò dài 2 × thời gian chọn + 5 s.
  - Máy 8 luồng, chạy một ván một lúc.
  - Chỉ bắt đầu sau khi benchmark kết thúc.
- **Map:** 6 map từ 9 đội trở lên, chạy map ngắn trước.

  | Ván | Đội | Xe | Ngày |
  |---|---|---|---|
  | jp-r1-2 | 10 | 4 | 5 |
  | vn-M20-G1 | 10 | 5 | 7 |
  | jp-sf-2 | 9 | 5 | 6 |
  | vn-M20-G2 | 10 | 5 | 7 |
  | jp-final-1 | 10 | 7 | 7 |
  | vn-M20-G3 | 10 | 7 | 8 |

- **Ghost:**
  - Map Nhật và M20-G1 dùng file ghost có sẵn của `experiments/jp-rules-20261218/ghosts/`; riêng M20-G1 nằm ở `ghosts/check/`.
  - M20-G2 và M20-G3 tạo mới bằng cùng bộ tạo (`ghosts_jp.make`, 0,15 s mỗi đội-ngày, cùng quy tắc seed), ghi vào `ghosts/` của thư mục này.

## Đo

Với mỗi ngày d có ít nhất 2 ứng viên (trừ ngày cuối), làm như sau cho từng ứng viên k:

1. Dựng lại buổi sáng ngày d từ các kế hoạch đã nộp và ghost, rồi phát lại ngày d của k bằng `jp_rules`.
2. **Pha 1, biết trước đường thật.** Trạng thái đường ngày d+1 tính đúng như arena: ghost của ngày d và d−1, cộng lượt chiếm đường của k ngày d, cộng lượt chiếm đường thật của mình ngày d−1.
3. HEXA4U lập kế hoạch ngày d+1 từ trạng thái cuối ngày của k, chạy 20 s với 8 luồng. Hàm dùng là `hexa5.duo.run_a`, đúng hàm trọng tài dùng. Kế hoạch được phát lại bằng `jp_rules`.
4. Giá trị hai ngày xếp theo thứ tự TC: (số loại của cả trận; tổng số loại ngày d và d+1; tổng số phần ăn hai ngày).
5. Chạy hai seed rollout, 11 và 23.
   - **Lợi ích cross-fitted:** chọn bằng seed này, chấm bằng seed kia, rồi lấy trung bình hai chiều. Như vậy không có lợi ích nào đến từ việc chọn trúng rollout may mắn.
   - Ghi thêm lợi ích naive (cùng một số đo vừa để chọn vừa để chấm) làm cận trên.
   - Ghi số ngày trọng tài chọn trùng.

**Pha 2, đối chứng (chạy sau pha 1 trên cả 6 ván).**
- Rollout giống pha 1, nhưng dùng dự báo đường của chính trọng tài.
- Lựa chọn của pha 2 được chấm bằng giá trị thật của pha 1, lấy ở seed còn lại.
- Pha này tách lợi ích thành hai phần: do rollout dài hơn và do biết đường thật. Nó chỉ dùng để thiết kế bước 1, không dùng để quyết định có đi tiếp hay không.

## Kiểm tra hợp lệ

- **Chuỗi ngày dựng lại phải khớp buổi sáng client thấy:** vị trí, xăng, trạng thái đường, lịch sử loại. Nếu lệch, dừng các oracle còn lại nhưng vẫn chạy hết các ván.
- **Phát lại ngày d bằng `jp_rules` phải khớp phát lại của solver:** loại, phần ăn, ô cuối ngày. Nếu lệch, ghi số lần lệch vào báo cáo.
- **Lỗi rollout:** ghi số lượng vào báo cáo; mong đợi là 0.
- **Ván không có file ứng viên:** dừng cả chuỗi (mã thoát 2).
- **A/A tham khảo:** ba map Nhật dùng cùng ghost với benchmark. TC của ván đo được so với ván benchmark (hai bản chỉ khác đoạn ghi) để thấy mức dao động giữa hai ván.

## Chấp nhận (điều kiện đi tiếp bước 1: trọng tài nhiều kịch bản)

Xét theo pha 1, cần đạt đủ ba điều:

- Lợi ích TC2 cross-fitted trung bình ít nhất 1 lượt-loại mỗi ván.
- Lợi ích TC2 dương ở ít nhất 3/6 map.
- Tổng lợi ích TC1 cross-fitted không âm.

Nếu không đạt thì ghi REJECTED cho khâu chọn và đề xuất H2. Kết quả được giữ cả khi âm.

## Ngân sách

| Phần | Thời gian máy |
|---|---|
| Hai ghost mới | khoảng 2 phút |
| 6 ván | khoảng 1,7 giờ |
| Pha 1 | khoảng 2,4 giờ |
| Pha 2 | khoảng 2,4 giờ |
| **Tổng** | **khoảng 6,5 giờ** |

Chuỗi chạy tự bắt đầu khi benchmark 29 ván kết thúc, dự kiến khoảng 03:00 ngày 19/12. Bước 1 cần người dùng đồng ý riêng.

## Giới hạn đã biết

- Ngày mai được chấm bằng một lần chạy HEXA4U (20 s, 8 luồng), không phải cả cặp HEXA4U + M3 và trọng tài.
- Ghost là đối thủ yếu (0,15 s mỗi ngày) và không phản ứng theo mình.
- Mỗi lần đo chỉ nhìn hai ngày. Lợi ích của các ngày liên tiếp chồng lên nhau, nên không cộng thẳng ra điểm ván.
- Mỗi map chạy một ván, nên pool của mỗi ngày phụ thuộc đường đi riêng của ván đó.
- Máy này có 8 luồng, trong khi lúc thi Brainiac dùng hai máy 20 và 32 luồng.

## Mã nguồn và dấu vân tay

`step0.py` ghi md5 vào `manifest-*.json` lúc bắt đầu, gồm: host, client, các binary, `duo.py`, `game.py`, arena, `jp_rules`, `ghosts_jp`, các script và hợp đồng này. Ngoài ra nó ghi md5 của từng map và từng ghost.

## Đầu ra

`artifacts/khoang-cach-brainiac-20261218/step0/` gồm:

- một thư mục cho mỗi ván, chứa `result.json`, `client_runs/`, `oracle.json`, `oracle_forecast.json` và `oracle.log`;
- `summary.json`;
- `step0.log`.

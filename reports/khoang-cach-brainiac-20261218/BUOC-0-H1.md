# H1 bước 0: nếu trọng tài biết trước đường kẹt thật (19/12/2026)

## Kết luận

Đạt cả ba điều kiện trong `CONTRACT.md`, nhưng **chỉ vừa qua ngưỡng** và phụ thuộc vào map cuối cùng. Chấm lại map đó lần hai cho kết quả tương đương (+4, lần đầu +3,5).

| Điều kiện (pha 1) | Ngưỡng | Đo được |
|---|---|---|
| Lợi ích TC2 cross-fitted trung bình mỗi ván | ≥ 1 | **1,17** (7 trên 6 ván; lần chấm đầu 1,08) |
| Số map có lợi ích TC2 dương | ≥ 3/6 | 4/6 |
| Tổng TC1 | ≥ 0 | 0 |

Pha 2 (đối chứng, 21/12) cho tổng **−0,5 TC2**. Nghĩa là nếu trọng tài chỉ chơi thử lâu hơn mà vẫn dùng dự báo đường của nó, kết quả không tốt hơn. Toàn bộ lợi ích ở pha 1 đến từ việc biết đường kẹt thật.

## Pha 2: chơi thử lâu hơn, dùng dự báo đường của trọng tài

Pha 2 dùng cùng ứng viên và cùng rollout 8 luồng × 20 s như pha 1, chỉ khác ở đường ngày mai: pha 2 lấy dự báo của trọng tài (`st1_forecast`). Lựa chọn của pha 2 được chấm bằng giá trị thật của pha 1, ở seed còn lại.

| Map | Pha 2 (TC1, TC2, TC3) | Pha 1 (TC1, TC2, TC3) | Pha 2 chọn giống trọng tài | Số ô đường dự báo sai (trung bình mỗi ứng viên) |
|---|---|---|---|---|
| jp-r1-2 | 0, 0, 0 | 0, 0, +2 | 4/4 | 14 |
| vn-M20-G1 | 0, 0, 0 | 0, 0, +3,5 | 6/6 | 28 |
| jp-sf-2 | 0, 0, 0 | 0, +1, 0 | 5/5 | 27 |
| vn-M20-G2 | 0, 0, +0,5 | 0, +1, +2 | 5/6 | 32 |
| jp-final-1 | 0, −0,5, −0,5 | 0, +1, +2 | 3/6 | 80 |
| vn-M20-G3 | 0, 0, 0 | 0, +4, −1 | 7/7 | 49 |
| **Tổng** | **0, −0,5, 0** | **0, +7, +8,5** | **30/34** | |

- **Pha 2 cứu được 0/7 ngày.** Ở cả 7 ngày pha 1 có lợi ích TC2, pha 2 đều chọn giống trọng tài; riêng ngày 5 của jp-final-1 hai pha chọn cùng ứng viên.
- Ngày 0 của jp-final-1: pha 2 chọn I thay cho B và mất 1,5 TC2.
- **Log CPU:** chỉ có Chrome chiếm CPU trong 2 phút (18:35–18:36), giữa lúc chấm vn-M20-G3. Map này cho kết quả 7/7 ngày chọn giống trọng tài, nên đợt tranh CPU ngắn đó không đổi kết luận.

## Hệ quả cho bước 1

1. Cho trọng tài chơi thử lâu hơn hay dùng thêm máy để chơi thử nhiều hơn đều không giúp gì, chừng nào nó còn dùng một dự báo đường duy nhất.
2. Lợi ích chỉ có được khi dự báo đường ngày mai sát thật hơn, hoặc khi trọng tài chấm trên nhiều kịch bản có chứa kịch bản gần thật. Dự báo hiện sai trung bình 14–80 ô đường mỗi ứng viên.
3. **Bẫy khi thiết kế phép thử.** Ở chế độ ghost, đối thủ được sinh bằng HEXA4U. Nếu bộ dự báo mới cũng chạy HEXA4U với cùng cách sinh, nó sẽ đoán trúng gần như tuyệt đối và trở thành một oracle trá hình. Phép thử công bằng cần đối thủ khác với bộ dự báo, ví dụ ghost sinh bằng solver khác, hoặc map có log thật.
4. **Trần lợi ích là khoảng +1,2 TC2 mỗi ván ở trận 9–10 đội.** Mức này cùng cỡ với khoảng cách giữa mình và Brainiac ở M20 (1–4 TC2), nhưng chỉ đạt được nếu dự báo hoàn hảo.

## Kết quả từng map

| Map | Ván (TC1/TC2/TC3) | Lợi ích (TC1, TC2, TC3) | Số ngày trọng tài đã chọn tốt nhất |
|---|---|---|---|
| jp-r1-2 | 10/47/56 | 0, 0, +2 | 3/4 |
| vn-M20-G1 | 18/126/165 | 0, 0, +3,5 | 3/6 |
| jp-sf-2 | 18/95/109 | 0, +1, 0 | 3/5 |
| vn-M20-G2 | 18/120/150 | 0, +1, +2 | 4/6 |
| jp-final-1 | 25/154/170 | 0, +1, +2 | 4/6 |
| vn-M20-G3 | 26/194/234 | 0, **+4**, −1 | 2/7 |
| **Tổng** | | **0, +7, +8,5** | **19/34** |

- Lợi ích TC2 xuất hiện ở 7/34 ngày. Không ngày nào có lợi ích TC2 âm.
- Mỗi ngày lợi ích tối đa là 1 TC2. Trên phần lớn số ngày, các ứng viên chỉ cách nhau 0–2 TC2.
- Cận trên naive là +7 TC2, gần bằng số cross-fitted, nên may rủi của rollout không phải nguồn chính.

## Kiểm tra hợp lệ

- Chuỗi ngày dựng lại khớp client ở cả 6 ván. Phát lại lệch: 0. Lỗi rollout: 0.
- A/A trên cùng ghost (TC2): jp-r1-2 47/47, jp-sf-2 95/96, jp-final-1 154/152.

## Độ chắc chắn

1. **Một map góp hơn nửa lợi ích.** vn-M20-G3 góp 4 trên 7; năm map kia trung bình chỉ 0,6. Map này được chấm hai lần, cả hai lần lợi ích TC2 đều nằm ở các ngày 1, 2, 3 và 6:
   - Lần 1, 2 luồng × 80 s, máy chạy việc khác: 0, +3,5, 0.
   - Lần 2, 8 luồng × 20 s như hợp đồng: 0, +4, −1. Từ 13:19 có một việc khác tranh CPU, nên gần như cả lần này cũng chưa sạch.
2. **Biên mỏng.** Dư 1 TC2 trên tổng 6 ván, trong khi chơi lại cùng một ván đã lệch tới 2 TC2.
3. **Đây là trần của việc chọn một ngày, không phải lợi ích sẽ có.** Oracle biết đường thật; trọng tài nhiều kịch bản chỉ đoán được một phần. Ngoài ra lợi ích được cộng từ các quyết định riêng lẻ, mỗi quyết định chỉ nhìn 2 ngày, chưa được kiểm trong ván chơi trọn.
4. **Nguồn lợi ích đã rõ.** Pha 2 cho thấy lợi ích đến từ việc biết đường thật, không đến từ rollout dài hơn.

## Sự cố khi chạy

- Dừng lúc 05:52 giữa ván vn-M20-G3 và chơi lại từ đầu lúc 09:58.
- Lần chấm đầu của map này thất bại vì file ứng viên của ván dở bị trộn vào ván mới. Đã tách ra `vn-M20-G3.dung-0552` và kiểm tra lại cả 8 ngày đều khớp.
- Kết quả lần 1 của vn-M20-G3 ở `vn-M20-G3/oracle.2x80.json`, lần 2 ở `vn-M20-G3/oracle.json`. Lần chạy pha 2 bị tranh CPU ngày 19/12 được cất ở `pha2-tranh-cpu-1350/`; pha 2 dùng để kết luận là lần chạy ngày 21/12, kết quả ở `<map>/oracle_forecast.json`, log CPU ở `cpu_watch.log`.

## Dữ liệu

`artifacts/khoang-cach-brainiac-20261218/step0/<map>/oracle.json`, nhật ký `step0.log`.

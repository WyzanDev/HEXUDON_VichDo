# Kết quả chạy baseline trên Practice và Mock Test

Thời điểm tổng hợp: 2026-11-08T22:41:43.206+07:00. Thuật toán `coordinated-greedy`; một xe tiếp nhiên liệu, ngưỡng chủ động 25%. Danh sách ID được lưu ở `configs/games.json`.

## Cách đọc

`(A, B, C)` = số loại toàn trận, tổng số loại riêng biệt theo ngày, tổng số phần. So sánh lần lượt từ trái sang phải. Không cộng bộ điểm của các bài khác nhau để suy ra xếp hạng thi đấu.

Đã chạy đủ 9 bài Practice từ ngày 0 qua API: **90/90 ngày được chấp nhận**, replay của tất cả ngày khớp mô phỏng. Đã benchmark offline đủ 8 bản đồ Mock: **74 ngày mô phỏng hợp lệ**. Kết quả Mock offline không phải điểm đã nộp server.

## Practice — kết quả server trọn trận

| Bài | Ngày | Loại toàn trận | Tổng loại theo ngày | Phần | Nộp/kiểm chứng | Tính trung bình/ngày | Kết quả |
|---|---:|---:|---:|---:|---|---:|---|
| Q01 | 10 | 20/20 | 199/200 | 502 | 10/10 | 0.163s | [result](../../runs/c57bfe4b-55ef-416f-893f-1ccaf86a8b87/baseline-02/result.json) |
| Q02 | 10 | 20/20 | 199/200 | 502 | 10/10 | 0.204s | [result](../../runs/145bdf65-54f2-41ad-a0e0-29783efdf9b3/baseline/result.json) |
| Q03 | 10 | 20/20 | 199/200 | 528 | 10/10 | 0.199s | [result](../../runs/ca50dfe3-0423-4c4d-be40-7520becda4cf/baseline/result.json) |
| Q04 | 10 | 20/20 | 200/200 | 522 | 10/10 | 0.144s | [result](../../runs/83f54883-4731-472e-bec2-f36f161b1374/baseline/result.json) |
| Q06 | 10 | 15/15 | 150/150 | 637 | 10/10 | 0.194s | [result](../../runs/764f35b8-83d2-45f8-99ef-8561a8ceeed3/baseline/result.json) |
| Q07 | 10 | 15/15 | 150/150 | 733 | 10/10 | 0.154s | [result](../../runs/66bb1d31-0e5e-44b7-a5db-88cb20e31775/baseline/result.json) |
| Q08 | 10 | 15/15 | 150/150 | 586 | 10/10 | 0.157s | [result](../../runs/777d23b7-18c9-498d-a2b0-fb5e6bcfd0d6/baseline/result.json) |
| Q09 | 10 | 15/15 | 150/150 | 571 | 10/10 | 0.171s | [result](../../runs/aedebf80-4659-4b77-ae06-0aa2e272baa5/baseline/result.json) |
| Q10 | 10 | 15/15 | 148/150 | 611 | 10/10 | 0.163s | [result](../../runs/483dd871-8ccf-402d-971b-9f17c4615a8a/baseline/result.json) |

Q01 có `baseline` từ lượt trước và `baseline-02` của đợt này; bảng dùng lượt mới `baseline-02`. Các bài còn lại dùng `baseline`. Bản sao trước reset nằm trong trường `before_reset` của mỗi file tổng.

## Mock Test — benchmark offline trọn trận

Các bài Mock dùng 47–48 đội theo cấu hình server. Benchmark này khởi tạo lại xe theo baseline và tự sinh mọi trạng thái sau đó. Lưu lượng đối thủ được giả sử bằng 0, còn số đội chia lưu lượng giữ đúng cấu hình. Chưa mô phỏng chiến thuật đối thủ. Vì vậy đây là đánh giá thuật toán trên bản đồ, không phải kết quả thi live.

| Bài | Ngày | Loại toàn trận | Tổng loại theo ngày | Phần | Tính trung bình/ngày | Kết quả |
|---|---:|---:|---:|---:|---:|---|
| Q01 | 10 | 20/20 | 200/200 | 598 | 0.216s | [result](../../runs/f06e9b26-9e6e-4401-b058-7bceaddf10cb/baseline-offline/result.json) |
| Q02 | 10 | 20/20 | 199/200 | 604 | 0.208s | [result](../../runs/ca4f5676-4ee2-4b07-8503-7074e5489757/baseline-offline/result.json) |
| Q03 | 10 | 20/20 | 200/200 | 628 | 0.253s | [result](../../runs/1addebd7-50bd-4536-8261-b6186b2a9569/baseline-offline/result.json) |
| Q04 | 10 | 20/20 | 200/200 | 561 | 0.158s | [result](../../runs/087d9b9a-9cf5-4838-9fc1-ad49c36a7190/baseline-offline/result.json) |
| Q05 | 10 | 15/15 | 150/150 | 810 | 0.236s | [result](../../runs/2dd1ab59-8954-4a8c-8400-2529e47cafa9/baseline-offline/result.json) |
| Q06 | 10 | 15/15 | 150/150 | 676 | 0.227s | [result](../../runs/de0d6219-87b4-4ecb-ba65-14d640ec31a4/baseline-offline/result.json) |
| Q11 | 7 | 16/16 | 112/112 | 261 | 0.092s | [result](../../runs/58924333-dcc6-491a-abe4-74b5fe82447f/baseline-offline/result.json) |
| Q18 | 7 | 16/16 | 109/112 | 234 | 0.146s | [result](../../runs/004df232-875a-4ce9-92dd-81cbf8aa8e3b/baseline-offline/result.json) |

## Mock Test — phần thực tế kịp nộp

Khi kiểm tra ban đầu, Q02, Q03, Q04, Q06 và Q18 đã kết thúc. Q01, Q05 và Q11 còn mở nhưng đội đã lỡ cửa sổ chọn Agent. Client giữ nguyên loại Agent server chốt, nên các lượt live này không có cùng điều kiện khởi tạo với benchmark offline. Không reset trận chung bằng token đội.

| Bài | Ngày đã được nhận (chỉ số từ 0) | Điểm | Nguồn điểm | Kiểm chứng replay | Kết quả |
|---|---|---|---|---|---|
| Q01 | 8, 9 | (20, 40, 201) | server | 2/2 | [result](../../runs/f06e9b26-9e6e-4401-b058-7bceaddf10cb/baseline-live/result.json) |
| Q05 | 8 | (15, 15, 78) | prediction | 0/1 | [result](../../runs/2dd1ab59-8954-4a8c-8400-2529e47cafa9/baseline-live/result.json) |
| Q11 | 2, 3, 4, 5, 6 | (16, 56, 144) | server | 5/5 | [result](../../runs/58924333-dcc6-491a-abe4-74b5fe82447f/baseline-live/result.json) |

Mock Q05 nhận một phương án nhưng tiến trình bị lỗi HTTP 429 trước khi hoàn tất. Khi đọc lại, server đã đổi `startsAt` từ `1794151554` sang `1794152154`, tức mở một vòng khác cùng ID. Không thể lấy replay của vòng cũ; điểm của lượt Q05 được giữ là **prediction**, không nhận điểm 0 của vòng mới làm kết quả lượt cũ. Phản hồi `ok: true` của ngày đã nộp vẫn được lưu.

Đã bổ sung nhịp gọi API dùng chung giữa các tiến trình (`min_request_interval = 0.35s`) và thử lại có giới hạn khi GET nhận 429. POST không tự gửi lại. `refresh` và luồng live cũng kiểm tra vòng thi để tránh trộn kết quả khi cùng ID được khởi động lại.

## Tái lập

```bash
.venv/bin/python -m hexudon --game-id GAME_ID play --mode practice --reset --watch --run-name baseline
.venv/bin/python -m hexudon verify-replay --run runs/GAME_ID/RUN_NAME
```

Thuật toán, mã giả, cách chọn mục tiêu và phối hợp tiếp nhiên liệu: [BASELINE_ALGORITHM.md](../BASELINE_ALGORITHM.md). Dữ liệu máy đọc được của đợt chạy nằm ở `artifacts/baseline-batch/summary.json`; snapshot kiểm tra và log từng bài cũng ở thư mục này. Những file chứa token không được sao chép vào kết quả.

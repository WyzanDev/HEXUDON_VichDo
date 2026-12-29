# Kiểm chứng solver

Nguồn baseline là V5.5 Portfolio ở commit `51cfb73192f9cd3aa277d58ae5e812883f135510` của nhánh `codex/lan-host-20261107`. Benchmark gốc so với V5.4: Nightmare 4 thắng / 2 hòa / 4 thua, fresh holdout 1 thắng / 11 hòa / 0 thua; không có bằng chứng một bản thắng đều mọi map. Bản trích xuất không tự thừa hưởng chứng nhận benchmark của UI gốc.

- So từng map theo tuple `(brand toàn trận, tổng brand/ngày, servings)`, sau đó mới xét thời gian phản hồi khi hòa.
- Cố định nguồn, cấu hình, dữ liệu và ngân sách trước khi so; tính cả compile/setup, khởi chạy solver, IO, replay và điều phối khi báo thời gian thực.
- Kiểm tra mọi action bằng replay toàn đội; giữ lại lỗi, timeout và các map thua. Phân biệt fixture tổng hợp với trận thật của BTC.
- Kiểm thử cài wheel/sdist độc lập, Windows và Linux; không dùng token thật hoặc POST BTC trong CI.
- Chỉ kết luận tốt hơn nếu có đối chứng cùng ngân sách và đủ map, bao gồm các tình huống nhiều ngày và traffic; chỉ số từng ngày riêng lẻ không chứng minh điểm toàn trận.

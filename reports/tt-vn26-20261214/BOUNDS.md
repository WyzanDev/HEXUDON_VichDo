# Có thể lấy đủ từ vị trí đầu ngày không?

Đây là phân tích bổ sung trên 48 ngày hụt của hai bản. [Mã tính cận](../../experiments/tt_vn26/bounds.py) và [kết quả từng ngày kèm thứ tự ghé quán](../../artifacts/tt-vn26-20261214/bounds-max.jsonl).

Giữ vị trí và vai trò xe, đường và số bước như lúc bắt đầu ngày. Cho tuần tra nhận hàng miễn phí ở quán dưới chân xe, bỏ giới hạn xăng và mọi ràng buộc về cuối ngày. Với mỗi xe, tính đường đi ngắn nhất giữa các quán, sau đó tìm thời điểm đến sớm nhất theo tập loại đã lấy và quán cuối. Nếu nhiều quán cùng bán một loại, giữ từng lựa chọn quán. Ghép các tập loại của các xe để tối đa số loại khác nhau. Khi xét một loại, thử mọi xe có thể ghé hoặc cho phép bỏ loại đó. Tăng dần số loại được bỏ đến khi tìm được cách ghép đầu tiên.

Vì đã bỏ ràng buộc, số loại tính được là cận trên của ngày đó. Cột “Buộc hụt” bằng số loại có hàng trừ cận trên. Cột “Còn cách cận” có thể bao gồm tác động của xăng và lịch tiếp xăng, chưa chắc đổi tuyến sẽ lấy thêm được. Thay đổi ngày trước có thể thay đổi cả vị trí lẫn đường sáng hôm sau. Tổng các cận trên từng ngày không phải cận trên cho mọi cách chơi cả trận.

| Map | Bản | Ngày | Có hàng | Đạt | Cận trên | Buộc hụt | Còn cách cận |
|---|---|---:|---:|---:|---:|---:|---:|
| M13-G4 | cũ | 9 | 32 | 31 | 31 | 1 | 0 |
| M13-G4 | mới | 6 | 32 | 31 | 31 | 1 | 0 |
| M13-G4 | mới | 9 | 32 | 30 | 31 | 1 | 1 |
| M15-G3 | cũ | 3 | 32 | 31 | 32 | 0 | 1 |
| M15-G3 | cũ | 6 | 32 | 31 | 31 | 1 | 0 |
| M15-G3 | mới | 6 | 32 | 30 | 30 | 2 | 0 |
| M15-G3 | mới | 9 | 32 | 31 | 32 | 0 | 1 |
| M19-G4 | cũ | 2 | 32 | 31 | 31 | 1 | 0 |
| M19-G4 | cũ | 6 | 32 | 31 | 32 | 0 | 1 |
| M19-G4 | cũ | 7 | 32 | 31 | 31 | 1 | 0 |
| M19-G4 | mới | 2 | 32 | 31 | 31 | 1 | 0 |
| M19-G4 | mới | 7 | 32 | 30 | 31 | 1 | 1 |
| M20-G1 | cũ | 6 | 18 | 17 | 18 | 0 | 1 |
| M20-G1 | mới | 5 | 18 | 17 | 18 | 0 | 1 |
| M20-G2 | cũ | 2 | 18 | 17 | 18 | 0 | 1 |
| M20-G2 | cũ | 3 | 18 | 16 | 16 | 2 | 0 |
| M20-G2 | cũ | 4 | 18 | 15 | 15 | 3 | 0 |
| M20-G2 | cũ | 5 | 18 | 16 | 18 | 0 | 2 |
| M20-G2 | cũ | 6 | 18 | 15 | 15 | 3 | 0 |
| M20-G2 | mới | 2 | 18 | 15 | 17 | 1 | 2 |
| M20-G2 | mới | 3 | 18 | 16 | 16 | 2 | 0 |
| M20-G2 | mới | 4 | 18 | 15 | 15 | 3 | 0 |
| M20-G2 | mới | 5 | 18 | 17 | 18 | 0 | 1 |
| M20-G2 | mới | 6 | 18 | 17 | 17 | 1 | 0 |
| M20-G2 | mới | 7 | 18 | 17 | 18 | 0 | 1 |
| M20-G3 | cũ | 3 | 26 | 23 | 23 | 3 | 0 |
| M20-G3 | cũ | 4 | 26 | 21 | 22 | 4 | 1 |
| M20-G3 | cũ | 5 | 26 | 23 | 24 | 2 | 1 |
| M20-G3 | cũ | 6 | 26 | 25 | 25 | 1 | 0 |
| M20-G3 | cũ | 7 | 26 | 23 | 24 | 2 | 1 |
| M20-G3 | cũ | 8 | 26 | 24 | 24 | 2 | 0 |
| M20-G3 | mới | 3 | 26 | 22 | 22 | 4 | 0 |
| M20-G3 | mới | 4 | 26 | 22 | 22 | 4 | 0 |
| M20-G3 | mới | 5 | 26 | 23 | 25 | 1 | 2 |
| M20-G3 | mới | 6 | 26 | 25 | 25 | 1 | 0 |
| M20-G3 | mới | 7 | 26 | 24 | 24 | 2 | 0 |
| M20-G3 | mới | 8 | 26 | 24 | 24 | 2 | 0 |
| M20-G4 | cũ | 3 | 26 | 25 | 25 | 1 | 0 |
| M20-G4 | cũ | 4 | 26 | 24 | 25 | 1 | 1 |
| M20-G4 | cũ | 5 | 26 | 24 | 26 | 0 | 2 |
| M20-G4 | cũ | 6 | 26 | 24 | 26 | 0 | 2 |
| M20-G4 | cũ | 7 | 26 | 24 | 25 | 1 | 1 |
| M20-G4 | cũ | 8 | 26 | 23 | 26 | 0 | 3 |
| M20-G4 | mới | 3 | 26 | 25 | 25 | 1 | 0 |
| M20-G4 | mới | 4 | 26 | 25 | 26 | 0 | 1 |
| M20-G4 | mới | 5 | 26 | 25 | 26 | 0 | 1 |
| M20-G4 | mới | 7 | 26 | 21 | 25 | 1 | 4 |
| M20-G4 | mới | 8 | 26 | 22 | 26 | 0 | 4 |

Trên cả hai bản, tổng số điểm buộc hụt ở các trạng thái đầu ngày đã ghi là 29. Bản cũ có 16 ngày không thể lấy đủ, bản mới có 17 ngày. Bản mới chạm cận thời gian ở 12 trong 24 ngày hụt, bản cũ ở 11 trong 24 ngày.

Giới hạn tìm kiếm là 4 giây CPU mỗi ngày và 300.000 trạng thái mỗi điểm xuất phát. Không ngày hụt nào bị cắt. Kiểm tra trên một ngày đã biết lấy đủ ở M13-G1 chạm giới hạn số trạng thái. Lần kiểm tra trên M20-G1 ngày 1 xác nhận lấy đủ 18 loại. Đã so với vét cạn trên 100 bộ dữ liệu nhỏ, có nhiều quán cùng loại và xe cùng điểm xuất phát.

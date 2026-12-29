# Mục 1: HEXA4U một lõi so với hexthi hai lõi (21/12/2026)

## Giả thuyết

HEXA4U một lõi, dùng phần thời gian trước đây của M3 để chạy thêm 4 lượt HEXA4U khác nhau, không kém hexthi hai lõi (HEXA4U + M3) khi cùng ngân sách trên một máy yếu.

**Bác bỏ khi** bản một lõi kém hơn ở từ 3 map trở lên với mức vượt độ nhiễu, tức thấp hơn TC1, hoặc cùng TC1 nhưng TC2 thấp hơn quá 2.

## Hai nhánh

- **duo:** `versions/hexthi-jp-20261218`, không sửa gì (bản đã vá luật Nhật, dùng cho benchmark 29 ván).
- **one:** `versions/hexthi-jp-1core-20261221` với `HEX_ONE_CORE=1`.
  - Không gọi M3 ở bất kỳ đâu.
  - Nửa thứ hai thời gian chạy `POOL_MORE`: các lượt (E,300,5), (E,400,2), (E,500,1) mà hexthi vốn gửi sang máy M3, thêm (S,300,2).
  - Kế hoạch tạm lấy từ một lượt HEXA4U ngắn, 1 luồng.
  - Trọng tài lập kế hoạch ngày mai chỉ bằng HEXA4U.
  - Phần chọn xe, mô hình đối thủ, 4 lượt HEXA4U ở nửa đầu và trọng tài giữ nguyên.

## Môi trường: máy yếu, ít tài nguyên

- **Phần cứng:** 4 lõi (`taskset -c 0-3`), `--threads 4`, `nice 10`.
- **Thời gian:** đúng 1× thời gian ngày (60 s), không cộng thêm. Pha chọn xe cũng 1×.
- **Luật và đường kẹt:** luật Nhật (`jp_rules`), arena chế độ ghost nên đường kẹt phản ứng theo kế hoạch của mình.
- **Map:** 15 map, gồm 12 map Nhật có ghost (vòng 1 trận 2–6, vớt 1–3, bán kết 2–4, chung kết 1) và M20-G1..G3.
- **Ghost:** giống benchmark 29 ván và H1.
- **Thứ tự chạy:** xen kẽ ABBA theo map.
- **Seed:** mỗi map 1 seed. Hai nhánh cùng map, cùng ghost, cùng seed.

## Đo và chấp nhận

So từng map theo thứ tự TC1 > TC2 > TC3.

**GIỮ một lõi khi:**
- TC1 không thấp hơn ở map nào, và
- tổng TC2 không thấp hơn duo quá 2, và
- không rơi vào điều kiện bác bỏ.

Ngoài hai trường hợp trên thì kết quả là **chưa kết luận**. Độ nhiễu A/A khoảng ±2 TC2 mỗi map, nên phép thử này chỉ thấy được chênh lệch lớn.

## Kiểm tra hợp lệ

- Không ngày nào sai, không bài nộp nào bị từ chối, không lỡ pha chọn xe.
- CPU bị chương trình ngoài chiếm được lấy mẫu mỗi 20 s cho từng ván. Ván nào bị tranh nhiều thì ghi rõ và có thể chạy lại.

## Ngân sách

- Khoảng 3,9 giờ máy (2 nhánh × 15 map × ~7,7 phút), chỉ dùng 4/8 lõi.
- Chạy lại thì tự bỏ qua các ván đã xong.

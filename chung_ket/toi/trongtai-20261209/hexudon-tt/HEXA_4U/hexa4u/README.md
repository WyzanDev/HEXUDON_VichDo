# HEXA4U – HEXA4 với ba tùy chọn bật cùng nhau

Lúc thử nghiệm bản này được gọi là HEXA4.1 (`hexa41/`, biến `HEXA41_*`); các báo cáo cục bộ ngày 26/11 vẫn dùng
tên đó.

HEXA4U là bản sao của HEXA4 ổn định (tag `hexa4-v1`, `hexa4/README.md`) để thử các tổ hợp tùy chọn mà HEXA4 để
tắt. Lõi `hexa4u/core/hexa4u.cpp` là lõi HEXA4, biến môi trường đổi từ `HEXA4_*` sang `HEXA4U_*`; chọn xe vẫn là
`hexa/fleet.py` (cả trận được chơi lại bằng chính HEXA4U), các trình điều khiển Python dùng chung với `hexa/`.

Khác HEXA4 đúng ba giá trị mặc định:

| Tùy chọn | HEXA4 | HEXA4U | Ý nghĩa |
|---|---|---|---|
| `HEXA4U_OPOLX` | 0 | 0.05 | tỉ lệ vòng ALNS tìm lại điểm ngày 0 của hai xe tuần tra cùng lúc theo mô hình chặng |
| `HEXA4U_OPOLF` | -1 | 0 | mô hình chặng (OPOL) được đổ đầy xăng giữa chặng khi đội có xe tiếp xăng |
| `HEXA4U_POSV` | 0 | 0.5 | giá trị vị trí cuối cửa sổ của từng xe tuần tra cho ngày sau cửa sổ |

`HEXA4U_OPOLX=0 HEXA4U_OPOLF=-1 HEXA4U_POSV=0` cho đúng HEXA4.

Ngoài ra `HEXA4U_POSVSTOP` (mặc định 1) cho cửa sổ dừng sớm khi chạm trần ngay cả lúc POSV bật. Trần ở đây là: đủ
mọi brand, ngày nào trong cửa sổ cũng đủ mọi brand, và số bát bằng cận trên mà lượng hàng cho phép. Nếu không có
tùy chọn này, POSV chặn việc dừng sớm, nên HEXA4U dùng hết ngân sách cả trên những bảng mà đội nào cũng đạt tối đa.
Trên những bảng đó, thời gian trả lời (tiêu chí 4) là thứ phân định thắng thua. `HEXA4U_POSVSTOP=0` cho lại hành vi
cũ.

Kết quả thử (loại xe cố định, 15 s/ngày):
- Trên bảng mà đội nào cũng tối đa: cùng điểm, thời gian trả lời từ hơn 12 s xuống dưới 1 s mỗi ngày.
- Trên bảng thường: việc dừng sớm hiếm xảy ra, và những ngày dừng sớm đều đạt đúng trần; không đo được thiệt hại
  về bát.

`HEXA4U_POSVSTOP=2` chỉ dừng khi cả cửa sổ chạm trần, kể cả khi riêng ngày đầu đã chạm. Cách này không thêm bát mà
lại chậm hơn, nên không bật.

## Vì sao ba tùy chọn này

Mỗi tùy chọn đã được thử riêng trên HEXA4 và không được bật: OPOLX và OPOLF nằm trong nhiễu, POSV thắng thua ngang
nhau trên bảng BTC và làm tổng brand/ngày thấp hơn một chút trên bản đồ tổng hợp thiếu xăng. Các lần thử riêng lẻ
không thấy được hai tùy chọn có thể bổ sung cho nhau, nên HEXA4U thử chúng theo tổ hợp (26/11):

1. **Sàng lọc.** Sáu tùy chọn đang tắt (kiểu đường đi, REACT, SEEK, OPOLX, OPOLF, POSV), mỗi cái tắt hoặc bật ở
   giá trị đã thử riêng, theo một thiết kế giai thừa phân đoạn 2^(6-2): 16 tổ hợp, gồm tất cả tắt (= HEXA4) và tất
   cả bật. Mỗi tùy chọn bật trong 8 tổ hợp và mỗi cặp bật chung trong 4, nên tác động chính của từng tùy chọn tách
   được khỏi tương tác hai tùy chọn. Chạy trên các bản sao bảng BTC luyện tập (players = 1) và bản đồ tổng hợp,
   loại xe cố định, cùng ngân sách mỗi ngày.
   - SEEK (dây xăng) có hại rõ ở mọi tổ hợp: mất tổng brand/ngày trên các bản đồ thiếu xăng.
   - OPOLF, POSV, OPOLX đều cộng thêm bát; kiểu đường đi và REACT gần như không đổi gì.
   - Không cặp tùy chọn nào cộng hưởng hay triệt tiêu nhau rõ rệt: các tác động gần như cộng thẳng.
2. **Xác nhận.** Tổ hợp được dự đoán tốt nhất (OPOLX + OPOLF + POSV, không nằm trong 16 tổ hợp sàng lọc) đấu với
   HEXA4 theo cặp cùng seed trên mọi bản đồ (cả những bản đồ không dùng lúc sàng lọc), seed mới.
   - Thắng nhiều cặp hơn hẳn số cặp thua, cả trên bảng BTC lẫn bản đồ tổng hợp; brand toàn trận không bao giờ thấp
     hơn; tổng brand/ngày cao hơn trên bản đồ tổng hợp (trên bảng BTC cả hai đều đã tối đa); thêm vài bát mỗi trận.
   - OPOLF một mình, và cùng tổ hợp có thêm kiểu đường đi, đều kém tổ hợp ba tùy chọn này.

Giới hạn: loại xe được cố định trong các lần đấu (bước chọn xe chỉ được kiểm tra ở ngân sách thật trên vài bảng),
ngân sách đấu là 15 s/ngày, mỗi bản đồ một seed ở mỗi vòng. Bảng giá trị vị trí của POSV tốn tối đa 0.4 s và không
quá 5% thời gian còn lại của mỗi lần gọi.

Chạy:

```
python -m hexa4u.offline --question <bản đồ>.json --seconds 15
python hexa4u/host_solver.py      # bộ giải ngoài cho host client (hoặc hexa4u/hexa4u_host.cmd)
```

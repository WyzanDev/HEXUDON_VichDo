# HEXA – solver cửa sổ trượt 3 ngày

Lời giải mới, viết lại từ đầu, không dựa trên các solver cũ trong `src/hexudon_solver` hay `room/solver`.

## Ý tưởng

- **Cửa sổ trượt:** mỗi ngày i giải chung các ngày i, i+1, i+2, chỉ nộp ngày i, hôm sau giải lại với dữ liệu thật. Lời giải hôm trước (phần ngày i+1, i+2) được dùng làm điểm xuất phát ấm.
- **So sánh nghiệm theo thứ tự:**
  1. số brand của các ngày đã qua hợp với các ngày trong cửa sổ;
  2. tổng brand mỗi ngày có trọng số 4:1:1 (ngày i nặng nhất; còn 2 ngày thì 4:1, còn 1 ngày thì 1);
  3. `0.9·udon có trọng số / cận trên + 0.1·xăng nhỏ nhất / fuelLimits`, cùng trọng số 4:1:1, tức 4/6, 1/6, 1/6.
  - Trọng số 4 dùng khi tìm lời giải mỗi ngày (`DAY_W0`). Khi chọn loại xe, ngày đầu dùng trọng số 2 (`TYPES_W0`). Cả hai nằm trong `hexa/solver.py`; khi thử nghiệm có thể ghi đè bằng biến môi trường `HEXA_DAY_W0` và `HEXA_TYPES_W0`.
- **Xe tuần tra** chỉ có biến quyết định là dãy điểm cần ghé, không tính đến xăng. Hết xăng thì đứng chờ.
- **Xe tiếp xăng** không được tìm kiếm mà chạy theo chính sách cố định:
  - chọn xe tuần tra sắp kẹt xăng sớm nhất;
  - đoán trước lộ trình của nó và tới chờ ở ô đầu tiên mình đến kịp, ưu tiên ô không phải đường bộ;
  - đổ xăng xong thì chọn xe kế tiếp.
- **Giao thông:**
  - phần do đội mình gây ra được mô phỏng chính xác từ chính kế hoạch đang xét;
  - cách server BTC đếm:
    - mỗi xe được tính tại ô nó đứng sau mỗi step, trừ sau step đầu tiên của ngày;
    - xe đang di chuyển vẫn được tính ở ô xuất phát.
    - `road_stay` của bộ replay chung (`src/hexudon_cli/core/day.py`) đếm khác (vị trí lúc bắt đầu mỗi step), nên HEXA dùng `Game.server_stays`;
  - phần của đội khác (`hexa/traffic.py`) được suy ra từ trạng thái đường hôm nay; các ô tắc cũ thoáng dần, tắc mới xuất hiện gần đó, giữ cùng mức tổng; luôn có một mức tắc tối thiểu;
  - khi chỉ có 1 đội (practice) thì phần của đội khác bằng 0.
- **Tìm kiếm (C++, `hexa/core/hexa.cpp`):**
  - beam search ngẫu nhiên tạo nghiệm đầu;
  - ALNS đa luồng: phá ngẫu nhiên / phá phần vô ích / phá theo vùng / phá một đoạn / phá một ngày của một xe;
  - sửa bằng chèn tốt nhất trong K vị trí ít đi vòng nhất, mỗi vị trí được chấm bằng mô phỏng đầy đủ;
  - chấp nhận nghiệm theo kiểu late acceptance.
  - Bảng đường đi ngắn nhất cho ngày i+1, i+2 được tính lại theo giao thông do nghiệm tốt nhất gây ra.
- **Chọn loại xe:** thử mọi tập xe tiếp xăng có tối đa n/2 xe.
  - Vòng 1: chấm nhanh mọi cấu hình song song.
  - Vòng 2: 4 cấu hình tốt nhất được giải đầy đủ. Chọn cấu hình có điểm cửa sổ 3 ngày đầu cao nhất.

## Lệnh

```bash
python -m hexa.offline --question .local/questions/m28_Q1.json --seconds 20
```

```bash
python -m hexa.play --game <question-id> --seconds 20 --threads 24
```

- `hexa.offline` chơi trọn trận tại máy bằng bộ mô phỏng luật `src/hexudon_cli/core/day.py`.
- `hexa.play` chơi một game BTC practice:
  - lấy token từ `room/config.json`;
  - chỉ ghi khi `board.is_practice` là true;
  - replay kiểm tra từng kế hoạch trước khi gửi và xác nhận lại ngày trên server ngay trước POST;
  - mỗi POST chỉ gửi một lần; nếu kết quả không rõ thì dừng và giữ nguyên journal.
  - Thêm `--reset` để reset game practice; điểm cũ được ghi vào journal trước khi reset.
  - Journal nằm ở `.local/hexa/runs/` (không commit).

Binary C++ được tự biên dịch vào `hexa/bin/` bằng `g++ -O2 -std=c++17 -pthread`.

Các driver (`offline`, `play`, `host_solver`) dùng chung cho HEXA và HEXA2 (`hexa2/README.md`). Chọn engine bằng `--engine hexa|hexa2` hoặc biến môi trường `HEXA_ENGINE`; mặc định là `hexa`.

## Chơi trên host bên thứ ba (IUHEXUDON)

`hexa/host_solver.py` biến HEXA thành một solver executable cho client `online_pvp_client.py` của host:
- client gửi JSON qua stdin;
- HEXA trả một dòng `{"types": ...}` hoặc `{"actions": ...}`.

Truyền file wrapper làm solver:
- Windows: `hexa\hexa_host.cmd`
- Linux: `hexa/hexa_host.sh`

```bash
python online_pvp_client.py <repo>\hexa\hexa_host.cmd --time 15 --server <url host> --game <game id> --team <tên đội>
```

- Chuỗi nhiều map: thay `--game <id>` bằng `--series <id>`.
- Giải Swiss hoặc Battle Royale: truyền id giải vào `--game`.
- `--time` là số giây giải mỗi ngày.
- Pha chọn xe luôn dùng 10 s, vì client chỉ chờ tối đa 15 s.
- Không dùng `--time auto`: tùy chọn đó cần `solver/maxtime.py` trong repo của host.

Cách hoạt động:
- Client chạy lại solver mỗi ngày, nên HEXA dựng lại các ngày trước từ `x_history`:
  - lưu lượng đường của mình, theo luật đếm của server BTC;
  - các brand đã ăn, tính bằng bộ replay chung.
- HEXA còn lưu state và log trong `.local/hexa/host/`; kế hoạch hôm trước được dùng làm điểm xuất phát.
- Mỗi kế hoạch được replay kiểm tra trước khi in ra. Kế hoạch lỗi bị thay bằng lệnh đứng chờ cả ngày.
- Lưu lượng đường được chia cho số đội trong trận, đếm từ số xe đối thủ trong `others` (lấy số lớn nhất đã thấy trong trận).
  - Pha chọn xe chưa thấy đối thủ nên giả định 2 đội.
  - `--players N` ép một số chia khác.

Giới hạn:
- Cần kiểm tra quy tắc chia lưu lượng trên nhiều quy mô trận.
- Host này đếm lưu lượng theo vị trí xe đầu mỗi step (giống `road_stay` của bộ replay chung). HEXA vẫn dự đoán bằng luật của server BTC; trạng thái đường của hôm nay luôn lấy từ host.
- Chưa biết quán mì có dùng chung kho giữa các đội không. HEXA giả định mỗi đội có kho riêng.
- Nếu config thiếu `busyThreshold` hoặc `jammedThreshold`, HEXA dùng 2 và 4.

Kiểm thử:
- Server giả chạy trên loopback: `python tests/fake_iuh_host.py --port 8765`.
- Kiểm thử đầu-cuối với client thật chỉ chạy khi biến môi trường `HEXA_PVP_CLIENT` trỏ tới `online_pvp_client.py`.

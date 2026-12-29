# HEXA2 – biến thể của HEXA

HEXA2 giữ nguyên mô hình của HEXA (`hexa/README.md`): xe tuần tra tìm theo dãy điểm, xe tiếp xăng chạy theo chính sách cố định, giao thông theo luật đếm của server BTC, so nghiệm theo 3 tiêu chí. Khác biệt:

- **Cửa sổ khi giải mỗi ngày:** 2 ngày (i, i+1), trọng số 5:1. Ngày cuối trận chỉ còn 1 ngày, trọng số 1.
- **Cửa sổ khi chọn loại xe:** 3 ngày đầu, trọng số 1:1:1.
- **Tìm kiếm** (`hexa2/core/hexa2.cpp`) sửa các điểm khiến HEXA ngừng tiến bộ sớm:
  - Bảng đường đi của ngày i+1 trở đi chỉ được dựng lại theo giao thông của nghiệm tốt nhất khi điểm của nghiệm đó không giảm. HEXA luôn dựng lại giữa hai pha, và việc này thường làm mất một phần lớn tiến bộ của pha đầu.
  - Có 3 epoch thay vì 2 pha. Sang epoch mới, 1/3 số luồng bắt đầu từ nghiệm tốt nhất chung; các luồng còn lại đi tiếp từ nghiệm tốt nhất của chính mình. Ở HEXA, pha 2 cho mọi luồng bắt đầu lại từ cùng một nghiệm.
  - Một luồng chỉ nhảy về nghiệm tốt nhất chung, hoặc phá mạnh (25% số điểm ghé) nghiệm tốt nhất của mình rồi sửa lại, sau 500 vòng không cải thiện. HEXA kéo luồng về nghiệm tốt nhất chung khoảng mỗi 200 vòng.
  - Bước sửa thử chèn thêm 2 quán ngẫu nhiên, nên lộ trình vẫn thêm được lượt ghé mới sau khi đã đủ brand. HEXA chỉ chèn lại các quán vừa bị gỡ.
  - 20% số vòng đảo ngược một đoạn lộ trình của một xe (2-opt) thay vì gỡ quán.
- **Hàm mục tiêu:** c3 chỉ gồm số bát có trọng số, không cộng điểm cho xăng còn lại. HEXA dành 10% c3 cho xăng nhỏ nhất cuối cửa sổ.
- **Chọn loại xe:**
  - Vòng 1 khi chọn loại xe dùng hết số luồng và chia đều thời gian luồng cho các cấu hình. HEXA dùng mỗi luồng cho một cấu hình nên với 5 xe chỉ dùng 16/24 luồng.
    - Mỗi cấu hình có 1 luồng suốt vòng.
    - Luồng dư được cắt thành đoạn thời gian bằng nhau và chia xoay vòng. Với 5 xe, mỗi cấu hình được thêm 1 luồng trong nửa vòng.
- Biến môi trường để thử nghiệm: `HEXA2_STALL` (mặc định 500), `HEXA2_EPOCHS` (3), `HEXA2_KICK` (0.25), `HEXA2_BIN`.
  - `HEXA2_SYNC=1`: dùng lại cách kéo luồng định kỳ của HEXA.
  - `HEXA2_RESTART_ALL=1`: mọi luồng bắt đầu epoch mới từ nghiệm chung.
  - `HEXA2_INIT_FRAC` (0.15), `HEXA2_INIT_CAP` (1.5): thời gian beam init = min(FRAC × thời gian còn lại, CAP giây).
  - `HEXA2_FUEL_W` (0): trọng số của phần xăng nhỏ nhất trong c3; phần số bát có trọng số 1 − FUEL_W.
  - `HEXA2_EXTRA` (2): mỗi lần sửa thử chèn thêm n quán ngẫu nhiên. Với 0, sau khi đủ brand tìm kiếm chỉ xếp lại các lượt ghé sẵn có, không thêm được lượt ghé mới.
  - `HEXA2_2OPT` (0.2): xác suất một vòng ALNS đảo ngược một đoạn lộ trình của một xe (2-opt) thay vì gỡ quán.
  - Ba giá trị trên là mặc định từ 2026-11-17 (`PROJECT_STATUS.md`). Cách chạy cũ: `HEXA2_FUEL_W=0.1 HEXA2_EXTRA=0 HEXA2_2OPT=0`.

## Lệnh

Các driver dùng chung mã với `hexa/`, chỉ khác engine:

```bash
python -m hexa2.offline --question .local/questions/m28_Q1.json --seconds 15 --types-seconds 15
```

```bash
python -m hexa2.play --game <question-id> --seconds 15 --types-seconds 15 --threads 24
```

- Có thể chọn engine bằng `--engine hexa2` trong `hexa.offline`, `hexa.play`, `hexa/host_solver.py`.
- Host bên thứ ba: truyền `hexa2\hexa2_host.cmd` (Windows) hoặc `hexa2/hexa2_host.sh` làm solver cho `online_pvp_client.py`.
- Journal, state và log nằm ở `.local/hexa2/` (không commit).
- Binary tự biên dịch vào `hexa2/bin/hexa2.exe`.

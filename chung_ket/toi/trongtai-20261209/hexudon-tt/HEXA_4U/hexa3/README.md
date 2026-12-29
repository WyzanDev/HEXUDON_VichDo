# HEXA3 – biến thể của HEXA2

HEXA3 giữ nguyên mô hình, cửa sổ và trọng số của HEXA2 (`hexa2/README.md`):

- giải mỗi ngày trên cửa sổ 2 ngày, trọng số 5:1;
- chọn loại xe trên 3 ngày đầu, trọng số 1:1:1;
- beam init, rồi ALNS song song với late acceptance qua 3 epoch;
- mọi ứng viên được chấm bằng mô phỏng từng bước theo luật server.

Khác biệt (`hexa3/core/hexa3.cpp`):

- **Tìm theo 2 pha** (`HEXA3_P1`, mặc định 0.6):
  - Pha 1: giải riêng ngày i trong 60% thời gian.
  - Pha 2: mọi plan khởi đầu của cửa sổ đi tiếp từ lộ trình ngày i đó.
  - Lý do: tìm chung cả cửa sổ ngay từ đầu có thể làm tìm kiếm ngày i khó hơn.
- **Sắp lại lộ trình ngày i theo thời gian đi** (`HEXA3_POLISH`, 0.1): 10% số vòng ALNS chạy 2-opt bất đối xứng và or-opt trên lượt ghé ngày i của một xe.
- **Đỗ lại ở quán cuối ngày** (`HEXA3_PARK`, 1): xe tuần tra đang đứng ở quán không bắt đầu một chặng không kịp tới trước khi hết ngày. Xe ở lại đó và lấy bát ngay đầu ngày sau, như mọi đội đối thủ.
- **Xe tiếp xăng:**
  - `HEXA3_RNEAR` (1): hẹn gặp ở ô rẻ nhất cho xe tiếp xăng (đường đi + 2 nếu là ô đường + 3 cho mỗi bước xe tuần tra phải chờ), thay vì ô đầu tiên tới kịp.
  - `HEXA3_RPARK` (1): khi rảnh thì rời ô đường.
  - `HEXA3_TOPUP` (1): xe tuần tra đã hết lượt ghé mà bình chưa đầy được coi như hết xăng vào cuối ngày. Nhờ vậy xe tiếp xăng còn thời gian sẽ đổ đầy nó trước ngày sau.
    - Không có luật này, xe tiếp xăng luôn bận với một lần hết xăng dự đoán khác.
    - Hậu quả: một xe đã cạn có thể nằm im nhiều ngày liền trên map ít xăng.
  - `HEXA3_TOPTIE` (1): khi nhiều xe có cùng thời điểm hết xăng dự đoán (ví dụ nhiều xe chờ đổ đầy cuối ngày), xe ít xăng nhất được phục vụ trước. Trước đây xe có chỉ số nhỏ luôn thắng.
  - `HEXA3_LAZY` (`0`): bật lên thì xe tiếp xăng chỉ phục vụ các lần hết xăng dự đoán, không đuổi theo xe ít xăng nhất. **Không dùng**.
- **Chỉ đỗ trước chặng đi được trong một ngày** (`HEXA3_PARKFIX`, 1): luật PARK cũ giữ xe đứng mãi ở quán nếu chặng tiếp theo dài hơn một ngày. Xe khi đó không bao giờ hết xăng trong dự đoán nên không được đổ xăng.
- **Giá trị của trạng thái cuối cửa sổ** (`HEXA3_TFUEL`, mặc định 0.5):
  - Khi cửa sổ chưa chạm ngày cuối trận, mỗi xe tuần tra đáng w × (phần của nó trong cận bát của ngày sau), trừ phần của ngày sau mà xe sẽ đứng chờ vì cạn xăng.
  - Phần đứng chờ = max(0, số bước để xe tiếp xăng gần nhất tới − số bước xăng còn đủ đi), chia cho số bước của ngày sau cửa sổ.
  - Driver gửi dòng `final <cửa sổ chạm cuối trận> <số bước ngày sau>` cho lõi. Ở cửa sổ cuối trận, xăng còn lại không có giá trị.
  - Ở pha 1 (giải riêng ngày i), ngày sau là ngày i+1, nên trọng số chỉ bằng trọng số ngày i+1 so với ngày i (1/5; `HEXA3_TFP1`).
  - Lý do: cửa sổ nhiều ngày không thấy cái giá của việc vét cạn bình ở góc xa.
  - Trọng số có thể điều chỉnh để cân bằng việc giữ xăng và thu bát.
  - `HEXA3_TFMODE=1`: dùng min(1, xăng / (`HEXA3_TFNEED` × số bước))^`HEXA3_TFEXP`, không tính khoảng cách tới xe tiếp xăng. `HEXA3_TFSPF` (1,5): số bước đi được trên một đơn vị xăng.
- **Dừng sớm** (`HEXA3_EARLY`, 1.0): khi nghiệm đạt cận trên của cửa sổ (đủ brand mọi ngày, đủ mọi bát mà kho cho phép), tìm kiếm và beam init dừng ngay.
  - Khi pha 1 đã đạt cận trên, pha 2 chỉ được tối đa 1 s.
  - Điều này chỉ rút ngắn thời gian phản hồi (TC4), không đổi nghiệm.
- **Bộ nhớ dự đoán hết xăng** (`HEXA3_PCACHE`, 1): dùng lại dự đoán khi số lần đổ xăng và ngày chưa đổi. Kết quả giống hệt khi không cache (`HEXA3_SELFTEST=1` tự kiểm tra), mô phỏng nhanh hơn 10–40%.
- **Thêm quán vào ngày i** (`HEXA3_ORIENT`, 0.2; từ 19/11):
  - 20% số vòng ALNS chọn một xe tuần tra.
  - Với xác suất `HEXA3_ODROP` (0.5), bỏ một lượt ghé ngày i ngẫu nhiên rồi thêm 2 quán; còn lại thêm 1 quán. Quán thêm vào là quán xe chưa ghé, chọn ngẫu nhiên trong 3 quán có đường vòng rẻ nhất.
  - Sau đó sắp lại lượt ghé ngày i: 2-opt / or-opt, rồi `HEXA3_OKICKS` (5) lần khởi động lại từ một phép đổi đoạn (double bridge).
  - Chỉ giữ khi tổng thời gian đi theo bảng khoảng cách ngày i vẫn vừa trong ngày. Sau đó ứng viên được chấm bằng mô phỏng như mọi phép khác.
  - Lý do: `repair` chỉ chèn từng quán và `polish` giữ nguyên tập quán.
- **Khởi động lại trong `polish`** (`HEXA3_PKICKS`, mặc định 0): số lần khởi động lại từ phép đổi đoạn sau 2-opt / or-opt.
- **Chọn nghiệm theo luật trận ở cửa sổ cuối** (`HEXA3_FINALSEL`, 1; từ 19/11):
  - Ở cửa sổ chạm ngày cuối trận, trọng số 5:1 chỉ dùng để dẫn hướng tìm kiếm.
  - Lõi giữ thêm nghiệm tốt nhất theo luật trận: brand toàn trận, rồi tổng brand/ngày không trọng số.
  - Nộp nghiệm đó nếu nó nhiều brand hơn nghiệm tốt nhất theo trọng số. Bát của ngày cuối chỉ là dự đoán nên không dùng để đổi.
  - Lý do: trọng số có thể hòa điểm cho các tổ hợp brand/ngày khác nhau.
- Đặt mọi biến trên về 0 (trừ `HEXA3_LAZY`, vốn đã là 0) thì lõi chạy theo luật của HEXA2.
- Bản HEXA3 trước ngày 18/11 trưa (chưa có ba thay đổi trên): `HEXA3_TOPTIE=0 HEXA3_PARKFIX=0 HEXA3_TFUEL=0`.
- Bản HEXA3 ngày 18/11 (chưa có `ORIENT` và `FINALSEL`): `HEXA3_ORIENT=0 HEXA3_FINALSEL=0`.
- Các biến của HEXA2 vẫn dùng được với tiền tố `HEXA3_`: `STALL`, `EPOCHS`, `KICK`, `SYNC`, `RESTART_ALL`, `INIT_FRAC`, `INIT_CAP`, `FUEL_W`, `EXTRA`, `2OPT`.
- `HEXA3_FINAL_W0` (Python, mặc định 5): trọng số ngày i ở cửa sổ cuối trận (ngày D−2). Dùng cho thử nghiệm.

## Lệnh

Các driver dùng chung mã với `hexa/`, chỉ khác engine:

```bash
python -m hexa3.offline --question .local/questions/example.json --seconds 15 --types-seconds 15
```

```bash
python -m hexa3.play --game <question-id> --seconds 15 --types-seconds 15 --threads 24
```

- Có thể chọn engine bằng `--engine hexa3` trong `hexa.offline`, `hexa.play`, `hexa/host_solver.py`.
- Host bên thứ ba: truyền `hexa3\hexa3_host.cmd` (Windows) hoặc `hexa3/hexa3_host.sh` làm solver cho `online_pvp_client.py`.
  - `host_solver` dùng `min(--time, endsAt − now − 3 s)` mỗi ngày.
  - Muốn dùng gần hết thời gian của ngày thì truyền `--time` lớn hơn thời lượng ngày.
- Journal, state và log nằm ở `.local/hexa3/` (không commit).
- Binary tự biên dịch vào `hexa3/bin/hexa3.exe`.

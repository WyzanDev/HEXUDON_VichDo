# Trọng tài HEXA4U + ALNS: chạy test trên máy Windows (WSL) và thi bằng 2 máy

## Trọng tài làm gì

Mỗi ngày của trận:

1. **Hai solver cùng lập kế hoạch cho hôm nay**, trong cùng một cửa sổ W (ngày 45 s thì W ≈ 41 s):
   - **Máy 1** chạy ALNS, giữ kết nối với BTC và chạy trọng tài.
   - **Máy 2** chạy HEXA4U, nhận việc qua mạng LAN.
2. **Trọng tài chấm 2 ngày.** Luật lấy theo HEXA5duo trong repo `procon2026-hexa`:
   - **Hôm nay:** replay đúng từng kế hoạch, ra số brand, số servings, vị trí và xăng cuối ngày.
   - **Ngày mai** (trừ ngày cuối): từ trạng thái cuối ngày của mỗi kế hoạch, cả HEXA4U lẫn ALNS lập thử ngày mai
     trong khoảng 2,5 s. Đường ngày mai đoán theo luật của server. Lấy kết quả ngày mai tốt hơn của hai bên.
   - **So sánh** theo đúng thứ tự TC1 → TC2 → TC3 trên cả hai ngày. Hòa hoàn toàn thì giữ ALNS.
3. **Nộp kế hoạch thắng.** Trong lúc chờ, các kế hoạch ALNS tìm được đã được nộp trước làm lưới an toàn. Vì vậy máy 2
   hay trọng tài có lỗi thì vẫn còn bài của ALNS.

**Pha chọn xe: mặc định dùng của ALNS** (ghi trong file `hexudon-tt/chon_xe.txt`). Lý do:
- ALNS chọn xe bằng mô phỏng, xong trong khoảng 6–30 s.
- HEXA4U chọn xe bằng cách cũ (FLEET v1). Chính repo HEXA ghi rằng trên 6 bảng BTC, cách này chọn đúng số xe tiếp xăng
  18/24 lần, còn cách mới h3 đúng 24/24.
- **Điều đáng ngờ:** ở match 103, đội vu (nhất cả 4 câu) chọn xe tiếp xăng khác ALNS ở cả 4 map, và HEXA4U cũng chọn
  khác ALNS ở LV31. Vì vậy bản test đầy đủ đo **cả hai cách chọn xe**. Đội hình HEXA4U thắng thì đổi một dòng trong
  `chon_xe.txt` thành `hexa`.

## Trong gói

```
PROCON_TT/
  hexudon-tt/          gói thi: client + ALNS (solution/) + HEXA4U (HEXA_4U/) + trọng tài (trongtai/)
    thi, kiemtra, xem  như gói cũ; solver.txt trỏ vào trọng tài
    may2               MÁY 2: bật worker HEXA4U
    kiemtra_may2       MÁY 1: kiểm tra máy 2
    may2.txt           (bạn tạo) địa chỉ + khóa của máy 2
    chon_xe.txt        ai chọn xe: alns (mặc định) hoặc hexa
    build_hexa.sh      biên dịch lại lõi HEXA4U nếu cần
  host/                server giả lập + map LV31, LV05 (Q01, Q02 của match 103) + LV01
    ghost/             traffic của luc và vu ghi từ match 103
  test_trongtai.sh     đo trọng tài tuần tự trên MỘT máy
  tt_summary.py        lập bảng kết quả
  thu_2may.sh          diễn tập thi bằng 2 máy, không cần BTC
```

---

## Phần A. Chạy test trên máy Windows mới (một máy)

Máy đã cài WSL + Ubuntu ở `D:\PROCON\WSL` và đã chạy được `./thu_local.sh` theo `HUONG_DAN_WINDOWS.md`.

### A1. Chép gói

1. Trên Windows, chép `PROCON_TT.zip` vào `D:\PROCON\`.
2. Mở Ubuntu, gõ lần lượt:

```bash
cd ~ && cp /mnt/d/PROCON/PROCON_TT.zip ~/ && unzip -o ~/PROCON_TT.zip -d ~
```

```bash
cd ~/PROCON_TT && chmod +x *.sh *.py hexudon-tt/{thi,xem,kiemtra,may2,kiemtra_may2,build_hexa.sh} hexudon-tt/solution/bin/* hexudon-tt/HEXA_4U/hexa4u/bin/* hexudon-tt/trongtai/*.py hexudon-tt/trongtai/*.sh
```

```bash
ls ~/PROCON_TT
```

Lệnh cuối phải in ra: `HUONG_DAN_TRONG_TAI.md  hexudon-tt  host  test_trongtai.sh  thu_2may.sh  tt_summary.py`.

### A2. Thử nhanh (khoảng 6 phút)

```bash
cd ~/PROCON_TT && ./test_trongtai.sh quick
```

Bản thử nhanh chạy LV31 trong 3 ngày × 12 giây, mỗi kiểu một trận (ALNS một mình, HEXA4U một mình, trọng tài).
Đạt khi dòng đầu ghi `traffic luc+vu: có` và cuối cùng in ra bảng có đủ 3 cột TC, không cột nào là `—`. Trên laptop
(8 luồng), bản này ra:

```
| LV31 | alns | 1 | 32/96/355 | 32/96/357 | 32/96/354 | alns 3 |
```

Đây chỉ là kiểm tra chạy được; 3 ngày ngắn trên máy yếu không nói được bên nào hơn.

### A3. Test đầy đủ (khoảng 2 giờ)

Trước khi chạy: cắm sạc, tắt Sleep, tắt các chương trình nặng. Sau đó:

```bash
cd ~/PROCON_TT && ./test_trongtai.sh
```

Bản đầy đủ làm như sau:
- Map: Q01 = LV31 và Q02 = LV05 của match 103, đủ 10 ngày, giây thật của map (45 s/ngày).
- Với mỗi map và mỗi cách chọn xe (ALNS, HEXA4U): chọn xe **một lần** với đúng giây chọn xe thật, rồi dùng chung đội
  hình đó cho 3 trận:
  - `alns`: ALNS một mình, cả ngày.
  - `hexa`: HEXA4U một mình, cả ngày.
  - `duo`: trọng tài. HEXA4U chạy trước, ALNS chạy sau, mỗi bên cùng cửa sổ W và dùng đủ luồng. Như vậy công bằng
    giống hệt 2 máy chạy song song, chỉ tốn gấp đôi thời gian thực.
- Server giả lập đặt ngày rất dài để chạy tuần tự kịp. Còn thời gian của solver vẫn tính theo giây thật của map.
- **Có traffic thật của luc và vu** ghi từ match 103 (`host/ghost/LV31.json`, `LV05.json`):
  - Mỗi ngày, server giả lập cộng lượt đứng đường của hai đội đó vào traffic chung, rồi chia cho 3 đội như trận thật.
  - Đã kiểm: chơi lại đúng bài nộp của huy thì tình trạng đường khớp 100% mọi ngày, và điểm ra đúng như trận thật
    (847 ở Q01, 864 ở Q02).
  - Bảng kết quả in kèm điểm thật của vu, huy, luc để so (chỉ so được với bản đầy đủ 10 ngày).
  - Hạn chế: luc và vu "đóng băng", tức đi y như trận cũ, không phản ứng lại xe của mình.
  - Muốn tắt traffic này: `GHOST=0 ./test_trongtai.sh`.

Muốn chạy lặp để bớt nhiễu (ALNS không tất định), mỗi lần thêm khoảng 2 giờ:

```bash
REPS=2 ./test_trongtai.sh
```

**Kết quả** nằm ở `~/PROCON_TT/host/tt_runs/<giờ>/KET_QUA.md`. Chép file đó ra ổ D để gửi lại:

```bash
cp ~/PROCON_TT/host/tt_runs/*/KET_QUA.md /mnt/d/PROCON/
```

Đọc bảng như sau:
- **Bảng 1:** mỗi dòng là một map và một cách chọn xe, các cột là TC1/TC2/TC3 của 3 kiểu. Cột cuối cho biết trọng tài
  đã chọn ALNS hay HEXA4U bao nhiêu ngày.
- **Cộng dồn:**
  - So `duo` với `alns` và với `hexa` **cùng dòng "xe theo"**: trọng tài có lợi khi `duo` hơn cả hai.
  - So `duo` của "xe theo alns" với `duo` của "xe theo hexa": cái nào hơn (TC1, rồi TC2, rồi TC3) thì ghi vào `chon_xe.txt`.
- **Thời gian:** cột "dư ít nhất" phải dương. Đó là số giây còn trước hạn thật của ngày sát nhất, tính như khi
  2 máy chạy song song.

Lưu ý: 2 map × 1 lần còn ít để kết luận chắc chắn. Mỗi map-seed nhiễu khoảng ±5 TC2, nên chênh nhỏ có thể chỉ là nhiễu.
Luc và vu chỉ là traffic ghi sẵn, nên chỉ một đội của mình được chấm điểm.

---

## Phần B. Thi bằng 2 máy

Cả hai máy đều cài theo `HUONG_DAN_WINDOWS.md` (WSL, Ubuntu, `python3 unzip curl g++`) rồi làm bước A1. Hai máy nên
**cắm dây LAN chung một switch hoặc router**.

### B1. MÁY 2 (HEXA4U): mở mạng cho WSL (một lần)

WSL2 mặc định nằm sau NAT, nên máy khác không gọi vào được. Hãy làm theo **cách 1** nếu máy chạy Windows 11 bản
22H2 trở lên (`winver`), còn lại thì làm **cách 2**.

**Cách 1: Windows 11 (mirrored).**

1. Mở Notepad, dán 2 dòng sau rồi lưu thành `C:\Users\<TÊN_WINDOWS>\.wslconfig`. Khi lưu, chọn
   *Save as type: All files* để file không bị thêm đuôi `.txt`.

   ```
   [wsl2]
   networkingMode=mirrored
   ```

2. Mở **PowerShell (Run as administrator)** và chạy 3 lệnh. Lệnh 2 và 3 chỉ mở cổng 8765 vào máy này.

   ```powershell
   wsl --shutdown
   ```

   ```powershell
   New-NetFirewallRule -DisplayName "PROCON TT 8765" -Direction Inbound -Protocol TCP -LocalPort 8765 -Action Allow
   ```

   ```powershell
   New-NetFirewallHyperVRule -Name "PROCON-TT-8765" -DisplayName "PROCON TT 8765" -Direction Inbound -VMCreatorId '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}' -Protocol TCP -LocalPorts 8765 -Action Allow
   ```

3. Mở lại Ubuntu.

**Cách 2: Windows 10 (portproxy).** Làm lại mỗi khi khởi động lại máy, vì IP của WSL có thể đổi.

1. Trong Ubuntu, gõ `hostname -I` và ghi lại IP đầu tiên (dạng `172.x.x.x`).
2. Trong PowerShell (admin), thay `<IP_WSL>` bằng IP vừa ghi:

   ```powershell
   netsh interface portproxy add v4tov4 listenport=8765 listenaddress=0.0.0.0 connectport=8765 connectaddress=<IP_WSL>
   ```

   ```powershell
   New-NetFirewallRule -DisplayName "PROCON TT 8765" -Direction Inbound -Protocol TCP -LocalPort 8765 -Action Allow
   ```

3. Địa chỉ của máy 2 là **IP Windows** (gõ `ipconfig`, xem dòng IPv4 của card LAN), **không** phải IP 172.x.

### B2. MÁY 2: bật worker (mỗi lần thi)

```bash
cd ~/PROCON_TT/hexudon-tt && ./may2
```

Worker in ra một dòng dạng `http://192.168.1.23:8765 3f9a0c...`. Đó là địa chỉ và khóa; chép nguyên dòng đó (với cách 2,
thay IP bằng IP Windows). **Để cửa sổ này mở suốt trận.** Mỗi lần máy 1 gọi, worker in một dòng nhật ký.

### B3. MÁY 1 (ALNS + trọng tài + client)

Tạo `may2.txt` và dán dòng của máy 2 vào (lưu bằng Ctrl+O, Enter; thoát bằng Ctrl+X):

```bash
cd ~/PROCON_TT/hexudon-tt && nano may2.txt
```

Kiểm tra máy 2. Lệnh này phải in ✅ máy 2 trả lời và ✅ lõi HEXA4U:

```bash
./kiemtra_may2
```

Diễn tập cả hệ thống 2 máy trên server giả lập (khoảng 2 phút):

```bash
cd ~/PROCON_TT && ./thu_2may.sh
```

Diễn tập đạt khi in ra `TỔNG KẾT` và các dòng `ngày N: chọn alns/hexa`, mà không có dòng `⚠️` nào báo lỗi máy 2.

Thi thật: sửa `url.txt` và `token.txt` như gói cũ, rồi chạy:

```bash
cd ~/PROCON_TT/hexudon-tt && nano url.txt && nano token.txt
```

```bash
./kiemtra 14
```

```bash
./kiemtra_may2 && ./thi 14
```

Chỉ máy 1 chạy `./thi`; máy 2 chỉ chạy `./may2`.

### Khi có sự cố trong trận

- **Máy 2 tắt hoặc rớt mạng:** không cần làm gì. Trọng tài vẫn nộp ALNS; nhật ký ghi `err_hexa`.
- **Muốn bỏ hẳn máy 2:** xóa hoặc đổi tên `may2.txt`. Từ ngày sau, máy 1 chạy ALNS một mình với cả ngày.
- **Client bị tắt giữa chừng:** chạy lại `./thi 14 --from Q0x` như cũ.
- **Nhật ký trọng tài:** `hexudon-tt/trongtai/state/arbiter.jsonl`, mỗi ngày một dòng. Dòng gồm điểm 2 ngày của từng
  bên, bên được chọn, thời gian từng phần, và lỗi của máy 2 nếu có.

## Lỗi hay gặp

| Triệu chứng | Cách xử lý |
|---|---|
| `kiemtra_may2`: không kết nối được | máy 2 chưa chạy `./may2`; sai IP; chưa làm bước B1; thử `ping IP-máy-2` |
| `kiemtra_may2`: sai khóa | chép lại đúng dòng máy 2 in ra (khóa lưu ở `trongtai/worker_key.txt` trên máy 2) |
| `kiemtra_may2`: thiếu lõi HEXA4U | trên máy 2: `cd ~/PROCON_TT/hexudon-tt && ./build_hexa.sh` |
| khứ hồi > 150 ms | dùng dây LAN thay Wi-Fi |
| test báo `client thoát mã` / cột `—` | xem `host/tt_runs/<giờ>/run_<id>/client.log` và `host.log` |
| cổng 8000/8001 bận | `PB=9000 PH=9001 ./test_trongtai.sh` |
| `Permission denied` | chạy lại lệnh `chmod` ở bước A1 |

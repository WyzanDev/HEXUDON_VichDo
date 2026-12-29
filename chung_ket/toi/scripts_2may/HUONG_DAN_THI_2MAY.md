# Thi 2 máy: Phú (chính) + KAI (phụ) qua một hub LAN

- **Phú:** máy duy nhất nối server BTC. Chạy client, ALNS và trọng tài.
- **KAI:** chạy HEXA4U và trả lời giải cho Phú qua dây LAN. KAI không lên mạng BTC.
- **Một dây BTC chia cho hai máy:** cắm dây BTC vào hub, rồi nối hub sang Phú và KAI. Phú lên mạng BTC. KAI chỉ có IP riêng
  `10.99.99.1`, không gateway, không IPv6, và firewall chặn mọi gói gửi ra ngoài `10.99.99.0/24`. Vì vậy BTC không thấy KAI.

Mọi thao tác đều làm trên **máy Phú**. KAI chỉ cần bật máy và đăng nhập Windows.

## LỆNH THI NHANH (Ubuntu trên máy Phú)

| Việc | Lệnh |
|---|---|
| Kiểm tra mọi thứ (phải ra `✅ PASS HẾT`) | `~/procon/kiemtra_2may.sh` |
| Kiểm tra thêm server BTC + token + match | `~/procon/kiemtra_2may.sh <MATCH>` |
| Sửa url / token BTC (xem mục "Sửa url.txt và token.txt") | `cd ~/procon/hexudon-tt && nano url.txt` · `nano token.txt` |
| Xem các câu của match | `cd ~/procon/hexudon-tt && ./thi <MATCH> --list` |
| **THI** (pending thì tự đếm ngược và chờ; Ctrl+C để dừng) | `cd ~/procon/hexudon-tt && ./thi <MATCH>` |
| Thi từ một câu | `cd ~/procon/hexudon-tt && ./thi <MATCH> --from Q03` |
| Xem trận trên trình duyệt (rồi mở http://127.0.0.1:8090) | `cd ~/procon/hexudon-tt && ./xem <MATCH>` |
| Bật lại máy KAI bằng tay | `~/procon/may2_lan.sh start` |
| Xin lại IP mạng BTC ngay | bấm đúp `XIN_DHCP.bat` trên Desktop (không hỏi Yes; đừng bấm giữa trận) |

**Có dòng FAIL / đổi mạng / lỡ đóng cửa sổ giữ kết nối:** bấm đúp `BAT_DAU_THI.bat` trên Desktop → bấm **Yes**.
**Trước khi vào trận:** tắt Wi-Fi của Phú (BTC cấm Wi-Fi/4G).

## Mỗi lần bật máy / mỗi buổi thi: KHÔNG cần làm gì

1. Bật KAI và đăng nhập Windows. Bật Phú và đăng nhập Windows. Cắm sạc cho cả hai; cả hai đã tắt chế độ ngủ khi cắm sạc.
2. Khi Phú đăng nhập, Windows tự chạy `PROCON_GIU_KET_NOI_KAI.bat` (thư mục Startup). File này mở một cửa sổ **thu nhỏ**
   tên "PROCON giu ket noi KAI", chạy `phu_thi.sh`:
   - bật worker HEXA4U trên KAI và mở đường hầm;
   - lấy lại chứng chỉ server thi, mở cửa sổ log trên KAI, chạy kiểm tra;
   - sau đó giữ kết nối: rớt thì tự nối lại; KAI bật muộn thì cứ chờ.

   **Đừng đóng cửa sổ này.**
3. Mở Ubuntu trên Phú và thi:
   ```bash
   cd ~/procon/hexudon-tt && ./thi 2
   ```
   Muốn xem lại cho chắc: `~/procon/kiemtra_2may.sh` phải in `✅ PASS HẾT`.

Những thứ Windows tự giữ lại sau khi tắt máy:
- Phú: IP BTC và `10.99.99.2`, cổng chuyển tiếp 2222, firewall, dòng ghim tên server thi trong file hosts.
- KAI: IP `10.99.99.1`, firewall chặn ra ngoài, tắt IPv6, dịch vụ SSH tự chạy.
- Hai máy: không tự ngủ khi cắm sạc.

## Xui rủi: chỉ cần bấm MỘT file trên Phú

Bấm đúp **`BAT_DAU_THI.bat`** trên Desktop và bấm **Yes**. Dùng khi:
- đổi chỗ, đổi mạng BTC, hoặc đổi `url.txt`;
- kiểm tra có dòng FAIL;
- lỡ đóng cửa sổ giữ kết nối.

File này làm lại tất cả: IP BTC (DHCP) và IP LAN, cổng 2222, ghim tên server thi, đồng bộ giờ với server BTC, không cho máy ngủ, bật KAI, đường hầm,
chứng chỉ, kiểm tra, giữ kết nối. Nếu cửa sổ giữ kết nối vẫn đang chạy thì file này chỉ kiểm tra.

Chỉ một trường hợp phải sửa ngay trên KAI: **KAI mất IP `10.99.99.1`** (ai đó đổi card Ethernet của KAI sang Auto). Xem bảng sự cố bên dưới.

## Ngày thi có dây BTC

**Chỉ sửa `url.txt` và `token.txt`.** Mạng BTC được tự xử lý.

1. Cắm dây BTC vào hub, chung với dây của Phú và KAI.
2. Sửa url và token theo BTC (cách làm ở mục **"Sửa url.txt và token.txt"** ngay dưới).
3. Không cần bấm gì: cửa sổ giữ kết nối tự gọi phần Windows (bấm `BAT_DAU_THI.bat` cũng được). Nó xin IP qua DHCP của BTC (IP `172.26.x.x`, DNS `172.26.0.1`), ghim lại và thêm `10.99.99.2` cho KAI.
   Không để card vừa DHCP vừa IP tĩnh: đã thử 09/12, Ubuntu (WSL NAT) gửi gói bằng `10.99.99.2` nên không vào được server BTC.
   Nó cũng đồng bộ giờ Windows với `procon26.vku.edu` như `timesync.cmd`.
   Trong kiểm tra, dòng "Phú có IP mạng BTC" phải là PASS.
4. Kiểm tra thêm server và match: `~/procon/kiemtra_2may.sh 14`
5. **Tắt Wi-Fi của Phú** (BTC cấm Wi-Fi/4G, VPN, proxy trong lúc thi).

Chỉ khi BTC **bắt đặt IP tay** (không có DHCP): ghi một dòng `IP/PREFIX GATEWAY DNS` vào `Desktop\PROCON_THI\btc.txt`,
ví dụ `192.168.10.23/24 192.168.10.1 192.168.10.1`, rồi bấm lại `BAT_DAU_THI.bat`.

## Sửa url.txt và token.txt

Hai file nằm cùng một thư mục trong Ubuntu của Phú:

| File | Trong Ubuntu | Mở từ Windows (dán vào thanh địa chỉ File Explorer) |
|---|---|---|
| `url.txt` | `/home/huy/procon/hexudon-tt/url.txt` | `\\wsl.localhost\Ubuntu\home\huy\procon\hexudon-tt\url.txt` |
| `token.txt` | `/home/huy/procon/hexudon-tt/token.txt` | `\\wsl.localhost\Ubuntu\home\huy\procon\hexudon-tt\token.txt` |

**Cách 1 (Ubuntu):**
```bash
cd ~/procon/hexudon-tt && nano url.txt
```
```bash
cd ~/procon/hexudon-tt && nano token.txt
```
Sửa xong: `Ctrl+O`, `Enter` để lưu, `Ctrl+X` để thoát.

**Cách 2 (Windows):** File Explorer → dán `\\wsl.localhost\Ubuntu\home\huy\procon\hexudon-tt` vào thanh địa chỉ →
chuột phải `url.txt` hoặc `token.txt` → Open with → Notepad → sửa → lưu.

**Viết gì trong file:**
- `url.txt`: một dòng, địa chỉ server BTC, hiện là `https://procon26.vku.edu`. Không có `/` ở cuối.
- `token.txt`: một dòng, token copy từ nút chìa khóa trên web BTC (chuỗi `eyJ…`). Dán cả `Bearer eyJ…` cũng được, client tự bỏ chữ
  `Bearer`. Không để dòng trống phía trước. Không gửi token cho ai.

**Sửa xong:**
- Đổi `url.txt` → không cần làm gì: cửa sổ giữ kết nối tự ghim tên server mới, lấy chứng chỉ và giờ trong ~30 s.
- Đổi `token.txt` → không cần làm gì. Token hết hạn giữa trận thì dán token mới vào file, client tự đọc lại, không phải tắt.
- Kiểm tra: `~/procon/kiemtra_2may.sh <MATCH>` phải có dòng "Server thi … trả lời" và `✅ PASS HẾT`.

## Những gì `BAT_DAU_THI.bat` tự lo khi đã có mạng BTC (đã gặp ở VKU, 09/12)

- **Ubuntu không ra được dải 10.99.99.x** khi card Ethernet của Phú có cả IP BTC: Windows mở cổng chuyển tiếp `2222` sang `10.99.99.1:22`.
  Cổng này chỉ mở cho card ảo của WSL. Các script tự chọn đường: vào thẳng KAI được thì đi thẳng, không thì đi qua cổng chuyển tiếp.
- **DNS chập chờn** khi Wi-Fi còn bật: tên server trong `url.txt` được hỏi qua DNS của BTC rồi ghim vào file hosts của Windows
  (dòng có `# PROCON-BTC`).
- **HTTPS với chứng chỉ tự ký** (Python báo `CERTIFICATE_VERIFY_FAILED`): `btc_ca.sh` tải CA chính thức của BTC
  `http://procon26.vku.edu/procon26-ca.crt` (lưu ở `hexudon-tt/procon26-ca.crt`), ghép thành `hexudon-tt/btc_ca_bundle.pem`;
  `./thi`, `./kiemtra`, `./xem` tự dùng file này (không cần `-k`).
- **Đồng bộ giờ** (BTC: lệch < 1 s là xanh): Windows lấy giờ từ server BTC 5 phút một lần và **đặt giờ ngay**
  (`MaxAllowedPhaseOffset=0`; mặc định Windows chỉnh rất chậm, đo 09/12 kẹt ở -0,37 s). Ubuntu tự theo giờ Windows sau ~1 phút.
  Sau khi sửa: cả hai lệch server ~0,005 s. `kiemtra_2may.sh` đo lệch giờ Ubuntu bằng NTP; lệch ≥ 1 s là FAIL.
  Chỉ đồng bộ giờ, không đụng card mạng: chuột phải `Desktop\PROCON_THI\dongbo_gio.ps1` → Run with PowerShell (admin).
- **Giới hạn của BTC: đọc 5 lần/s, ghi 2 lần/s mỗi đội** (tính chung mọi chương trình dùng cùng token). Client giãn GET ≥ 0,3 s
  (≤ 3,3/s) và POST ≥ 0,55 s (≤ 1,8/s). Luồng nộp dần bỏ lượt quá sát hạn để luôn chừa một lượt ghi cho bài nộp cuối.
  `./xem` đọc ≤ 1 lần/s. Đang thi thì đừng chạy thêm `./kiemtra`, có thể giành lượt đọc của client.
- **API trả 429**: client tự chờ đúng `Retry-After` rồi gửi lại (lượt đọc và lượt ghi tính riêng).
- **Không phải bấm Yes nữa:** lần đầu chạy với quyền admin, `setup_phu.ps1` tạo task `PROCON_SETUP_PHU` (đã tạo 09/12).
  Task chạy phần Windows (IP BTC, ghim tên, cổng 2222, giờ) khi đăng nhập, khi cửa sổ giữ kết nối mở, và
  **mỗi lần lưu `url.txt` hoặc `token.txt`** (thấy trong ~15 s): chưa có IP BTC thì xin DHCP (cắm dây BTC muộn cũng được,
  chỉ cần lưu lại `url.txt`); đã có thì giữ IP, ghim tên server mới, lấy chứng chỉ và giờ.
  Không thử DHCP định kỳ: lúc thử, card bỏ `10.99.99.2` ~15–30 s làm rớt KAI (09/12 ở nhà: cứ 3 phút rớt một lần, đã bỏ).
  Cổng 2222 chỉ tạo lại khi thiếu/sai, nên không làm rớt đường hầm tới KAI.
- **`XIN_DHCP.bat` trên Desktop** (chủ động): bỏ IP BTC đang ghim, xin IP mới của BTC ngay, ghim lại + giữ `10.99.99.2`,
  lấy chứng chỉ, in kết quả kiểm tra. Không hỏi Yes. KAI rớt ~30 s rồi tự nối lại, nên **đừng bấm giữa trận**.
  Dùng khi: vừa cắm dây BTC, đổi phòng/đổi dây, kiểm tra báo không vào được server BTC.
- **SSH sang KAI có hạn giờ:** ngay sau khi KAI bật máy, Ubuntu bên KAI có thể treo lâu (09/12: kẹt 7 phút 43 giây,
  kiểm tra báo "Worker trên KAI chưa chạy"). Giờ lệnh dừng worker tối đa 45 s, chờ worker bật tối đa 90 s, rồi thử lại.
- **KAI lỡ bị chuyển card Ethernet sang DHCP** (hoặc mất IP 10.99.99.1, có gateway, IPv6 bật lại, mất luật firewall):
  task `PROCON_KAI_GIU_LAN` trên KAI (SYSTEM, khi bật máy và mỗi phút) tự chạy lại `kai_chi_lan.ps1`.
  File ở `C:\PROCON\` của KAI, log `C:\PROCON\kai_giu_lan.log`. Thử 09/12: tắt luật firewall, 32 s sau tự bật lại.

## Màn hình `./thi` khi thi

Mỗi ngày chỉ hiện các dòng cần xem:
```
━━━ 📅 NGÀY 1/9 · 123 bước ━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  xăng [0, 313, 242, 438] · đường bận 2 · kẹt 0
    ↑ nộp  1  TC1  20 · TC2  40 · TC3  146  (ALNS, hôm nay 20 nhãn/55 bát)
    ↑ nộp  2  TC1  20 · TC2  40 · TC3  152  (HEXA, hôm nay 20 nhãn/61 bát)
  📊 Trọng tài chọn HEXA  (hôm nay: ALNS 20 nhãn/61 bát · HEXA 20 nhãn/61 bát; xét 2 ngày: ...)
  ✅ Bài chốt ngày 1: TC1  20 · TC2  40 · TC3  152  (HEXA, ...)  · 2 lần nộp
  ═══ TỔNG SAU NGÀY 1: TC1  20 · TC2  40 · TC3  152   | server: 20 nhãn, 152 bát ═══
```
- TC1 = số nhãn mì khác nhau đã ăn, TC2 = cộng dồn số nhãn mỗi ngày, TC3 = tổng bát mì: là điểm **sau hôm nay** nếu bài đó được giữ
  (trọng tài mô phỏng đúng hôm nay vì đã biết tắc đường hôm nay).
- "server: … nhãn, … bát" là số server BTC báo cho đội mình (để so; nhãn/bát phải khớp TC1/TC3).
- Match/câu còn **pending**: `./thi <MATCH>` hiện đếm ngược `⏳ PENDING · pha chọn xe mở sau 02:15` và chờ (không giới hạn),
  vào ngay khi pha chọn xe mở. Match chưa có câu nào cũng chờ. Chỉ dừng khi bấm **Ctrl+C**.
- Trong lúc giải, dòng `⏱ đang tối ưu ngày 5 (ngày cuối) · còn 21 s tới hạn nộp · đã nộp 3 lần` tự đếm mỗi giây.
  Solver chạy **tới hết hạn ngày** và chỉ nộp khi tìm được bài tốt hơn, nên có lúc vài chục giây không có dòng `↑ nộp` mới.
  Đó không phải treo: **đừng bấm Ctrl+C**. Hết ngày cuối, client in kết quả, bảng hạng, tổng kết match rồi tự thoát.
- Bảng hạng cuối câu hiện **tên đội** (lấy từ danh sách đội của match), không hiện id.
- Các dòng gỡ lỗi `[2026-…] [SỰ_KIỆN] …` chỉ còn trong file log (`hexudon-tt/client/reports/client_logs/`); lỗi vẫn hiện.
  Muốn hiện lại tất cả: `HEXUDON_VERBOSE=1 ./thi 2`.

## Lệnh hay dùng (Ubuntu trên Phú)

| Việc | Lệnh |
|---|---|
| Kiểm tra toàn bộ (PASS/WARN/FAIL) | `~/procon/kiemtra_2may.sh` |
| Kiểm tra toàn bộ + server BTC + match 14 | `~/procon/kiemtra_2may.sh 14` |
| Bật lại máy 2 bằng tay | `~/procon/may2_lan.sh start` |
| Tắt máy 2 | `~/procon/may2_lan.sh stop` |
| Xem log worker KAI từ Phú | `tail -f ~/procon/may2_lan.log` |
| Nhật ký trọng tài (mỗi ngày một dòng) | `tail -f ~/procon/hexudon-tt/trongtai/state/arbiter.jsonl` |

Trên **KAI** (Ubuntu), nếu cửa sổ log không tự mở:
```bash
tail -n 30 -F ~/PROCON_TT/hexudon-tt/trongtai/worker.log
```

## Khi có sự cố

| Hiện tượng | Xử lý |
|---|---|
| FAIL "KAI mở cổng SSH 22" | KAI chưa bật, hoặc dây chưa cắm hub. Trên Phú: `ping 10.99.99.1` (KAI chặn ping vào nên không trả lời cũng là bình thường; xem dòng SSH) |
| FAIL "Phú thiếu IP 10.99.99.2" | Bấm lại `BAT_DAU_THI.bat` và bấm Yes ở hộp admin |
| FAIL mục 3 (IP, DHCP, IPv6, firewall của KAI) | Trên KAI, PowerShell admin: `powershell -ExecutionPolicy Bypass -File kai_chi_lan.ps1` (bản ở `Desktop\PROCON_THI` của Phú; chép sang KAI) |
| FAIL "Trọng tài gọi được KAI" | `~/procon/may2_lan.sh start`, rồi chạy lại kiểm tra |
| KAI hỏng giữa trận | Không cần làm gì: trọng tài vẫn nộp ALNS. Muốn bỏ hẳn KAI thì đổi tên `hexudon-tt/may2.txt` |
| Thi xong, trả KAI về mạng thường | KAI: `kai_chi_lan.ps1 -Go`. Phú: `phu_lan_btc.ps1 -Go` (về `10.99.99.2`) |

## Các file

- Desktop của Phú: `BAT_DAU_THI.bat`, `XIN_DHCP.bat`, `HUONG_DAN_THI.md` (file này); `Desktop\PROCON_THI\`: `setup_phu.ps1` (card mạng Phú), `phu_lan_btc.ps1` (IP BTC + IP LAN), `btc.txt`,
  `kai_chi_lan.ps1` (chạy trên KAI)
- `~/procon/` (máy Phú, chỉ chứa thứ cần để thi; trên KAI gói vẫn ở `~/PROCON_TT`):
  - `phu_thi.sh`: bật KAI + kiểm tra + giữ kết nối
  - `kiemtra_2may.sh`: CLI kiểm tra · `ntp_lech.py`: đo lệch giờ với server BTC
  - `may2_lan.sh`, `kai_ssh.sh`: worker trên KAI + đường hầm · `btc_ca.sh`: chứng chỉ BTC
  - `setup_phu.ps1`, `phu_lan_btc.ps1`, `kai_chi_lan.ps1`: `dongbo_gio.ps1`, `BAT_DAU_THI.bat`: bản gốc của các file trên Desktop
  - `hexudon-tt/`: client thi (`thi`, `kiemtra`, `xem`), trọng tài, ALNS, HEXA4U · `host/`: bộ vẽ cho `./xem`
- `~/backup/`: mọi thứ khác (bản PROCON gốc, hexduo, các zip, log và kết quả chạy thử, hướng dẫn trọng tài cũ).
- Mạng: Phú `10.99.99.2/24`, KAI `10.99.99.1/24`. SSH sang KAI bằng user `legion` và khóa `~/.ssh/id_kai`.
